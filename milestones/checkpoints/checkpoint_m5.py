# -*- coding: utf-8 -*-
"""M5 checkpoint: regression (62/62 vs 21/62), discrimination, mutation, patch & package manifest."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _lib


def main():
    rep = _lib.load_json("verifier/report.json") or {}
    st = _lib.load_json("verifier/starter-report.json") or {}
    dr = _lib.load_json("verifier/discrimination-report.json") or {}
    mr = _lib.load_json("verifier/mutation-report.json") or {}
    ref_ok = rep.get("summary", {}).get("passed") == 62 and rep.get("summary", {}).get("failed") == 0
    st_ok = st.get("summary", {}).get("passed") == 21 and st.get("summary", {}).get("failed") == 41
    vs = dr.get("variants") or []
    alt = [v for v in vs if v.get("id") == "ALT" and v.get("passed") == 62 and v.get("failed") == 0]
    shorts = [v for v in vs if v.get("id") != "ALT" and v.get("expected_overall") == "FAIL" and v.get("failed", 0) >= 1 and v.get("ok")]
    disc_ok = dr.get("ok") is True and len(vs) == 9 and len(alt) == 1 and len(shorts) == 8
    mut_ok = mr.get("total") == 12 and mr.get("killed") == 12 and mr.get("alive") == 0
    pt = _lib.read("solution/reference-solution.patch")
    patch_ok = len(pt) > 5000 and "records/views.py" in pt and "0002_perf_indexes.py" in pt and "emr_site/urls.py" in pt
    manifest_ok = (_lib.PKG / "MANIFEST.sha256").is_file() and (len(_lib.read("MANIFEST.sha256").splitlines()) > 50)
    logs = ["verifier-reference.log", "verifier-starter.log", "discrimination.log", "mutation.log", "trial.log",
            "milestones.log", "legacy-tests.log", "bench.log", "clean-repro.log", "check_package.log", "anti-cheat.log"]
    logs_ok = all((_lib.PKG / "logs" / f).is_file() and (_lib.PKG / "logs" / f).stat().st_size > 0 for f in logs)
    ok = ref_ok and st_ok and disc_ok and mut_ok and patch_ok and manifest_ok and logs_ok
    _lib.finish("M5", "regression, discrimination, mutation & delivery", ok,
                {"reference_62_62": ref_ok, "starter_21_62": st_ok, "discrimination_ok": disc_ok, "mutation_12_12": mut_ok,
                 "patch_ok": patch_ok, "manifest_ok": manifest_ok, "logs_ok": logs_ok})


if __name__ == "__main__":
    main()
