"""User accounts stored in data/users.json with salted password hashes."""
import json
import os
import threading
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

_lock = threading.Lock()


def _path():
    from app_config import data_dir
    return Path(data_dir()) / "users.json"


def all_users():
    p = _path()
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def get(name):
    return all_users().get(name)


def verify(name, password):
    u = get(name)
    if not u:
        check_password_hash(generate_password_hash("x"), password)  # even out timing
        return False
    return check_password_hash(u["hash"], password)


def save(users):
    with _lock:
        p = _path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(users, indent=2), encoding="utf-8")
        os.replace(tmp, p)


def set_user(name, password, role="viewer"):
    users = all_users()
    users[name] = {"hash": generate_password_hash(password), "role": role}
    save(users)


def delete(name):
    users = all_users()
    users.pop(name, None)
    save(users)
