#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate records/{timeline.json,timestamps.md,tokens.json,tokens.md,trajectory_template.json} for #18094.

Numbers are derived from real files: artifact mtimes (UTC) for the timeline, actual verifier reports for
durations/seed times, char/4 rough estimates for token counts, and (when present) actual OpenCode session
token fields from trial/model-trial/session-meta.json.
"""
from __future__ import annotations

import datetime
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REC = ROOT / "records"


def utc(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load(rel):
    p = ROOT / rel
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def mtime(rel):
    p = ROOT / rel
    return p.stat().st_mtime if p.exists() else None


def chars_of(rels):
    n = 0
    for rel in rels:
        p = ROOT / rel
        if p.is_file():
            n += len(p.read_text(encoding="utf-8", errors="replace"))
    return n


def dir_chars(sub):
    n = 0
    for p in (ROOT / sub).rglob("*"):
        if p.is_file() and "__pycache__" not in p.parts and ".work" not in p.parts and p.suffix not in (".pyc",):
            try:
                n += len(p.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                pass
    return n


def build_timeline():
    stages_def = [
        ("M1_initial", "initial 基线工作区（models/views/migrations/scripts/legacy tests）", "task/initial/records/views.py"),
        ("M1_legacy_tests", "20 条 legacy 契约测试冻结脚本", "task/initial/tests/legacy/test_contracts.py"),
        ("M1_seed_data", "确定性数据生成器 + 全量 seed 脚本", "task/initial/scripts/seed.py"),
        ("M2_reference_r1", "参考解 R1 处方安全视图（reference）", "solution/reference/records/views.py"),
        ("M2_golden_gen", "golden：gen_data.py 副本", "verifier/goldens/gen_data.py"),
        ("M3_reference_r2", "参考解 R2（FHIR + abnormal）路由", "solution/reference/emr_site/urls.py"),
        ("M4_migration_indexes", "参考解 R3 索引迁移 0002_perf_indexes.py", "solution/reference/records/migrations/0002_perf_indexes.py"),
        ("V_verifier_code", "独立 verifier（run_verifier.py + oracle.py + goldens）", "verifier/run_verifier.py"),
        ("V_reference_report", "verifier 参考解 62/62 PASS", "verifier/report.json"),
        ("V_starter_report", "verifier 初始态 21/62 FAIL", "verifier/starter-report.json"),
        ("V_discrimination", "9 变体判别报告（ALT PASS，S1–S8 FAIL）", "verifier/discrimination-report.json"),
        ("V_mutation", "12 逻辑变异体报告", "verifier/mutation-report.json"),
        ("V_milestones", "5 个里程碑检查点记录", "logs/milestones.log"),
        ("V_trial", "三档脚本化试做 + 真实模型试做记录", "trial/trial.json"),
        ("V_package_report", "打包自检 package-report.json", "package-report.json"),
        ("V_manifest", "MANIFEST.sha256", "MANIFEST.sha256"),
        ("V_check_package_log", "logs/check_package.log", "logs/check_package.log"),
    ]
    rows = []
    for stage, desc, rel in stages_def:
        mt = mtime(rel)
        if mt is None:
            continue
        rows.append({"stage": stage, "description": desc, "artifact": rel, "completed_at": utc(mt), "epoch": round(mt, 1)})
    rows.sort(key=lambda r: r["epoch"])
    prev = None
    for r in rows:
        r["elapsed_from_prev_s"] = round(r["epoch"] - prev, 1) if prev is not None else 0.0
        r["wait_seconds"] = float(r["elapsed_from_prev_s"])
        prev = r["epoch"]
    rep = load("verifier/report.json") or {}
    starter = load("verifier/starter-report.json") or {}
    doc = {
        "task_id": "18094",
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": "completed_at = artifact file mtime in UTC (real filesystem timestamps); verifier durations from actual report JSON.",
        "started_local": "2027-01-01 22:19 +08 (14:19:47Z, claim start by W4-18094)",
        "verifier_reference": {"elapsed_seconds": rep.get("elapsed_seconds"), "seed_seconds": rep.get("seed_seconds")},
        "verifier_starter": {"elapsed_seconds": starter.get("elapsed_seconds"), "seed_seconds": starter.get("seed_seconds")},
        "stages": rows,
    }
    return doc


def build_tokens():
    scopes = [
        ("task docs (TASK/BASELINE/repro)", chars_of(["task/TASK.md", "task/docs/BASELINE.md", "task/docs/repro.md", "instruction.md"])),
        ("initial workspace (code + tests + scripts)", dir_chars("task/initial")),
        ("reference solution (code + migrations + docs)", dir_chars("solution/reference") + chars_of(["solution/DESIGN.md", "solution/BENCHMARKS.md"])),
        ("verifier (run_verifier + oracle + goldens + variants + reports)", dir_chars("verifier")),
        ("docs/rubric/milestones/trial/audit/records/tools", dir_chars("rubric.md") + sum(dir_chars(d) for d in ("milestones", "trial", "audit", "records", "tools")) + chars_of(["rubric.json", "README.md", "SOURCES.md", "THIRD-PARTY.md", "UNIQUENESS.md", "LICENSE"])),
        ("logs raw outputs", dir_chars("logs")),
    ]
    rows = [{"scope": s, "chars": n, "estimated_tokens_char4": round(n / 4)} for s, n in scopes]
    total_chars = sum(r["chars"] for r in rows)
    doc = {
        "task_id": "18094",
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "method": "char/4 rough estimate for package artifacts (supplementary); model-trial tokens (if present) are ACTUAL raw values from OpenCode session DB",
        "rows": rows,
        "total_chars": total_chars,
        "total_estimated_tokens": round(total_chars / 4),
        "session_notes": {
            "build_sessions": "W4-18094 (2027-01-01 22:19 +08 interrupted at 22:39 by quota) + W4-18094-b (handoff continuation)",
            "wall_clock": "see records/timeline.json",
            "tiers": "empty/partial/full scripted verifier runs use 0 LLM tokens; real model trial actuals in trial/model-trial/session-meta.json",
        },
    }
    mt = load("trial/model-trial/session-meta.json")
    if mt:
        doc["model_trial_tokens"] = mt.get("tokens") or {}
    return doc


def write_md_timestamps(tl):
    lines = ["# 时间戳记录（timestamps）", "",
             "> 每个阶段的 `completed_at` 取自对应产出文件的真实 mtime（UTC）；verifier 耗时/seed 耗时取自实际报告 JSON。", "",
             "| 阶段 | 完成时间 (UTC) | 距上一阶段 (s) | 说明 | 产出 |", "|---|---|---:|---|---|"]
    for r in tl["stages"]:
        lines.append("| %s | %s | %.1f | %s | `%s` |" % (r["stage"], r["completed_at"], r["elapsed_from_prev_s"], r["description"], r["artifact"]))
    rep = tl.get("verifier_reference") or {}
    st = tl.get("verifier_starter") or {}
    lines += ["", "## 实测等待/耗时（秒）", "",
              "- verifier 参考解整轮：**%s s**（其中全量 seed **%s s**）" % (rep.get("elapsed_seconds"), rep.get("seed_seconds")),
              "- verifier 初始态整轮：**%s s**（其中全量 seed **%s s**）" % (st.get("elapsed_seconds"), st.get("seed_seconds")),
              "- runserver 冷启动轮询等待：约 0.3–2 s（verifier setup 内 HTTP 轮询直至 /api/healthz 200）",
              "- 真实模型试做（若已完成）耗时与消息数见 `trial/model-trial/session-meta.json` 与 `trial/TRIAL.md`。"]
    (REC / "timestamps.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def write_md_tokens(tk):
    lines = ["# Token 估算（tokens）", "",
             "方法：**char/4 粗估**（已明确标注为估算，未使用外部 tokenizer）；真实模型试做的 token（若有）为 OpenCode 会话库原始字段实测值。", "",
             "| 范围 | 字符数 | 估算 token |", "|---|---:|---:|"]
    for r in tk["rows"]:
        lines.append("| %s | %d | %d |" % (r["scope"], r["chars"], r["estimated_tokens_char4"]))
    lines.append("| **合计** | **%d** | **%d** |" % (tk["total_chars"], tk["total_estimated_tokens"]))
    mt = tk.get("model_trial_tokens") or {}
    if mt:
        lines += ["", "## 真实模型试做 token（实测，非估算）", "",
                  "来源：OpenCode 会话数据库原始字段（见 `trial/model-trial/session-meta.json`）。", "",
                  "| 字段 | 值 |", "|---|---:|"]
        for k in ("input", "output", "reasoning", "cache_read", "cache_write", "cost"):
            if k in mt:
                lines.append("| %s | %s |" % (k, mt[k]))
    else:
        lines += ["", "真实模型试做 token 记录：见 `trial/model-trial/session-meta.json`。"]
    (REC / "tokens.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def trajectory_template():
    return {
        "task_id": "18094",
        "trajectory_version": 1,
        "fields": ["step", "phase", "action", "command_or_path", "started_at", "ended_at", "wait_seconds", "token_estimate", "result", "evidence"],
        "example_steps": [
            {"step": 1, "phase": "M1", "action": "migrate + full seed initial", "command_or_path": "manage.py migrate && scripts/seed.py",
             "wait_seconds": 9.4, "result": "20,000 patients / 30,000 encounters / ... / 7,000 allergies seeded", "evidence": "logs/verifier-starter.log"},
            {"step": 2, "phase": "M2", "action": "implement R1 prescription safety", "command_or_path": "solution/reference/records/views.py",
             "wait_seconds": 0, "result": "R group 12/12 on reference; S1 only-R1 variant passes R group and fails R2/R3", "evidence": "verifier/report.json (R01-R12); verifier/discrimination-report.json#S1"},
            {"step": 3, "phase": "M3", "action": "implement R2 FHIR + read-time abnormal", "command_or_path": "solution/reference/records/views.py; emr_site/urls.py",
             "wait_seconds": 0, "result": "I group 12/12; 50 stale stored_flag rows still computed at read time", "evidence": "verifier/report.json (I01-I12)"},
            {"step": 4, "phase": "M4", "action": "implement R3 finalize lock + hash-chain audit + masking + indexes", "command_or_path": "0002_perf_indexes.py; records/views.py",
             "wait_seconds": 0, "result": "A group 14/14, C group 6/6; 7 indexes valid; EXPLAIN no Seq Scan", "evidence": "verifier/report.json (A01-A14, C01-C06)"},
            {"step": 5, "phase": "M5", "action": "verifier + discrimination + mutation + package", "command_or_path": "verifier/run_verifier.py; verifier/check_discrimination.py; tools/mutate_tests.py; tools/check_package.py",
             "wait_seconds": 39.3, "result": "62/62 PASS; ALT 62/62; S1-S8 FAIL; 12/12 mutants killed", "evidence": "logs/check_package.log"},
        ],
    }


def main():
    REC.mkdir(exist_ok=True)
    tl = build_timeline()
    (REC / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    write_md_timestamps(tl)
    tk = build_tokens()
    (REC / "tokens.json").write_text(json.dumps(tk, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    write_md_tokens(tk)
    (REC / "trajectory_template.json").write_text(json.dumps(trajectory_template(), ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print("records written: timeline stages=%d total_chars=%d est_tokens=%d" % (len(tl["stages"]), tk["total_chars"], tk["total_estimated_tokens"]))


if __name__ == "__main__":
    main()
