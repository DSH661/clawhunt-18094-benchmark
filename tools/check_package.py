#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Benchmark package self-check for #18094 (ClinicEMR multi-round requirement evolution, Harbor).

Usage:
    python tools/check_package.py            # check + write package-report.json
    python tools/check_package.py --no-write # check only (also verifies MANIFEST.sha256 if present)

Four parts:
  1. task          task/TASK.md + docs (BASELINE/repro) + task/initial baseline workspace + 20 legacy tests
  2. solution      solution/reference (0002 indexes + R1/R2/R3 views + urls) + patch + DESIGN + BENCHMARKS
  3. verification  rubric (>=25 items) + independent verifier (62 checks) + 9 variants + reports (62/62, 21/62, ALL OK, 12 mutants) + logs + model trial
  4. provenance    README/LICENSE/SOURCES/THIRD-PARTY/UNIQUENESS + tools + milestones/trial/audit/records + logs + manifest
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT_NAME = "package-report.json"
MANIFEST_NAME = "MANIFEST.sha256"
EXCLUDED_DIRS = {"node_modules", "__pycache__", ".pytest_cache", ".git", ".venv", "venv", ".work", ".tmp", "smoke-out", "media"}
EXCLUDED_FILES = {MANIFEST_NAME, ".DS_Store", "Thumbs.db"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".db"}

CHECK_IDS = ([f"G{i:02d}" for i in range(1, 13)] + [f"R{i:02d}" for i in range(1, 13)] + [f"I{i:02d}" for i in range(1, 13)] +
             [f"A{i:02d}" for i in range(1, 15)] + [f"C{i:02d}" for i in range(1, 7)] + [f"S{i:02d}" for i in range(1, 7)])
STARTER_FAILS = set([f"I{i:02d}" for i in range(1, 13)] + [f"A{i:02d}" for i in range(1, 15)] +
                    [f"R{i:02d}" for i in (1, 2, 3, 4, 5, 6, 7, 8, 10, 11)] + ["C01", "C02", "C04", "C05", "C06"])
VARIANT_IDS = ["ALT", "S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"]
LOGS_REQUIRED = ["verifier-reference.log", "verifier-starter.log", "discrimination.log", "mutation.log", "trial.log",
                 "milestones.log", "legacy-tests.log", "bench.log", "clean-repro.log", "check_package.log", "anti-cheat.log"]
INITIAL_FILES = ["manage.py", "requirements.txt", "emr_site/settings.py", "emr_site/urls.py", "emr_site/wsgi.py",
                 "records/models.py", "records/views.py", "records/migrations/0001_initial.py",
                 "scripts/gen_data.py", "scripts/seed.py", "tests/legacy/test_contracts.py",
                 "README.md", "Dockerfile", "docker-compose.yml", "Makefile"]
REFERENCE_EXTRA = ["records/migrations/0002_perf_indexes.py", "records/__init__.py"]


class Check:
    def __init__(self, item, ok, detail=""):
        self.item, self.ok, self.detail = item, bool(ok), str(detail)[:240]

    def as_dict(self):
        return {"item": self.item, "ok": self.ok, "detail": self.detail}


def is_excluded(rel: Path) -> bool:
    if any(part in EXCLUDED_DIRS for part in rel.parts[:-1]):
        return True
    if rel.name in EXCLUDED_FILES or rel.suffix in EXCLUDED_SUFFIXES:
        return True
    return False


def package_files():
    out = []
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        if is_excluded(rel):
            continue
        out.append(rel)
    out.sort(key=lambda r: r.as_posix())
    return out


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_text(rel):
    p = ROOT / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def exists(rel):
    return (ROOT / rel).exists()


def load_json(rel):
    try:
        return json.loads((ROOT / rel).read_text(encoding="utf-8"))
    except Exception:
        return None


def check_task():
    c = []
    t = read_text("task/TASK.md")
    kw = ("第 1 轮", "第 2 轮", "第 3 轮", "允许", "禁止", "SLO", "allergy_conflict", "ddi_conflict", "dose_exceeded",
          "abnormal", "finalize", "audit", "varchar_pattern_ops", "62")
    c.append(Check("task/TASK.md: 3 rounds + allowed/forbidden + SLO + API contract + 62 checks", len(t) > 4000 and all(k in t for k in kw),
                   f"len={len(t)} missing={[k for k in kw if k not in t][:4]}"))
    b = read_text("task/docs/BASELINE.md")
    r = read_text("task/docs/repro.md")
    c.append(Check("task/docs BASELINE.md + repro.md present with real numbers (20,000 / 30,000 / 9,797 / 50 / 21/62)",
                   len(b) > 1500 and len(r) > 1000 and all(k in b for k in ("20,000", "30,000", "9,797", "50", "21/62")) and "run_verifier.py" in r and "seed.py" in r))
    init = "task/initial/"
    missing = [f for f in INITIAL_FILES if not exists(init + f)]
    c.append(Check("initial workspace files present (Django project + scripts + legacy tests)", not missing, "missing: " + ", ".join(missing)))
    c.append(Check("initial really lacks the solution migration & still has 20 legacy tests",
                   not exists(init + "records/migrations/0002_perf_indexes.py")
                   and read_text(init + "tests/legacy/test_contracts.py").count("    def test_") == 20))
    iv = read_text(init + "records/views.py")
    c.append(Check("initial views are the naive R0 baseline (no R1/R2/R3 code)",
                   "initial 基线：不执行任何处方安全规则" in iv and "allergy_conflict" not in iv and "def fhir_patient" not in iv
                   and "def audit_verify" not in iv and "def encounter_finalize" not in iv and "_audit_chain_hash" not in iv))
    iu = read_text(init + "emr_site/urls.py")
    c.append(Check("initial urls only expose R0 routes (no finalize / fhir / admin audit verify)",
                   "finalize" not in iu and "fhir" not in iu and "audit/verify" not in iu and "api/labs" in iu))
    s = read_text(init + "scripts/seed.py")
    g = read_text(init + "scripts/gen_data.py")
    c.append(Check("deterministic seed=20270101 + full-scale defaults + UTC session in seed.py",
                   "SEED = 20270101" in g and "TIME ZONE 'UTC'" in s and "20000" in g and "30000" in g and "--scale" in s))
    c.append(Check("legacy test file references verifier/goldens/legacy_test_contracts.py (frozen contract)",
                   "verifier/goldens/legacy_test_contracts.py" in read_text(init + "tests/legacy/test_contracts.py")))
    blob = t + b + r
    c.append(Check("task docs contain no absolute Windows user paths", re.search(r"[A-Za-z]:[\\/]Users[\\/]", blob) is None))
    c.append(Check("TASK.md documents initial 21/62 FAIL and reference 62/62 PASS", "21/62" in t and "62/62" in t))
    return c


def check_solution():
    c = []
    ref = "solution/reference/"
    missing = [f for f in INITIAL_FILES + REFERENCE_EXTRA if not exists(ref + f)]
    c.append(Check("reference workspace files present (baseline + 0002_perf_indexes)", not missing, "missing: " + ", ".join(missing)))
    v = read_text(ref + "records/views.py")
    r1_kw = ("allergy_conflict", "dose_exceeded", "ddi_conflict", "warnings", "max_daily_mg", "DrugAllergyMap", 'status="active"')
    c.append(Check("reference views implement R1: allergy map / dose limit / severe DDI / moderate warnings", all(k in v for k in r1_kw),
                   f"missing={[k for k in r1_kw if k not in v]}"))
    r2_kw = ("def fhir_patient", '"resourceType": "Patient"', "http://hl7.org/fhir/StructureDefinition/Patient", "def _abnormal", '"abnormal": _abnormal(lr)')
    c.append(Check("reference views implement R2: FHIR R4 Patient + read-time abnormal", all(k in v for k in r2_kw),
                   f"missing={[k for k in r2_kw if k not in v]}"))
    r3_kw = ("def encounter_finalize", "already_finalized", "encounter_finalized", "def write_audit", "_audit_chain_hash",
             "def audit_verify", "masked=True", "def _mask")
    c.append(Check("reference views implement R3: finalize lock / hash-chain audit / verify / list PII masking", all(k in v for k in r3_kw),
                   f"missing={[k for k in r3_kw if k not in v]}"))
    m2 = read_text(ref + "records/migrations/0002_perf_indexes.py")
    c.append(Check("migration 0002 is additive: 7 AddIndex (patients name varchar_pattern_ops + 6 FK/audit columns), no RunSQL/DML",
                   m2.count("migrations.AddIndex(") == 7 and "varchar_pattern_ops" in m2 and "RunSQL" not in m2
                   and all(k in m2 for k in ("idx_patients_name", "idx_encounters_patient", "idx_diagnoses_encounter",
                                             "idx_medications_encounter", "idx_laborders_encounter", "idx_labresults_encounter",
                                             "idx_audit_entries_patient"))))
    same = True
    for rel in ("tests/legacy/test_contracts.py", "scripts/gen_data.py", "scripts/seed.py", "records/models.py", "records/migrations/0001_initial.py"):
        if sha256_file(ROOT / "task/initial" / rel) != sha256_file(ROOT / "solution/reference" / rel):
            same = False
    c.append(Check("goldens byte-identical between initial and reference (legacy tests, gen_data, seed, models, 0001)", same))
    pt = read_text("solution/reference-solution.patch")
    c.append(Check("solution/reference-solution.patch present and covers views.py + urls.py + 0002_perf_indexes.py",
                   len(pt) > 5000 and "records/views.py" in pt and "emr_site/urls.py" in pt and "0002_perf_indexes.py" in pt and "--- " in pt,
                   f"bytes={len(pt)}"))
    d = read_text("solution/DESIGN.md")
    c.append(Check("solution/DESIGN.md with root-cause / R1 / R2 / R3 / verifier notes",
                   len(d) > 1500 and all(k in d for k in ("根因", "过敏", "相互作用", "异常", "哈希链", "索引", "verifier"))))
    bn = read_text("solution/BENCHMARKS.md")
    c.append(Check("solution/BENCHMARKS.md with measured 62/62 & 21/62 & P95 & variant/mutation numbers",
                   len(bn) > 800 and "62/62" in bn and "21/62" in bn and "P95" in bn and "12/12" in bn and "ALL OK" in bn))
    ru = read_text(ref + "emr_site/urls.py")
    routes = ("api/healthz", "api/patients", "api/encounters", "finalize", "laborders/<int:lab_order_id>/result", "fhir/Patient/<str:mrn>",
              "admin/audit/verify", "ops/boom", "encounter_laborders")
    c.append(Check("reference urls expose all R0/R1/R2/R3 routes (incl. finalize, fhir, admin/audit/verify)", all(k in ru for k in routes),
                   f"missing={[k for k in routes if k not in ru]}"))
    return c


def check_verification():
    c = []
    rj = load_json("rubric.json")
    rm = read_text("rubric.md")
    okr = False
    det = ""
    if isinstance(rj, dict) and isinstance(rj.get("items"), list):
        items = rj["items"]
        cats = set(str(i.get("category", "")) for i in items)
        ids = [i.get("id") for i in items]
        okr = len(items) >= 25 and len(set(ids)) == len(ids) and all(i.get("criterion") and i.get("method") and i.get("evidence") for i in items) and {"视觉", "功能", "定量"} <= cats
        det = f"items={len(items)} cats={sorted(cats)}"
    c.append(Check("rubric.json: >=25 yes/no items covering 视觉/功能/定量 with method+evidence", okr, det))
    c.append(Check("rubric.md present and mirrors rubric.json (>1500 chars, mentions 视觉/功能/定量/是/否)",
                   len(rm) > 1500 and all(k in rm for k in ("视觉", "功能", "定量", "是/否"))))
    need = ["verifier/run_verifier.py", "verifier/oracle.py", "verifier/check_discrimination.py", "verifier/report.json",
            "verifier/starter-report.json", "verifier/discrimination-report.json", "verifier/mutation-report.json",
            "verifier/goldens/legacy_test_contracts.py", "verifier/goldens/gen_data.py", "verifier/goldens/seed.py",
            "verifier/goldens/schema_baseline.json"]
    miss = [f for f in need if not exists(f)]
    c.append(Check("verifier core files + goldens + 4 reports present", not miss, "missing: " + ", ".join(miss)))
    vroot = ROOT / "verifier/variants"
    vids, bad = [], []
    if vroot.is_dir():
        for d in sorted(vroot.iterdir()):
            vj = d / "variant.json"
            if vj.is_file():
                try:
                    spec = json.loads(vj.read_text(encoding="utf-8"))
                except Exception:
                    bad.append(d.name + ": bad json"); continue
                vids.append(spec.get("id"))
                for rel in (spec.get("files") or {}).values():
                    if not (d / rel).is_file():
                        bad.append(f"{spec.get('id')}: missing {rel}")
    c.append(Check("9 discrimination variants present (ALT + S1-S8) with variant.json + overlay files",
                   sorted(v for v in vids if v) == sorted(VARIANT_IDS) and not bad, f"ids={sorted(vids)} bad={bad[:2]}"))
    rep = load_json("verifier/report.json")
    ok_ref = False
    det = ""
    if isinstance(rep, dict) and isinstance(rep.get("checks"), list):
        ids = sorted(x.get("id") for x in rep["checks"])
        s = rep.get("summary", {})
        ok_ref = ids == sorted(CHECK_IDS) and s.get("total") == 62 and s.get("passed") == 62 and s.get("failed") == 0
        det = f"total={s.get('total')} passed={s.get('passed')} failed={s.get('failed')}"
    c.append(Check("verifier/report.json: reference 62/62 PASS with exact id set", ok_ref, det))
    ir = load_json("verifier/starter-report.json")
    ok_i = False
    det = ""
    if isinstance(ir, dict) and isinstance(ir.get("checks"), list):
        ids = sorted(x.get("id") for x in ir["checks"])
        s = ir.get("summary", {})
        failed = set(x["id"] for x in ir["checks"] if not x.get("ok"))
        ok_i = ids == sorted(CHECK_IDS) and s.get("total") == 62 and s.get("passed") == 21 and s.get("failed") == 41 and failed == STARTER_FAILS
        det = f"total={s.get('total')} passed={s.get('passed')} failed={s.get('failed')} match={failed == STARTER_FAILS}"
    c.append(Check("verifier/starter-report.json: initial 21/62 FAIL with exact 41 designed failures", ok_i, det))
    dr = load_json("verifier/discrimination-report.json")
    okd = False
    det = ""
    if isinstance(dr, dict) and isinstance(dr.get("variants"), list):
        vs = dr["variants"]
        ids = sorted(v.get("id") for v in vs)
        alt = [v for v in vs if v.get("id") == "ALT"]
        shorts = [v for v in vs if v.get("id") != "ALT"]
        alt_ok = len(alt) == 1 and alt[0].get("passed") == 62 and alt[0].get("failed") == 0 and alt[0].get("ok")
        shorts_ok = len(shorts) == 8 and all(v.get("expected_overall") == "FAIL" and v.get("failed", 0) >= 1 and v.get("ok") for v in shorts)
        okd = ids == sorted(VARIANT_IDS) and all(v.get("ok") for v in vs) and alt_ok and shorts_ok and bool(dr.get("ok"))
        det = f"ids={ids} alt_ok={alt_ok} shorts_ok={shorts_ok} all_ok={all(v.get('ok') for v in vs)}"
    c.append(Check("verifier/discrimination-report.json: ALT 62/62 PASS, S1-S8 each FAIL & hit must_fail", okd, det))
    mr = load_json("verifier/mutation-report.json")
    okm = False
    det = ""
    if isinstance(mr, dict):
        ms = mr.get("mutants") or []
        okm = mr.get("total") == 12 and mr.get("killed") == 12 and mr.get("alive") == 0 and len(ms) == 12 and all(x.get("killed") for x in ms)
        det = f"total={mr.get('total')} killed={mr.get('killed')} alive={mr.get('alive')}"
    c.append(Check("verifier/mutation-report.json: 12 logic mutants, all killed (alive=0)", okm, det))
    logs = ROOT / "logs"
    missing = [f for f in LOGS_REQUIRED if not (logs / f).is_file() or (logs / f).stat().st_size == 0]
    c.append(Check("logs/: required raw logs present & non-empty", not missing, "missing: " + ", ".join(missing)))
    c.append(Check("logs/verifier-reference.log shows 62/62 and logs/verifier-starter.log shows 21/62",
                   "62/62" in read_text("logs/verifier-reference.log") and "21/62" in read_text("logs/verifier-starter.log")))
    c.append(Check("logs/discrimination.log contains ALL OK; logs/mutation.log shows killed=12 alive=0; logs/clean-repro.log ends with clean-repro: OK",
                   "ALL OK" in read_text("logs/discrimination.log") and "killed=12" in read_text("logs/mutation.log")
                   and "alive=0" in read_text("logs/mutation.log") and "clean-repro: OK" in read_text("logs/clean-repro.log")))
    c.append(Check("logs/trial.log shows 3-tier trial and logs/milestones.log shows MILESTONES 5/5 OK",
                   "empty" in read_text("logs/trial.log") and "full" in read_text("logs/trial.log") and "MILESTONES 5/5 OK" in read_text("logs/milestones.log")))
    c.append(Check("logs/legacy-tests.log shows Ran 20 tests OK; logs/bench.log has p95 ms numbers",
                   "Ran 20 tests" in read_text("logs/legacy-tests.log") and "OK" in read_text("logs/legacy-tests.log")
                   and "p95" in read_text("logs/bench.log") and "ms" in read_text("logs/bench.log")))
    rv = read_text("verifier/run_verifier.py")
    c.append(Check("verifier harness is black-box: run_verifier.py never imports target modules (records./emr_site)",
                   "import records" not in rv and "from records" not in rv and "import emr_site" not in rv and "oracle" in rv))
    orc = read_text("verifier/oracle.py")
    c.append(Check("oracle.py carries golden digests + independent recomputation helpers",
                   "TABLE_DIGESTS" in orc and "GOLDEN_SHA256" in orc and "def audit_chain" in orc and "def table_digest" in orc and "def compute_abnormal" in orc))
    sb = load_json("verifier/goldens/schema_baseline.json")
    c.append(Check("verifier/goldens/schema_baseline.json holds the 80 baseline columns", isinstance(sb, dict) and len(sb.get("columns") or []) == 80))
    ac = load_json("audit/anti_cheat_checks.json")
    c.append(Check("audit/anti_cheat_checks.json: all checks pass (>=16)", isinstance(ac, dict) and ac.get("all_pass") is True and ac.get("total", 0) >= 16,
                   f"passed={ac.get('passed') if isinstance(ac, dict) else None}/{ac.get('total') if isinstance(ac, dict) else None}"))
    mt_files = ["trial/model-trial/prompt.txt", "trial/model-trial/transcript.json", "trial/model-trial/transcript-manifest.json",
                "trial/model-trial/session-meta.json", "trial/model-trial/verifier-report.json", "trial/model-trial/safety-scan.json"]
    mt_missing = [f for f in mt_files if not exists(f)]
    mt = load_json("trial/model-trial/verifier-report.json") or {}
    mt_ok = not mt_missing and len(mt.get("checks") or []) == 62
    c.append(Check("trial/model-trial: real independent model trial evidence present (prompt, transcript+manifest, session-meta, official verifier report, safety scan)",
                   mt_ok, f"missing={mt_missing} model_score={mt.get('summary', {}).get('passed')}/62"))
    return c


def check_provenance():
    c = []
    for f in ["README.md", "SOURCES.md", "THIRD-PARTY.md", "UNIQUENESS.md"]:
        c.append(Check(f"{f} present (>=400 chars)", exists(f) and len(read_text(f)) >= 400))
    lic = read_text("LICENSE")
    c.append(Check("LICENSE: MIT + explicit bilingual AI training / evaluation / rewrite permission",
                   "MIT" in lic and ("AI" in lic or "人工智能" in lic) and "训练" in lic and "评测" in lic and "改写" in lic
                   and "training" in lic.lower() and "evaluation" in lic.lower()))
    src = read_text("SOURCES.md")
    c.append(Check("SOURCES.md: original + synthetic data + no real data / credentials / PII",
                   "合成" in src and "原创" in src and ("无真实" in src or "不含真实" in src) and "MIT" in src))
    for f in ["tools/check_package.py", "tools/make_manifest.py", "tools/mutate_tests.py", "tools/run_trial.py",
              "tools/run_anti_cheat.py", "task.toml", "instruction.md", "environment/Dockerfile", "solution/solve.sh", "tests/test.sh"]:
        c.append(Check(f"{f} present", exists(f)))
    for f in ["milestones/milestones.md", "milestones/milestones.json", "milestones/run_all.py", "trial/TRIAL.md", "trial/trial.json",
              "audit/ANTI_CHEAT.md", "audit/anti_cheat_checks.json", "records/timeline.json", "records/tokens.json",
              "records/timestamps.md", "records/tokens.md", "records/trajectory_template.json"]:
        c.append(Check(f"{f} present", exists(f)))
    cps = [f"milestones/checkpoints/checkpoint_m{i}.py" for i in range(1, 6)]
    c.append(Check("5 milestone checkpoint scripts present", all(exists(f) for f in cps)))
    cklog = read_text("logs/check_package.log")
    c.append(Check("logs/check_package.log present with check_package raw output (contains 'parts present')", len(cklog) > 50 and "parts present" in cklog))
    return c


def manifest_check():
    mp = ROOT / MANIFEST_NAME
    if not mp.is_file():
        return False, "manifest: not present (run tools/make_manifest.py)", None
    files = package_files()
    exp = {rel.as_posix(): sha256_file(ROOT / rel) for rel in files}
    act = {}
    for ln in mp.read_text(encoding="utf-8").splitlines():
        if "  " in ln:
            h, rel = ln.split("  ", 1)
            act[rel] = h
    missing = sorted(set(exp) - set(act))
    extra = sorted(set(act) - set(exp))
    mism = sorted(k for k in set(exp) & set(act) if exp[k] != act[k])
    ok = not missing and not extra and not mism
    line = f"manifest: {'ok' if ok else 'MISMATCH'} ({len(files)} files, {len(missing)} missing, {len(extra)} extra, {len(mism)} mismatched)"
    if not ok:
        line += " :: " + "; ".join((missing + extra + mism)[:5])
    return ok, line, {"files": len(files), "missing": len(missing), "extra": len(extra), "mismatched": len(mism)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args()
    parts = {}
    all_checks = []
    for key, fn, title in (("task", check_task, "1/4 task"), ("solution", check_solution, "2/4 solution"),
                           ("verification", check_verification, "3/4 verification"), ("provenance", check_provenance, "4/4 provenance")):
        checks = fn()
        ok = all(c.ok for c in checks)
        parts[key] = {"ok": ok, "checks": [c.as_dict() for c in checks]}
        passed = sum(1 for c in checks if c.ok)
        print(f"[{title}] {passed}/{len(checks)} checks {'OK' if ok else 'FAIL'}")
        for c in checks:
            if not c.ok:
                print(f"    - FAIL: {c.item}" + (f" :: {c.detail}" if c.detail else ""))
        all_checks.extend(checks)
    n_ok = sum(1 for p in parts.values() if p["ok"])
    print(f"{n_ok}/4 parts present")
    mok, mline, mstat = manifest_check()
    print(mline)
    report = {
        "package": "clawhunt-18094-b4-clinicemr-multiround-evolution",
        "policy": "b4-clinicemr-evolution-18094-v1",
        "parts": parts,
        "summary": {"parts_present": n_ok, "parts_total": 4, "checks_total": len(all_checks),
                    "checks_passed": sum(1 for c in all_checks if c.ok), "manifest": mstat},
    }
    if not args.no_write:
        (ROOT / REPORT_NAME).write_text(json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {REPORT_NAME}")
    ok_all = n_ok == 4 and (mok if (ROOT / MANIFEST_NAME).is_file() else True)
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
