# -*- coding: utf-8 -*-
"""M1 checkpoint: baseline reproduction & frozen contract (task docs + initial workspace + 20 frozen legacy tests)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _lib


def main():
    t = _lib.read("task/TASK.md")
    b = _lib.read("task/docs/BASELINE.md")
    r = _lib.read("task/docs/repro.md")
    docs_ok = (len(t) > 4000 and all(k in t for k in ("第 1 轮", "第 2 轮", "第 3 轮"))
               and all(k in b for k in ("20,000", "30,000", "9,797", "50", "21/62")) and "run_verifier.py" in r)
    lt = _lib.read("task/initial/tests/legacy/test_contracts.py")
    frozen_ok = (lt.count("    def test_") == 20
                 and _lib.sha("task/initial/tests/legacy/test_contracts.py") == _lib.sha("verifier/goldens/legacy_test_contracts.py")
                 == _lib.sha("solution/reference/tests/legacy/test_contracts.py"))
    init_ok = (not (Path(_lib.PKG) / "task/initial/records/migrations/0002_perf_indexes.py").exists()
               and "initial 基线：不执行任何处方安全规则" in _lib.read("task/initial/records/views.py")
               and "def fhir_patient" not in _lib.read("task/initial/records/views.py"))
    chk = _lib.run([_lib.PY, "-X", "utf8", "manage.py", "check"], cwd=_lib.PKG / "task" / "initial", timeout=120)
    ok = docs_ok and frozen_ok and init_ok and chk.returncode == 0
    _lib.finish("M1", "baseline reproduction & frozen contract", ok,
                {"docs": docs_ok, "frozen_legacy_20": frozen_ok, "initial_baseline": init_ok, "manage_check_rc": chk.returncode})


if __name__ == "__main__":
    main()
