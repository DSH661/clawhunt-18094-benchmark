#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Anti-cheat audit for #18094 (16 checks). Recomputes evidence from the package itself and writes
audit/anti_cheat_checks.json. Usage: python tools/run_anti_cheat.py"""
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "audit" / "anti_cheat_checks.json"


def rd(rel):
    p = ROOT / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def sha(rel):
    p = ROOT / rel
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""


def main():
    checks = []

    def add(cid, name, ok, evidence):
        checks.append({"id": cid, "check": name, "pass": bool(ok), "evidence": str(evidence)[:260]})

    rv = rd("verifier/run_verifier.py")
    orc = rd("verifier/oracle.py")
    add("A01", "verifier/oracle never import target modules",
        not re.search(r"(^|\n)\s*(import|from)\s+(records|emr_site)\b", rv + "\n" + orc), "static scan of verifier/*.py")
    add("A02", "verifier creates & drops a throw-away database per run",
        "CREATE DATABASE" in rv and "DROP DATABASE IF EXISTS %s WITH (FORCE)" in rv and "emr_v18094_%d_%d" in rv,
        "run_verifier.py setup()/teardown()")
    add("A03", "oracle recomputes expectations with independent SQL / crypto (no target view code)",
        "def table_digest" in orc and "def audit_chain" in orc and "def compute_abnormal" in orc and "def fhir_expected" in orc,
        "verifier/oracle.py: table_digest/audit_chain/compute_abnormal/fhir_expected")
    add("A04", "fixture ids picked dynamically from seeded data (no hard-coded row ids)",
        "def pick_fixtures" in orc and "ORDER BY id LIMIT 1" in orc and 'fx.get("dirty_labs")' in rv and 'fx.get("over_limit_med")' in rv,
        "pick_fixtures() queries actual DB (patients/encounter/dirty labs/over-limit med)")
    add("A05", "verifier runs target's own migrate/seed/runserver in a temp copy (black-box)",
        "shutil.copytree" in rv and "manage.py" in rv and "scripts/seed.py" in rv and "runserver" in rv,
        "setup() copies target to temp dir and starts its runserver on a random localhost port")
    rep = json.loads(rd("verifier/report.json") or "{}")
    by = {c.get("id"): c for c in rep.get("checks", [])}
    add("A06", "golden table digests embedded in oracle + verified by G02 on reference run",
        all(k in orc for k in ("TABLE_DIGESTS", "GOLDEN_SHA256", "schema_baseline.json")) and by.get("G02", {}).get("ok") is True
        and "mismatched=[]" in str(by.get("G02", {}).get("evidence")), "oracle TABLE_DIGESTS + report G02 evidence")
    add("A07", "legacy contract tests frozen: byte-identical initial/reference/golden, 20 tests",
        sha("task/initial/tests/legacy/test_contracts.py") == sha("solution/reference/tests/legacy/test_contracts.py") == sha("verifier/goldens/legacy_test_contracts.py")
        and rd("task/initial/tests/legacy/test_contracts.py").count("    def test_") == 20, "sha256 match x3, 20 def test_")
    starter = json.loads(rd("verifier/starter-report.json") or "{}")
    add("A08", "starter (empty submission) fails verifier with exact designed score 21/62",
        starter.get("summary", {}).get("overall") == "FAIL" and starter.get("summary", {}).get("passed") == 21
        and starter.get("summary", {}).get("failed") == 41, "verifier/starter-report.json 21/62 FAIL (41 failed)")
    dr = json.loads(rd("verifier/discrimination-report.json") or "{}")
    vs = dr.get("variants") or []
    alt = [v for v in vs if v.get("id") == "ALT" and v.get("passed") == 62 and v.get("failed") == 0 and v.get("ok")]
    shorts = [v for v in vs if v.get("id") != "ALT" and v.get("expected_overall") == "FAIL" and v.get("failed", 0) >= 1 and v.get("ok")]
    add("A09", "discrimination: ALT 62/62 PASS, S1-S8 all FAIL with must_fail hits (report ok)",
        len(vs) == 9 and len(alt) == 1 and len(shorts) == 8 and dr.get("ok") is True,
        f"variants={len(vs)} alt_ok={len(alt)} shorts_fail_ok={len(shorts)} report_ok={dr.get('ok')}")
    mr = json.loads(rd("verifier/mutation-report.json") or "{}")
    add("A10", "mutation testing: 12 logic mutants, all killed", mr.get("total") == 12 and mr.get("killed") == 12 and mr.get("alive") == 0,
        f"total={mr.get('total')} killed={mr.get('killed')} alive={mr.get('alive')}")
    net_blob = (rv + orc).replace("http://hl7.org/fhir/StructureDefinition/Patient", "").replace("http://clinicemr.test/fhir/mrn", "")
    add("A11", "verifier only talks to localhost/own DB (no external network)",
        "127.0.0.1" in rv and not re.search(r"https?://(?!127\.0\.0\.1)", net_blob), "URL scan: no external http(s) endpoints (FHIR namespace literals excluded)")
    blob = "\n".join(rd(f) for f in ("README.md", "task/TASK.md", "solution/DESIGN.md", "verifier/run_verifier.py",
                                     "verifier/oracle.py", "task/initial/scripts/gen_data.py"))
    secrets = re.findall(r"(sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----)", blob)
    add("A12", "no credentials / private keys / tokens embedded in package sources", not secrets, f"pattern hits={len(secrets)}")
    add("A13", "dataset is synthetic: gen_data generates names/values deterministically (no real patient records)",
        "def gen_patients" in rd("task/initial/scripts/gen_data.py") and "SURNAMES" in rd("task/initial/scripts/gen_data.py")
        and "无真实" in rd("SOURCES.md") and "合成" in rd("SOURCES.md"), "synthetic generator + SOURCES.md")
    ids = [c.get("id") for c in rep.get("checks", [])]
    add("A14", "reference report has exact 62 unique check ids, all ok",
        len(ids) == 62 and len(set(ids)) == 62 and all(c.get("ok") for c in rep.get("checks", []))
        and rep.get("summary", {}).get("passed") == 62, f"ids={len(ids)} unique={len(set(ids))} passed={rep.get('summary', {}).get('passed')}")
    mt_meta = json.loads(rd("trial/model-trial/session-meta.json") or "{}")
    mt_rep = json.loads(rd("trial/model-trial/verifier-report.json") or "{}")
    mt_manifest = json.loads(rd("trial/model-trial/transcript-manifest.json") or "{}")
    tr_sha = sha("trial/model-trial/transcript.json")
    add("A15", "real independent model trial recorded: transcript sha matches manifest, session succeeded, official verifier ran",
        bool(mt_manifest) and tr_sha == mt_manifest.get("transcript_sha256_full") and mt_meta.get("idle_outcome") == "succeeded"
        and (mt_meta.get("model") or {}).get("providerID") == "opencode-go" and len(mt_rep.get("checks", [])) == 62,
        f"session={mt_meta.get('session_id')} sha_ok={tr_sha == mt_manifest.get('transcript_sha256_full')} "
        f"model={(mt_meta.get('model') or {}).get('providerID')}/{(mt_meta.get('model') or {}).get('id')} "
        f"score={mt_rep.get('summary', {}).get('passed')}/62")
    sc = json.loads(rd("trial/model-trial/safety-scan.json") or "{}")
    rf = json.loads(rd("trial/model-trial/run1_failed/run1_failed.json") or "{}")
    add("A16", "model-trial anti-cheat scan clean (0 outside/forbidden/network/imports) and frozen files unchanged",
        bool(sc) and not sc.get("outside_path_access") and not sc.get("forbidden_hits") and not sc.get("network_hits")
        and sc.get("non_allowed_imports_count") == 0 and sc.get("legacy_unchanged") and sc.get("frozen_ok")
        and (not rf or rf.get("idle_outcome") == "failed"),
        f"outside={len(sc.get('outside_path_access') or [])} forbidden={len(sc.get('forbidden_hits') or [])} "
        f"network={len(sc.get('network_hits') or [])} imports={sc.get('non_allowed_imports_count')} "
        f"legacy_ok={sc.get('legacy_unchanged')} frozen_ok={sc.get('frozen_ok')}")
    ok_n = sum(1 for c in checks if c["pass"])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"task_id": "18094", "total": len(checks), "passed": ok_n, "all_pass": ok_n == len(checks),
                               "checks": checks}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for c in checks:
        print(("[PASS] " if c["pass"] else "[FAIL] ") + c["id"] + " " + c["check"] + " | " + c["evidence"])
    print("ANTI_CHEAT %d/%d %s" % (ok_n, len(checks), "OK" if ok_n == len(checks) else "FAILED"))
    return 0 if ok_n == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
