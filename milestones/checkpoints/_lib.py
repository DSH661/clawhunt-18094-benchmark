# -*- coding: utf-8 -*-
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parents[1]
PY = sys.executable


def read(rel):
    p = PKG / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def load_json(rel):
    p = PKG / rel
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def sha(rel):
    p = PKG / rel
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""


def groups_of(report):
    return ((report or {}).get("summary") or {}).get("groups") or {}


def failed_of(report):
    return sorted(c["id"] for c in ((report or {}).get("checks") or []) if not c.get("ok"))


def variant(report, vid):
    for v in ((report or {}).get("variants") or []):
        if v.get("id") == vid:
            return v
    return None


def run(cmd, cwd=None, timeout=120):
    return subprocess.run(cmd, cwd=str(cwd or PKG), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def finish(cid, name, ok, details):
    print(json.dumps({"id": cid, "name": name, "ok": bool(ok), "details": details}, ensure_ascii=False))
    print(("[%s] %s" % (cid, "PASS" if ok else "FAIL")))
    sys.exit(0 if ok else 1)
