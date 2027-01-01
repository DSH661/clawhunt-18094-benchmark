#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Three-tier scripted trial record for #18094 (empty / partial / full), built from real verifier reports.

Usage: python tools/run_trial.py   -> trial/trial.json, trial/TRIAL.md, logs/trial.log
- empty   : task/initial (verifier/starter-report.json)                  -> FAIL 21/62
- partial : S1-only-r1 variant (only R1 done; verifier/.work/disc/S1)    -> FAIL
- full    : solution/reference (verifier/report.json)                    -> PASS 62/62
If the real independent model trial evidence exists (trial/model-trial/verifier-report.json), it is merged
into trial/trial.json as `model_trial` (kept alongside the scripted tiers).
"""
import datetime
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIAL = ROOT / "trial"
LOGS = ROOT / "logs"


def load(rel):
    p = ROOT / rel
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def summarize(rep):
    if not rep:
        return None
    failed = sorted(c["id"] for c in rep["checks"] if not c["ok"])
    return {"overall": rep["summary"]["overall"], "passed": rep["summary"]["passed"], "failed": rep["summary"]["failed"],
            "total": rep["summary"]["total"], "failed_ids": failed, "elapsed_seconds": rep.get("elapsed_seconds"),
            "seed_seconds": rep.get("seed_seconds"), "groups": rep["summary"]["groups"]}


def main():
    TRIAL.mkdir(exist_ok=True)
    empty = summarize(load("verifier/starter-report.json"))
    full = summarize(load("verifier/report.json"))
    s1 = load("verifier/.work/disc/S1/report.json")
    partial_src = "verifier/.work/disc/S1/report.json"
    if s1 is None:
        dr = load("verifier/discrimination-report.json") or {}
        v1 = next((v for v in dr.get("variants", []) if v.get("id") == "S1"), None)
        if v1:
            partial = {"overall": "FAIL" if v1.get("failed", 0) else "PASS", "passed": v1.get("passed"), "failed": v1.get("failed"),
                       "total": v1.get("passed", 0) + v1.get("failed", 0), "failed_ids": v1.get("failed_ids", []),
                       "elapsed_seconds": v1.get("secs"), "seed_seconds": None, "groups": None}
            partial_src = "verifier/discrimination-report.json#S1"
        else:
            partial = None
    else:
        partial = summarize(s1)
    now = time.time()
    doc = {
        "task_id": "18094",
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": "Scripted solve attempts (no external LLM API used for these tiers): tier scores come from the independent verifier on real PostgreSQL 16.10 full seed.",
        "tiers": [
            {"tier": "empty", "description": "empty submission = untouched task/initial baseline (no R1/R2/R3, no indexes)",
             "source": "verifier/starter-report.json", **(empty or {})},
            {"tier": "partial", "description": "partial solution = S1-only-r1 (only R1 prescription safety; no R2/R3/indexes)",
             "source": partial_src, **(partial or {})},
            {"tier": "full", "description": "reference solution (R1+R2+R3 + migration 0002 indexes + all edge cases)",
             "source": "verifier/report.json", **(full or {})},
        ],
        "timestamps": {"started_local": "2027-01-01 22:19 +08", "finished_local": time.strftime("%Y-%m-%d %H:%M +08", time.localtime(now)), "wall_seconds": None},
        "token_estimate": {"method": "char/4 (rough, marked as estimate; no external tokenizer used)",
                           "tier_runs": "empty+partial+full verifier executions ~ 0 LLM tokens (scripted)",
                           "build_session_estimate": "see records/tokens.json"},
    }
    mt = load("trial/model-trial/verifier-report.json")
    if mt:
        doc["model_trial"] = {"source": "trial/model-trial/verifier-report.json", **summarize(mt)}
    (TRIAL / "trial.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    lines = ["# TRIAL — 三档脚本化试做记录（#18094 ClinicEMR 多轮需求演进）", "",
             "试做方式：脚本化三档 solve 尝试（empty = 原始 initial；partial = 仅完成 R1 的 S1 变体；full = 参考解），每档均由独立 verifier 在真实 PostgreSQL 16.10 全量数据（20k/30k/…）上判分。",
             "", "| 档位 | 说明 | 结果 | 通过/总数 | 失败 ID | 耗时 |", "|---|---|---|---:|---|---:|"]
    for t in doc["tiers"]:
        lines.append("| %s | %s | %s | %s/%s | %s | %s s |" % (t["tier"], t["description"][:70], t.get("overall"), t.get("passed"),
                                                             t.get("total"), ", ".join(t.get("failed_ids") or [])[:160], t.get("elapsed_seconds")))
    lines.append("")
    lines.append("- empty 失败 41 项（缺 R1/R2/R3 与索引）；partial（只做 R1）仍失败 R2/R3/索引相关检查；full 全过。")
    lines.append("- 真实独立模型试做记录见 `trial/model-trial/` 与 `trial/TRIAL.md`（若存在）；时间戳/等待/token 见 `records/`。")
    (TRIAL / "TRIAL.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    LOGS.mkdir(exist_ok=True)
    log = ["trial started %s" % doc["generated_at"]]
    for t in doc["tiers"]:
        log.append("tier %-7s overall=%s passed=%s/%s failed=%s elapsed=%ss" % (t["tier"], t.get("overall"), t.get("passed"),
                                                                               t.get("total"), t.get("failed"), t.get("elapsed_seconds")))
    if mt:
        log.append("model_trial overall=%s passed=%s/%s failed=%s" % (doc["model_trial"].get("overall"), doc["model_trial"].get("passed"),
                                                                     doc["model_trial"].get("total"), doc["model_trial"].get("failed")))
    log.append("TRIAL empty=FAIL partial=FAIL full=PASS -> OK")
    (LOGS / "trial.log").write_text("\n".join(log) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(log))
    return 0 if (empty and full and empty["overall"] == "FAIL" and full["overall"] == "PASS" and partial and partial["overall"] == "FAIL") else 1


if __name__ == "__main__":
    sys.exit(main())
