"""
File sources the website can index: local / network (UNC) folders, and FTP / FTPS servers.
All access is READ-ONLY: nothing here uploads, renames or deletes.

A root in config.ini is either a folder path        D:\\Data   or  \\\\SERVER\\Share\\Folder
or an FTP address                                   ftp://203.0.113.5:21/Folder
                                                    ftps://203.0.113.5:21/Folder   (encrypted)
FTP usernames/passwords are NOT in config.ini. They come from data\\secrets.ini
(written by `python manage.py ftp-login`) or the ATR_FTP_USER / ATR_FTP_PASSWORD
environment variables.
"""
import configparser
import contextlib
import ftplib
import os
import posixpath
import ssl
import tempfile
from datetime import datetime, timezone
from urllib.parse import unquote, urlparse


class LocalSource:
    kind = "folder"

    def __init__(self, path):
        self.path = path
        self.name = os.path.basename(path.rstrip("/\\")) or path

    def available(self):
        return os.path.isdir(self.path)

    def walk(self, ignored):
        for dirpath, dirnames, filenames in os.walk(self.path):
            dirnames[:] = [d for d in dirnames if not ignored(d)]
            for fn in filenames:
                if ignored(fn):
                    continue
                full = os.path.join(dirpath, fn)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                yield os.path.relpath(full, self.path).replace("\\", "/"), st.st_size, st.st_mtime

    def full_path(self, rel):
        root = os.path.realpath(self.path)
        full = os.path.realpath(os.path.join(root, rel))
        if os.path.commonpath([root, full]) != root or not os.path.isfile(full):
            return None
        return full

    @contextlib.contextmanager
    def local_copy(self, rel, max_bytes=None):
        yield self.full_path(rel)


def _secrets_path(data_dir):
    return os.path.join(data_dir, "secrets.ini")


def load_ftp_credentials(data_dir, host):
    user = os.environ.get("ATR_FTP_USER")
    pw = os.environ.get("ATR_FTP_PASSWORD")
    if user:
        return user, pw or ""
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(_secrets_path(data_dir), encoding="utf-8")
    for sec in (f"ftp:{host}", "ftp"):
        if cp.has_section(sec):
            return cp.get(sec, "username", fallback="anonymous"), cp.get(sec, "password", fallback="")
    return "anonymous", ""


def save_ftp_credentials(data_dir, host, user, pw):
    path = _secrets_path(data_dir)
    os.makedirs(data_dir, exist_ok=True)
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8")
    sec = f"ftp:{host}"
    if not cp.has_section(sec):
        cp.add_section(sec)
    cp.set(sec, "username", user)
    cp.set(sec, "password", pw)
    with open(path, "w", encoding="utf-8") as f:
        f.write("; FTP sign-in for the ATR file website. Keep this file private.\n")
        cp.write(f)
    return path


class FTPSource:
    kind = "ftp"

    def __init__(self, url, data_dir, timeout=30):
        u = urlparse(url)
        self.url = url
        self.secure = u.scheme == "ftps"
        self.host = u.hostname
        self.port = u.port or 21
        self.base = posixpath.normpath(unquote(u.path) or "/")
        self.data_dir = data_dir
        self.timeout = timeout
        tail = posixpath.basename(self.base.rstrip("/"))
        self.name = tail or f"FTP {self.host}"

    # ---- connection ----
    def connect(self):
        user, pw = load_ftp_credentials(self.data_dir, self.host)
        if self.secure:
            ftp = ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=self.timeout)
        else:
            ftp = ftplib.FTP(timeout=self.timeout)
        ftp.connect(self.host, self.port)
        ftp.login(user, pw)
        if self.secure:
            ftp.prot_p()  # encrypt file transfers too, not only the password
        ftp.encoding = "utf-8"
        try:
            ftp.sendcmd("OPTS UTF8 ON")
        except ftplib.all_errors:
            pass
        return ftp

    def available(self):
        try:
            with contextlib.closing(self.connect()) as ftp:
                ftp.cwd(self.base)
            return True
        except Exception as e:
            self.last_error = str(e)
            return False

    def _abs(self, rel):
        p = posixpath.normpath(posixpath.join(self.base, rel))
        base = self.base.rstrip("/") + "/"
        if not (p + "/").startswith(base) and p != self.base:
            raise ValueError("path outside FTP root")
        return p

    # ---- listing ----
    @staticmethod
    def _mlsd_time(v):
        try:
            return datetime.strptime(v[:14], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp()
        except Exception:
            return 0.0

    def _list_dir(self, ftp, path):
        """Return [(name, is_dir, size, mtime)]. Uses MLSD, falls back to LIST."""
        out = []
        try:
            for name, facts in ftp.mlsd(path, facts=["type", "size", "modify"]):
                t = facts.get("type", "")
                if t in ("cdir", "pdir") or name in (".", ".."):
                    continue
                out.append((name, t == "dir", int(facts.get("size", 0) or 0),
                            self._mlsd_time(facts.get("modify", ""))))
            return out
        except ftplib.error_perm:
            pass
        lines = []
        ftp.retrlines("LIST " + path, lines.append)
        for ln in lines:
            ent = _parse_list_line(ln)
            if ent and ent[0] not in (".", ".."):
                out.append(ent)
        return out

    def walk(self, ignored):
        with contextlib.closing(self.connect()) as ftp:
            stack = [""]
            while stack:
                rel_dir = stack.pop()
                try:
                    entries = self._list_dir(ftp, self._abs(rel_dir) if rel_dir else self.base)
                except ftplib.all_errors:
                    continue
                for name, is_dir, size, mtime in entries:
                    if ignored(name):
                        continue
                    rel = posixpath.join(rel_dir, name) if rel_dir else name
                    if is_dir:
                        stack.append(rel)
                    else:
                        yield rel, size, mtime

    # ---- reading ----
    @contextlib.contextmanager
    def local_copy(self, rel, max_bytes=None):
        """Download a file to a temporary file (deleted afterwards)."""
        fd, tmp = tempfile.mkstemp(suffix="." + rel.rsplit(".", 1)[-1] if "." in rel else "")
        try:
            with os.fdopen(fd, "wb") as f, contextlib.closing(self.connect()) as ftp:
                ftp.retrbinary("RETR " + self._abs(rel), f.write)
            yield tmp
        finally:
            with contextlib.suppress(OSError):
                os.remove(tmp)

    def stream(self, rel, chunk=256 * 1024):
        """Yield the file in chunks straight from the FTP server."""
        ftp = self.connect()
        try:
            ftp.voidcmd("TYPE I")
            conn = ftp.transfercmd("RETR " + self._abs(rel))
            with conn:
                while True:
                    data = conn.recv(chunk)
                    if not data:
                        break
                    yield data
                if self.secure and hasattr(conn, "unwrap"):
                    with contextlib.suppress(Exception):
                        conn.unwrap()
            ftp.voidresp()
        finally:
            with contextlib.suppress(Exception):
                ftp.quit()


_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _parse_list_line(ln):
    """Parse one line of a Unix-style or Windows/IIS-style LIST reply."""
    parts = ln.split(None, 8)
    try:
        if len(parts) >= 9 and parts[0][0] in "-dl":  # unix
            is_dir = parts[0][0] == "d"
            size = int(parts[4])
            mon, day, t = _MONTHS[parts[5][:3].lower()], int(parts[6]), parts[7]
            now = datetime.now()
            if ":" in t:
                hh, mm = map(int, t.split(":"))
                dt = datetime(now.year, mon, day, hh, mm)
                if dt > now:
                    dt = dt.replace(year=now.year - 1)
            else:
                dt = datetime(int(t), mon, day)
            return parts[8], is_dir, size, dt.timestamp()
        parts = ln.split(None, 3)  # windows: 12-03-26  10:15AM  <DIR>  name
        if len(parts) == 4 and "-" in parts[0]:
            dt = datetime.strptime(parts[0] + " " + parts[1], "%m-%d-%y %I:%M%p")
            is_dir = parts[2].upper() == "<DIR>"
            return parts[3], is_dir, 0 if is_dir else int(parts[2]), dt.timestamp()
    except (ValueError, KeyError, IndexError):
        return None
    return None


def make_source(root, data_dir):
    if root.lower().startswith(("ftp://", "ftps://")):
        return FTPSource(root, data_dir)
    return LocalSource(root)
