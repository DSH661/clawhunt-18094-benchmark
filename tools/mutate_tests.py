#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mutation testing for #18094 (12 logic/contract mutants): each mutant is a single-point defect
applied to the reference workspace; the independent verifier is then run on a temp copy and the
mutant is KILLED iff the expected check id (and at least one check) fails.

Usage:
    python tools/mutate_tests.py                # all 12 mutants (full seed, ~11 min)
    python tools/mutate_tests.py --only M01 M05
Writes verifier/mutation-report.json and prints one line per mutant.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REF = ROOT / "solution" / "reference"
OUT = ROOT / "verifier" / "mutation-report.json"
SKIP = ("__pycache__", "*.pyc", "*.pyo", ".pytest_cache", ".git", ".work", "media", "node_modules")

MUTANTS = [
    ("M01", "records/views.py", "R1 过敏冲突检查被禁用",
     [("    if drug_code in forbidden:\n", "    if False and drug_code in forbidden:  # M01\n")], "R01"),
    ("M02", "records/views.py", "R1 剂量上限检查被禁用",
     [("    if limit is not None and Decimal(str(dosage_mg)) > limit.max_daily_mg:\n",
       "    if False and limit is not None and Decimal(str(dosage_mg)) > limit.max_daily_mg:  # M02\n")], "R04"),
    ("M03", "records/views.py", "R1 剂量边界 > 改成 >=",
     [("    if limit is not None and Decimal(str(dosage_mg)) > limit.max_daily_mg:\n",
       "    if limit is not None and Decimal(str(dosage_mg)) >= limit.max_daily_mg:  # M03\n")], "R04"),
    ("M04", "records/views.py", "R1 严重相互作用只检查一个方向（反向漏检）",
     [("        for di in DrugInteraction.objects.filter(drug_a=other, drug_b=drug_code):\n            if di.severity == \"severe\":\n",
       "        for di in DrugInteraction.objects.filter(drug_a=other, drug_b=drug_code):\n            if False and di.severity == \"severe\":  # M04\n")], "R06"),
    ("M05", "records/views.py", "R1 moderate 警告不再返回",
     [("    if warnings:\n        resp[\"warnings\"] = warnings\n",
       "    if False and warnings:  # M05\n        resp[\"warnings\"] = warnings\n")], "R08"),
    ("M06", "records/views.py", "R1 相互作用跨就诊生效（未限定同一 encounter）",
     [("    existing = list(MedicationOrder.objects.filter(encounter_id=e.id).values_list(\"drug_code\", flat=True))\n",
       "    existing = list(MedicationOrder.objects.filter(encounter__patient_id=e.patient_id).values_list(\"drug_code\", flat=True))  # M06\n")], "R09"),
    ("M07", "records/views.py", "R2 FHIR gender 恒为 male",
     [("        \"gender\": \"male\" if p.gender == \"M\" else \"female\",\n", "        \"gender\": \"male\",  # M07\n")], "I02"),
    ("M08", "records/views.py", "R2 FHIR 姓名不拆分（family=全名, given 空）",
     [("    family = p.name[0] if p.name else \"\"\n    given = p.name[1:] if len(p.name) > 1 else \"\"\n",
       "    family = p.name  # M08\n    given = \"\"\n")], "I01"),
    ("M09", "records/views.py", "R2 abnormal 直接返回遗留 stored_flag",
     [("def _abnormal(lr):\n    if lr.ref_low is None or lr.ref_high is None:\n        return \"N\"\n    if lr.value_num > lr.ref_high:\n        return \"H\"\n    if lr.value_num < lr.ref_low:\n        return \"L\"\n    return \"N\"\n",
       "def _abnormal(lr):\n    return lr.stored_flag  # M09\n")], "I06"),
    ("M10", "records/views.py", "R3 处方写入路径去掉终态锁定",
     [("    locked = _lock_check(e)\n    if locked is not None:\n        return locked\n    try:\n        body = json.loads(request.body.decode(\"utf-8\") or \"{}\")\n    except Exception:\n        return _err(\"invalid_parameter\", \"body\")\n    if not isinstance(body, dict):\n        return _err(\"invalid_parameter\", \"body\")\n    drug_code = str(body.get(\"drug_code\") or \"\").strip()\n",
       "    # M10: lock check removed on medication write path\n    try:\n        body = json.loads(request.body.decode(\"utf-8\") or \"{}\")\n    except Exception:\n        return _err(\"invalid_parameter\", \"body\")\n    if not isinstance(body, dict):\n        return _err(\"invalid_parameter\", \"body\")\n    drug_code = str(body.get(\"drug_code\") or \"\").strip()\n")], "A03"),
    ("M11", "records/views.py", "R3 审计 entry_hash 写死为 0（不计算哈希链）",
     [("    entry.entry_hash = _audit_chain_hash(prev_hash, entry.actor, entry.action,\n                                         entry.patient_id, entry.detail, entry.id, entry.created_at)\n",
       "    entry.entry_hash = \"0\" * 64  # M11\n")], "A07"),
    ("M12", "records/views.py", "R3 患者列表不脱敏",
     [("        return JsonResponse({\"items\": [_patient_item(p, masked=True) for p in rows],\n",
       "        return JsonResponse({\"items\": [_patient_item(p, masked=False) for p in rows],  # M12\n")], "A11"),
]


def apply_mutant(ws: Path, rel: str, reps):
    p = ws / rel
    s = p.read_text(encoding="utf-8")
    orig = s
    for old, new in reps:
        if old not in s:
            raise RuntimeError("mutant pattern not found in " + rel + ": " + old[:70])
        s = s.replace(old, new)
    if s == orig:
        raise RuntimeError("mutant produced no change: " + rel)
    p.write_text(s, encoding="utf-8", newline="\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", default=None)
    args = ap.parse_args()
    only = set(args.only or [])
    prev = {}
    if OUT.is_file():
        try:
            prev = {m["id"]: m for m in json.loads(OUT.read_text(encoding="utf-8")).get("mutants", [])}
        except Exception:
            prev = {}
    entries = dict(prev)
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    for mid, rel, desc, reps, expect in MUTANTS:
        if only and mid not in only:
            continue
        t0 = time.time()
        tmp = tempfile.mkdtemp(prefix="emr18094_mut_")
        ws = os.path.join(tmp, "ws")
        shutil.copytree(str(REF), ws, ignore=shutil.ignore_patterns(*SKIP))
        try:
            apply_mutant(Path(ws), rel, reps)
            out = os.path.join(tmp, "report.json")
            subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "verifier" / "run_verifier.py"), "--target", ws, "--out", out],
                           env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
            rep = json.loads(Path(out).read_text(encoding="utf-8")) if os.path.isfile(out) else None
            failed_ids = sorted(c["id"] for c in rep["checks"] if not c["ok"]) if rep else ["NO_REPORT"]
            killed = expect in failed_ids or "NO_REPORT" in failed_ids
            entries[mid] = {"id": mid, "file": rel, "description": desc, "expected_fail": expect,
                            "killed": killed, "failed_ids": failed_ids, "failed_count": len(failed_ids),
                            "secs": round(time.time() - t0, 1)}
            print(("[KILLED] " if killed else "[ALIVE ] ") + f"{mid} {desc} -> failed={failed_ids[:8]} ({entries[mid]['secs']}s)", flush=True)
        except Exception as e:
            entries[mid] = {"id": mid, "file": rel, "description": desc, "expected_fail": expect, "killed": False,
                            "failed_ids": [], "failed_count": 0, "error": str(e)[:240], "secs": round(time.time() - t0, 1)}
            print(f"[ERROR ] {mid} {desc}: {str(e)[:200]}", flush=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        ordered = [entries[k] for k in sorted(entries)]
        killed_n = sum(1 for m in ordered if m.get("killed"))
        report = {"total": len(ordered), "killed": killed_n, "alive": len(ordered) - killed_n,
                  "ok": len(ordered) == 12 and killed_n == 12,
                  "note": "12 logic/contract mutants applied to solution/reference; independent verifier (full seed) on temp copies",
                  "mutants": ordered}
        OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    rep = json.loads(OUT.read_text(encoding="utf-8"))
    print(f"mutation: total={rep['total']} killed={rep['killed']} alive={rep['alive']}")
    return 0 if rep.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
