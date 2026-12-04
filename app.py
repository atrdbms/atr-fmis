"""
Amrabad Tiger Reserve - File Management System
A small web app that indexes folders on the file server and lets signed-in
users search, browse, preview and download Photos, Plans, PPTs and Brief notes.

Run:  python app.py            (uses config.ini next to this file)
"""
import configparser
import fnmatch
import mimetypes
import os
import re
import sqlite3
import sys
import threading
import time
import zipfile
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path

from flask import (Flask, Response, abort, g, jsonify, request, send_file,
                   send_from_directory, session, stream_with_context)

import users as userstore
from sources import FTPSource, make_source
import previews

BASE = Path(__file__).resolve().parent

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

def load_config(path=None):
    cp = configparser.ConfigParser(interpolation=None)
    cfg_path = Path(path or os.environ.get("ATR_CONFIG", BASE / "config.ini"))
    if not cfg_path.exists():
        sys.exit(f"Config file not found: {cfg_path}\nCopy config.example.ini to config.ini first.")
    cp.read(cfg_path, encoding="utf-8")

    def resolve(p):
        p = os.path.expandvars(os.path.expanduser(p.strip()))
        if p.lower().startswith(("ftp://", "ftps://")):
            return p
        if p.startswith("\\\\") or os.path.isabs(p) or re.match(r"^[A-Za-z]:[\\/]", p):
            return p
        return str((BASE / p).resolve())

    roots = [resolve(r) for r in cp.get("storage", "roots").splitlines() if r.strip()]
    cats = []
    for sec in cp.sections():
        if not sec.startswith("category:"):
            continue
        key = sec.split(":", 1)[1].strip()
        split = lambda v: [x.strip().lower() for x in v.split(",") if x.strip()]
        cats.append({
            "key": key,
            "label": cp.get(sec, "label", fallback=key.title()),
            "folders": split(cp.get(sec, "folders", fallback="")),
            "extensions": split(cp.get(sec, "extensions", fallback="")),
        })
    if not any(c["key"] == "other" for c in cats):
        cats.append({"key": "other", "label": "Other", "folders": [], "extensions": ["*"]})

    secret = cp.get("server", "secret_key", fallback="CHANGE-ME").strip()
    return {
        "host": cp.get("server", "host", fallback="0.0.0.0"),
        "port": cp.getint("server", "port", fallback=8080),
        "secret_key": secret,
        "secure_cookies": cp.getboolean("server", "secure_cookies", fallback=False),
        "session_minutes": cp.getint("server", "session_minutes", fallback=480),
        "roots": roots,
        "data_dir": resolve(cp.get("storage", "data_dir", fallback="./data")),
        "rescan_minutes": cp.getint("storage", "rescan_minutes", fallback=30),
        "ignore": [x.strip() for x in cp.get("storage", "ignore", fallback="").split(",") if x.strip()],
        "index_contents": cp.getboolean("storage", "index_contents", fallback=True),
        "max_content_mb": cp.getint("storage", "max_content_mb", fallback=50),
        "categories": cats,
        "libreoffice": cp.get("preview", "libreoffice", fallback="").strip(),
    }


CFG = load_config()
DATA = Path(CFG["data_dir"])
(DATA / "thumbs").mkdir(parents=True, exist_ok=True)
DB_PATH = DATA / "index.db"
SOURCES = [make_source(r, str(DATA)) for r in CFG["roots"]]
TEXT_EXTS = {"txt", "md", "csv", "docx", "docm", "pptx", "ppsx", "ppt", "pps", "odt", "odp", "ods",
             "pdf", "xlsx", "xlsm", "xls", "doc", "rtf"}
INDEX_VERSION = "3"  # bump when text extraction improves: everything is re-read once
SOFFICE = previews.find_soffice(CFG["libreoffice"])
(DATA / "previews").mkdir(exist_ok=True)

# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    id        INTEGER PRIMARY KEY,
    root      INTEGER NOT NULL,
    relpath   TEXT NOT NULL,
    name      TEXT NOT NULL,
    folder    TEXT NOT NULL,
    ext       TEXT NOT NULL,
    category  TEXT NOT NULL,
    size      INTEGER NOT NULL,
    mtime     REAL NOT NULL,
    year      INTEGER,
    seen      INTEGER NOT NULL DEFAULT 0,
    UNIQUE(root, relpath)
);
CREATE INDEX IF NOT EXISTS ix_files_cat ON files(category);
CREATE INDEX IF NOT EXISTS ix_files_folder ON files(root, folder);
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(
    name, folder, content, tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS audit (
    ts REAL NOT NULL, user TEXT, ip TEXT, action TEXT NOT NULL, detail TEXT
);
"""


def db_connect():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


def get_db():
    if "db" not in g:
        g.db = db_connect()
    return g.db


with db_connect() as _c:
    _c.executescript(SCHEMA)

# --------------------------------------------------------------------------
# Indexer
# --------------------------------------------------------------------------

def categorize(relpath, ext, root_name=""):
    parts = [p.lower() for p in ([root_name] if root_name else []) + list(Path(relpath).parts[:-1])]
    for c in CFG["categories"]:
        for kw in c["folders"]:
            pat = r"(?<![a-z])" + re.escape(kw) + r"(?![a-z])"
            if any(re.search(pat, p) for p in parts):
                return c["key"]
    for c in CFG["categories"]:
        if ext in c["extensions"]:
            return c["key"]
    for c in CFG["categories"]:
        if "*" in c["extensions"]:
            return c["key"]
    return "other"


def ignored(name):
    return any(fnmatch.fnmatch(name, pat) for pat in CFG["ignore"])


_xml_tag = re.compile(rb"<[^>]+>")


def _zip_xml_text(path, member_prefix):
    out = []
    with zipfile.ZipFile(path) as z:
        for n in sorted(z.namelist()):
            if n.startswith(member_prefix) and n.endswith(".xml"):
                raw = z.read(n)
                raw = raw.replace(b"</a:p>", b"\n").replace(b"</w:p>", b"\n")
                out.append(_xml_tag.sub(b" ", raw).decode("utf-8", "ignore"))
    return re.sub(r"[ \t]+", " ", "\n".join(out))


def extract_text(path, ext):
    try:
        if ext in ("txt", "md", "csv"):
            with open(path, "rb") as f:
                return f.read(2_000_000).decode("utf-8", "ignore")
        if ext == "docx":
            return _zip_xml_text(path, "word/document")
        if ext == "pptx":
            return _zip_xml_text(path, "ppt/slides/slide")
        if ext in ("odt", "odp"):
            return _zip_xml_text(path, "content")
        if ext in ("xlsx", "xlsm", "xls", "doc", "ppt", "pps", "rtf", "ods"):
            return previews.index_text(path, ext)
        if ext in ("docm",):
            return _zip_xml_text(path, "word/document")
        if ext in ("ppsx",):
            return _zip_xml_text(path, "ppt/slides/slide")
        if ext == "pdf":
            try:
                from pypdf import PdfReader
            except ImportError:
                return ""
            r = PdfReader(path)
            return "\n".join((p.extract_text() or "") for p in r.pages[:500])
    except Exception:
        return ""
    return ""


_scan_lock = threading.Lock()
SCAN_STATE = {"running": False, "last": None, "files": 0, "error": None}


def scan():
    if not _scan_lock.acquire(blocking=False):
        return
    SCAN_STATE.update(running=True, error=None)
    stamp = int(time.time())
    con = db_connect()
    try:
        ver = con.execute("SELECT v FROM meta WHERE k='index_version'").fetchone()
        full = not ver or ver[0] != INDEX_VERSION
        if full:
            con.execute("UPDATE files SET mtime = -1")  # forces every file to be read again
        SCAN_STATE["full"] = full
        count = 0
        reachable = []
        for ri, src in enumerate(SOURCES):
            if not src.available():
                SCAN_STATE["error"] = f"Not reachable: {src.name}" + (
                    f" ({getattr(src, 'last_error', '')})" if getattr(src, "last_error", "") else "")
                continue
            reachable.append(ri)
            for rel, fsize, fmtime in src.walk(ignored):
                fn = rel.rsplit("/", 1)[-1]
                folder = os.path.dirname(rel)
                ext = fn.rsplit(".", 1)[-1].lower() if "." in fn else ""
                row = con.execute("SELECT id, mtime, size FROM files WHERE root=? AND relpath=?",
                                  (ri, rel)).fetchone()
                if row and row["mtime"] == fmtime and row["size"] == fsize:
                    con.execute("UPDATE files SET seen=? WHERE id=?", (stamp, row["id"]))
                else:
                    cat = categorize(rel, ext, src.name)
                    m = re.search(r"(19|20)\d{2}", rel)
                    year = int(m.group(0)) if m else datetime.fromtimestamp(fmtime).year
                    content = ""
                    if (CFG["index_contents"] and ext in TEXT_EXTS
                            and fsize <= CFG["max_content_mb"] * 1024 * 1024):
                        try:
                            with src.local_copy(rel) as tmp:
                                content = extract_text(tmp, ext) if tmp else ""
                        except Exception:
                            content = ""
                    if row:
                        fid = row["id"]
                        con.execute("""UPDATE files SET name=?, folder=?, ext=?, category=?, size=?,
                                       mtime=?, year=?, seen=? WHERE id=?""",
                                    (fn, folder, ext, cat, fsize, fmtime, year, stamp, fid))
                        con.execute("DELETE FROM fts WHERE rowid=?", (fid,))
                        thumb = DATA / "thumbs" / f"{fid}.jpg"
                        if thumb.exists():
                            thumb.unlink()
                    else:
                        cur = con.execute("""INSERT INTO files(root, relpath, name, folder, ext, category,
                                             size, mtime, year, seen) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                                          (ri, rel, fn, folder, ext, cat, fsize, fmtime, year, stamp))
                        fid = cur.lastrowid
                    name_words = re.sub(r"[_\-.]+", " ", fn)
                    con.execute("INSERT INTO fts(rowid, name, folder, content) VALUES(?,?,?,?)",
                                (fid, name_words, folder.replace("/", " "), content))
                count += 1
                if count % 500 == 0:
                    con.commit()
        # remove files that disappeared (only for roots that were reachable)
        if reachable:
            q = ",".join("?" * len(reachable))
            gone = [r[0] for r in con.execute(
                f"SELECT id FROM files WHERE seen<>? AND root IN ({q})", (stamp, *reachable))]
            for fid in gone:
                con.execute("DELETE FROM fts WHERE rowid=?", (fid,))
                con.execute("DELETE FROM files WHERE id=?", (fid,))
        con.execute("INSERT OR REPLACE INTO meta(k, v) VALUES('last_scan', ?)", (str(stamp),))
        if not SCAN_STATE["error"]:
            con.execute("INSERT OR REPLACE INTO meta(k, v) VALUES('index_version', ?)", (INDEX_VERSION,))
        con.commit()
        SCAN_STATE.update(files=count, last=stamp)
    except Exception as e:  # keep the server alive
        SCAN_STATE["error"] = str(e)
    finally:
        con.close()
        SCAN_STATE["running"] = False
        _scan_lock.release()


def scanner_loop():
    while True:
        scan()
        if CFG["rescan_minutes"] <= 0:
            return
        time.sleep(CFG["rescan_minutes"] * 60)

# --------------------------------------------------------------------------
# Web app
# --------------------------------------------------------------------------

app = Flask(__name__, static_folder=None)
if CFG["secret_key"] in ("", "CHANGE-ME"):
    # No key in config.ini: create one once and keep it in the data folder.
    _kf = DATA / "secret.key"
    if not _kf.exists():
        _kf.write_text(os.urandom(32).hex(), encoding="utf-8")
    app.secret_key = _kf.read_text(encoding="utf-8").strip()
else:
    app.secret_key = CFG["secret_key"]
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=CFG["secure_cookies"],
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=CFG["session_minutes"]),
)


@app.teardown_appcontext
def _close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@app.after_request
def _headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    resp.headers["Referrer-Policy"] = "same-origin"
    return resp


def client_ip():
    # Behind the Caddy/IIS proxy on the same machine, trust X-Forwarded-For.
    if request.remote_addr in ("127.0.0.1", "::1"):
        fwd = request.headers.get("X-Forwarded-For", "")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.remote_addr or "?"


def audit(action, detail="", user=None):
    try:
        con = get_db()
        con.execute("INSERT INTO audit(ts, user, ip, action, detail) VALUES(?,?,?,?,?)",
                    (time.time(), user or session.get("user"), client_ip(), action, detail))
        con.commit()
    except Exception:
        pass


def login_required(admin=False):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            u = session.get("user")
            if not u or not userstore.get(u):
                return jsonify(error="login required"), 401
            if admin and userstore.get(u).get("role") != "admin":
                return jsonify(error="admin only"), 403
            return fn(*a, **kw)
        return wrapper
    return deco


def check_csrf():
    # Same-origin check for state-changing requests.
    # Compare host names only: behind the Caddy HTTPS proxy the browser says
    # "https://name" while the app itself is reached over plain http.
    from urllib.parse import urlparse
    origin = request.headers.get("Origin") or request.headers.get("Referer") or ""
    if origin and origin != "null":
        allowed = {request.host.lower(), (request.headers.get("X-Forwarded-Host") or "").lower()}
        if urlparse(origin).netloc.lower() not in allowed:
            abort(403)
    if request.headers.get("X-Requested-With") != "fetch":
        abort(403)


_failed = {}


@app.post("/api/login")
def login():
    check_csrf()
    ip = client_ip()
    fails = [t for t in _failed.get(ip, []) if t > time.time() - 600]
    if len(fails) >= 10:
        return jsonify(error="Too many attempts. Try again in 10 minutes."), 429
    data = request.get_json(silent=True) or {}
    user = (data.get("username") or "").strip()
    if userstore.verify(user, data.get("password") or ""):
        session.clear()
        session.permanent = True
        session["user"] = user
        _failed.pop(ip, None)
        audit("login", user=user)
        return jsonify(user=user, role=userstore.get(user).get("role", "viewer"))
    fails.append(time.time())
    _failed[ip] = fails
    audit("login-failed", detail=user[:60], user="-")
    return jsonify(error="Wrong username or password"), 401


@app.post("/api/logout")
def logout():
    check_csrf()
    session.clear()
    return jsonify(ok=True)


@app.get("/api/me")
@login_required()
def me():
    u = session["user"]
    return jsonify(user=u, role=userstore.get(u).get("role", "viewer"))


def row_to_dict(r):
    return {
        "id": r["id"], "name": r["name"], "folder": r["folder"], "ext": r["ext"],
        "category": r["category"], "size": r["size"], "mtime": r["mtime"], "year": r["year"],
        "root": r["root"],
    }


@app.get("/api/summary")
@login_required()
def summary():
    db = get_db()
    counts = {r["category"]: {"count": r["n"], "size": r["s"]} for r in db.execute(
        "SELECT category, COUNT(*) n, COALESCE(SUM(size),0) s FROM files GROUP BY category")}
    recent = [row_to_dict(r) for r in db.execute("SELECT * FROM files ORDER BY mtime DESC LIMIT 12")]
    years = [r[0] for r in db.execute("SELECT DISTINCT year FROM files WHERE year IS NOT NULL ORDER BY year DESC")]
    return jsonify(
        categories=[{"key": c["key"], "label": c["label"], **counts.get(c["key"], {"count": 0, "size": 0})}
                    for c in CFG["categories"]],
        recent=recent, years=years,
        roots=[{"index": i, "name": src.name} for i, src in enumerate(SOURCES)],
        scan={**SCAN_STATE},
    )


FILE_TYPES = {
    "word": ["doc", "docx", "docm", "dot", "dotx", "rtf", "odt"],
    "excel": ["xls", "xlsx", "xlsm", "csv", "ods"],
    "ppt": ["ppt", "pptx", "pps", "ppsx", "odp"],
    "pdf": ["pdf"],
    "image": ["jpg", "jpeg", "png", "gif", "webp", "bmp", "tif", "tiff", "heic"],
    "text": ["txt", "md"],
}


def _words(s):
    return [w.lower() for w in re.findall(r"\w+", s, flags=re.UNICODE)]


def fts_query(q, mode="all", where="all"):
    """Build an FTS5 query.
    - "quoted text" and codes like 25445/2026/PT2 or F.No-12/A match as an exact sequence
    - mode: all (every word), any (at least one word), phrase (whole text as one exact phrase)
    - where: all (name, folder and contents), content (inside documents), name (file/folder names)
    """
    terms = []
    if mode == "phrase":
        w = _words(q)
        if w:
            terms.append('"' + " ".join(w) + '"')
    else:
        for quoted, token in re.findall(r'"([^"]*)"|(\S+)', q):
            w = _words(quoted or token)
            if not w:
                continue
            if quoted or len(w) > 1:          # exact sequence, e.g. 25445/2026/PT2
                terms.append('"' + " ".join(w) + '"')
            else:
                terms.append(f'"{w[0]}"*')     # word start, e.g. water -> waterhole
    terms = terms[:16]
    if not terms:
        return ""
    expr = (" OR " if mode == "any" else " AND ").join(terms)
    col = {"content": "content", "name": "{name folder}"}.get(where)
    return f"{col} : ({expr})" if col else expr


@app.get("/api/files")
@login_required()
def files():
    db = get_db()
    q = (request.args.get("q") or "").strip()
    cat = request.args.get("category") or ""
    year = request.args.get("year") or ""
    ext = request.args.get("ext") or ""
    ftype = request.args.get("type") or ""
    folder = (request.args.get("folder") or "").strip()
    mode = request.args.get("mode") or "all"
    look = request.args.get("in") or "all"
    sort = request.args.get("sort") or ("relevance" if q else "newest")
    page = max(1, int(request.args.get("page", 1)))
    per = min(200, max(1, int(request.args.get("per", 60))))

    where, params, join = [], [], ""
    if q:
        fq = fts_query(q, mode, look)
        if not fq:
            return jsonify(items=[], total=0, page=page, per=per)
        join = "JOIN fts ON fts.rowid = files.id"
        where.append("fts MATCH ?")
        params.append(fq)
    if cat:
        where.append("files.category = ?"); params.append(cat)
    if year:
        where.append("files.year = ?"); params.append(int(year))
    if ext:
        where.append("files.ext = ?"); params.append(ext.lower())
    if ftype in FILE_TYPES:
        exts = FILE_TYPES[ftype]
        where.append(f"files.ext IN ({','.join('?' * len(exts))})"); params.extend(exts)
    elif ftype == "other":
        exts = [e for v in FILE_TYPES.values() for e in v]
        where.append(f"files.ext NOT IN ({','.join('?' * len(exts))})"); params.extend(exts)
    if folder:
        where.append("(files.folder LIKE ? ESCAPE '\\' OR files.name LIKE ? ESCAPE '\\')")
        like = "%" + folder.replace("\\", "/").replace("%", "\\%").replace("_", "\\_") + "%"
        params.extend([like, like])
    wsql = ("WHERE " + " AND ".join(where)) if where else ""
    order = {
        "newest": "files.mtime DESC", "oldest": "files.mtime ASC",
        "name": "files.name COLLATE NOCASE ASC", "name_desc": "files.name COLLATE NOCASE DESC",
        "size": "files.size DESC", "size_asc": "files.size ASC",
        "section": "files.category ASC, files.name COLLATE NOCASE ASC",
        "section_desc": "files.category DESC, files.name COLLATE NOCASE ASC", "relevance": "bm25(fts, 10.0, 3.0, 1.0)" if q else "files.mtime DESC",
    }.get(sort, "files.mtime DESC")
    try:
        total = db.execute(f"SELECT COUNT(*) FROM files {join} {wsql}", params).fetchone()[0]
    except sqlite3.OperationalError:
        return jsonify(items=[], total=0, page=page, per=per, error="Could not understand that search.")
    rows = db.execute(f"SELECT files.* {', snippet(fts, 2, \"[[\", \"]]\", \"…\", 12) AS snip' if q else ''} "
                      f"FROM files {join} {wsql} ORDER BY {order} LIMIT ? OFFSET ?",
                      (*params, per, (page - 1) * per)).fetchall()
    items = []
    for r in rows:
        d = row_to_dict(r)
        if q and r["snip"] and "[[" in r["snip"]:
            d["snippet"] = r["snip"]
        items.append(d)
    return jsonify(items=items, total=total, page=page, per=per)


@app.get("/api/browse")
@login_required()
def browse():
    db = get_db()
    root = int(request.args.get("root", 0))
    path = (request.args.get("path") or "").strip("/")
    if root < 0 or root >= len(CFG["roots"]):
        abort(404)
    prefix = path + "/" if path else ""
    subs = {}
    for r in db.execute("SELECT folder, COUNT(*) n FROM files WHERE root=? AND (folder=? OR folder LIKE ? ESCAPE '\\') GROUP BY folder",
                        (root, path, prefix.replace("%", "\\%").replace("_", "\\_") + "%")):
        f = r["folder"]
        if f == path:
            continue
        child = f[len(prefix):].split("/")[0]
        subs[child] = subs.get(child, 0) + r["n"]
    files_ = [row_to_dict(r) for r in db.execute(
        "SELECT * FROM files WHERE root=? AND folder=? ORDER BY name COLLATE NOCASE", (root, path))]
    return jsonify(path=path, root=root,
                   folders=[{"name": k, "count": v} for k, v in sorted(subs.items(), key=lambda x: x[0].lower())],
                   files=files_)


def file_row(fid):
    r = get_db().execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone()
    if not r:
        abort(404)
    if r["root"] >= len(SOURCES):
        abort(404)
    src = SOURCES[r["root"]]
    if isinstance(src, FTPSource):
        try:
            src._abs(r["relpath"])
        except ValueError:
            abort(404)
    elif not src.full_path(r["relpath"]):
        abort(404)
    return r, src


@app.get("/api/file/<int:fid>")
@login_required()
def file_info(fid):
    r, src = file_row(fid)
    d = row_to_dict(r)
    d["path"] = r["relpath"]
    d["root_name"] = src.name
    return jsonify(d)


@app.get("/api/file/<int:fid>/raw")
@login_required()
def file_raw(fid):
    r, src = file_row(fid)
    dl = request.args.get("download") == "1"
    audit("download" if dl else "view", r["relpath"])
    mime = mimetypes.guess_type(r["name"])[0] or "application/octet-stream"
    inline_ok = mime.startswith("image/") or mime in ("application/pdf", "text/plain")
    attach = dl or not inline_ok
    if isinstance(src, FTPSource):
        from urllib.parse import quote
        resp = Response(stream_with_context(src.stream(r["relpath"])), mimetype=mime)
        resp.headers["Content-Length"] = str(r["size"])
        resp.headers["Content-Disposition"] = (
            f"{'attachment' if attach else 'inline'}; filename*=UTF-8''{quote(r['name'])}")
        return resp
    return send_file(src.full_path(r["relpath"]), mimetype=mime, as_attachment=attach,
                     download_name=r["name"], conditional=True)


@app.get("/api/file/<int:fid>/thumb")
@login_required()
def file_thumb(fid):
    r, src = file_row(fid)
    out = DATA / "thumbs" / f"{fid}.jpg"
    if not out.exists():
        try:
            from PIL import Image, ImageOps
            with src.local_copy(r["relpath"]) as full, Image.open(full) as im:
                im = ImageOps.exif_transpose(im)
                im.thumbnail((480, 480))
                im.convert("RGB").save(out, "JPEG", quality=80)
        except Exception:
            abort(404)
    resp = send_file(out, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "private, max-age=86400"
    return resp


@app.get("/api/file/<int:fid>/text")
@login_required()
def file_text(fid):
    r, src = file_row(fid)
    if r["ext"] == "pptx":
        slides = []
        try:
            with src.local_copy(r["relpath"]) as full, zipfile.ZipFile(full) as z:
                names = [n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)]
                names.sort(key=lambda n: int(re.findall(r"\d+", n)[-1]))
                for n in names:
                    raw = z.read(n).replace(b"</a:p>", b"\n")
                    txt = _xml_tag.sub(b"", raw).decode("utf-8", "ignore").strip()
                    slides.append(re.sub(r"\n\s*\n+", "\n", txt))
        except Exception:
            pass
        return jsonify(kind="slides", slides=slides)
    try:
        with src.local_copy(r["relpath"]) as full:
            text = extract_text(full, r["ext"]) if full else ""
    except Exception:
        text = ""
    return jsonify(kind="text", text=text[:200_000])


LO_PDF = {"doc", "docx", "docm", "dot", "dotx", "rtf", "odt", "ppt", "pps", "pptx", "ppsx", "odp"}
_lo_lock = threading.Lock()


@app.get("/api/file/<int:fid>/preview")
@login_required()
def file_preview(fid):
    """Word / Excel / PowerPoint preview: a PDF (if LibreOffice is installed) or an HTML page."""
    r, src = file_row(fid)
    ext = r["ext"]
    if SOFFICE and ext in LO_PDF:
        out = DATA / "previews" / f"{fid}-{int(r['mtime'])}-{r['size']}.pdf"
        if not out.exists():
            with _lo_lock:  # one conversion at a time keeps the server responsive
                if not out.exists():
                    for old in (DATA / "previews").glob(f"{fid}-*.pdf"):
                        old.unlink(missing_ok=True)
                    with src.local_copy(r["relpath"]) as full:
                        previews.to_pdf(SOFFICE, full, str(out))
        if out.exists():
            audit("view", r["relpath"])
            return jsonify(kind="pdf", url=f"/api/file/{fid}/preview.pdf")
    try:
        with src.local_copy(r["relpath"]) as full:
            page = previews.html_preview(full, ext) if full else None
    except Exception as e:
        return jsonify(kind="none", error=f"Could not read this file ({type(e).__name__}).")
    if page is None:
        return jsonify(kind="none")
    audit("view", r["relpath"])
    return jsonify(kind="html", html=page)


@app.get("/api/file/<int:fid>/preview.pdf")
@login_required()
def file_preview_pdf(fid):
    r, src = file_row(fid)
    out = DATA / "previews" / f"{fid}-{int(r['mtime'])}-{r['size']}.pdf"
    if not out.exists():
        abort(404)
    return send_file(out, mimetype="application/pdf", download_name=r["name"].rsplit(".", 1)[0] + ".pdf")


@app.post("/api/rescan")
@login_required(admin=True)
def rescan():
    check_csrf()
    threading.Thread(target=scan, daemon=True).start()
    return jsonify(ok=True)


@app.get("/api/audit")
@login_required(admin=True)
def audit_log():
    db = get_db()
    rows = db.execute("SELECT * FROM audit ORDER BY ts DESC LIMIT 300").fetchall()
    no_text = db.execute("""SELECT files.id, files.name, files.folder FROM files JOIN fts ON fts.rowid = files.id
                            WHERE files.ext = 'pdf' AND length(trim(fts.content)) < 20
                            ORDER BY files.name LIMIT 500""").fetchall()
    no_text_total = db.execute("""SELECT COUNT(*) FROM files JOIN fts ON fts.rowid = files.id
                                  WHERE files.ext = 'pdf' AND length(trim(fts.content)) < 20""").fetchone()[0]
    return jsonify(items=[dict(r) for r in rows], scanned_pdfs=[dict(r) for r in no_text],
                   scanned_total=no_text_total)


@app.get("/api/scan-status")
@login_required()
def scan_status():
    return jsonify(SCAN_STATE)


@app.get("/")
def index():
    return send_from_directory(BASE / "static", "index.html")


@app.get("/static/<path:p>")
def static_files(p):
    return send_from_directory(BASE / "static", p)


def main():
    if not userstore.all_users():
        print("No users yet. Create one first:  python manage.py adduser admin --admin")
        sys.exit(1)
    threading.Thread(target=scanner_loop, daemon=True).start()
    print("Word/PowerPoint previews:", "LibreOffice at " + SOFFICE if SOFFICE else "built-in (install LibreOffice for exact layout)")
    print(f"Amrabad Tiger Reserve FMS running on http://{CFG['host']}:{CFG['port']}")
    for src in SOURCES:
        print("  indexing:", getattr(src, "url", None) or src.path)
    try:
        from waitress import serve
        serve(app, host=CFG["host"], port=CFG["port"], threads=8)
    except ImportError:
        app.run(host=CFG["host"], port=CFG["port"])


if __name__ == "__main__":
    main()
