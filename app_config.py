"""Tiny helper so users.py / manage.py can find data_dir without starting the web app."""
import configparser
import os
from pathlib import Path

BASE = Path(__file__).resolve().parent


def data_dir():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(os.environ.get("ATR_CONFIG", BASE / "config.ini"), encoding="utf-8")
    p = cp.get("storage", "data_dir", fallback="./data").strip()
    return p if os.path.isabs(p) else str((BASE / p).resolve())
