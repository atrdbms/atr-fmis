"""
Admin commands for the Amrabad Tiger Reserve FMS.

  python manage.py adduser <name> [--admin]   create user or reset password (asks for password)
  python manage.py deluser <name>             remove a user
  python manage.py users                      list users
  python manage.py rescan                     rebuild the search index now
  python manage.py secret                     print a new random secret_key for config.ini
  python manage.py ftp-login <host>           save the FTP username/password (asked, not shown)
  python manage.py ftp-test                   check every folder/FTP in config.ini can be read
"""
import getpass
import secrets
import sys

import users


def main(argv):
    if len(argv) < 2:
        print(__doc__); return 1
    cmd = argv[1]
    if cmd == "adduser" and len(argv) >= 3:
        name = argv[2]
        role = "admin" if "--admin" in argv else "viewer"
        pw = getpass.getpass(f"Password for {name}: ")
        if len(pw) < 8:
            print("Password must be at least 8 characters."); return 1
        if pw != getpass.getpass("Repeat password: "):
            print("Passwords do not match."); return 1
        users.set_user(name, pw, role)
        print(f"Saved user '{name}' ({role}).")
    elif cmd == "deluser" and len(argv) >= 3:
        users.delete(argv[2]); print("Removed", argv[2])
    elif cmd == "users":
        for n, u in users.all_users().items():
            print(f"{n:20} {u.get('role', 'viewer')}")
    elif cmd == "rescan":
        import app
        app.scan()
        print("Indexed", app.SCAN_STATE["files"], "files.", app.SCAN_STATE["error"] or "")
    elif cmd == "ftp-login" and len(argv) >= 3:
        from app_config import data_dir
        from sources import save_ftp_credentials
        host = argv[2].split("://")[-1].split("/")[0].split(":")[0]
        user = input(f"FTP username for {host}: ").strip()
        pw = getpass.getpass("FTP password: ")
        path = save_ftp_credentials(data_dir(), host, user, pw)
        print("Saved to", path, "- restart the site to use it.")
    elif cmd == "ftp-test":
        import app
        for src in app.SOURCES:
            ok = src.available()
            print(("OK      " if ok else "FAILED  ") + (getattr(src, "url", None) or src.path),
                  "" if ok else getattr(src, "last_error", "folder not found"))
    elif cmd == "secret":
        print(secrets.token_hex(32))
    else:
        print(__doc__); return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
