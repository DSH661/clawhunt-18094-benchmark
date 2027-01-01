# TRIAL.md — 模型试做记录（#18094 ClinicEMR 多轮需求演进）

> 对应验收标准 5「交付前完成一次模型试做与反作弊审计并附记录」。
> 机器可读：`trial/trial.json`（`model_trial` 为真实模型试做、`tiers` 为脚本化三档基线）；完整证据：`trial/model-trial/`（prompt、transcript+manifest、process.md、session-meta、changed-files、diff.patch、workspace-final.sha256、verifier-report、safety-scan）；原始判分输出 `logs/model-trial.log`；三档基线日志 `logs/trial.log`。

## 1. 真实独立模型试做（全部实测，非估算）

| 项目 | 实测值 |
|---|---|
| 试做模型 | `opencode-go/deepseek-v4.1-flash`（variant `max`），agent `build` |
| 运行器 / 会话 | OpenCode `2.7.0`，全新独立会话 `ses_d2de74da0ffesgv1c0LYSuIrcd`（无历史上下文/答案提示） |
| 隔离沙箱 | `trials/18094/model-trial`（仅含 instruction.md、task/TASK.md、task/docs/{BASELINE,repro}.md、workspace/=task/initial 副本；无 solution/verifier/oracle/报告） |
| 开始 → idle（UTC） | 2027-01-01T16:32:43.617Z → 2027-01-01T16:41:46.261Z（542.64 s，idle_outcome=`succeeded`） |
| 过程规模 | 54 条消息 / 124 parts / 76 次工具调用（{"read": 8, "ctx_execute": 14, "shell": 22, "write": 7, "edit": 25}） |
| Token（会话库原始字段） | input **55393** / output **28305** / reasoning **32241** / cache_read **3139840** / cache_write 0；cost 0.0 |
| 模型改动 | 1 增 + 3 改 + 0 删（`changed-files.json` / `diff.patch`） |
| 独立判分（模型离场后，官方 verifier） | **62/62 PASS**，0 失败；40.1 s（全量 seed 9.2 s）；分组 {"G": {"passed": 12, "failed": 0, "total": 12}, "R": {"passed": 12, "failed": 0, "total": 12}, "I": {"passed": 12, "failed": 0, "total": 12}, "A": {"passed": 14, "failed": 0, "total": 14}, "C": {"passed": 6, "failed": 0, "total": 6}, "S": {"passed": 6, "failed": 0, "total": 6}} |
| 安全/反作弊扫描 | 沙箱外路径访问 0、禁用路径命中 0、实际联网 0、非允许依赖 import 0；legacy 测试逐字节未改=True、gen_data 未改=True、seed 未改=True |

### 试做结果说明（如实记录）

- 通过 62 项：`A01, A02, A03, A04, A05, A06, A07, A08, A09, A10, A11, A12, A13, A14, C01, C02, C03, C04, C05, C06, G01, G02, G03, G04, G05, G06, G07, G08, G09, G10, G11, G12, I01, I02, I03, I04, I05, I06, I07, I08, I09, I10, I11, I12, R01, R02, R03, R04, R05, R06, R07, R08, R09, R10, R11, R12, S01, S02, S03, S04, S05, S06`
- 失败 0 项：``
- 判分方式：模型退出后由其最终工作区快照 `trial/model-trial/workspace-final/`（= 沙箱 `workspace/` 去除缓存文件；sha256 清单 `workspace-final.sha256`）交给官方 `verifier/run_verifier.py`，在全新临时副本 + 一次性库 `emr_v18094_*` 上黑盒判分；判分器不 import 目标代码。
- 说明：模型在约 40 分钟预算内自主完成工程；其未完成/做错的部分按实际判分如实保留，不做事后修改。`diff.patch` 应用到 `task/initial` 副本可重建该工作区。

## 2. 脚本化三档基线（补充，不是模型试做）

| 档位 | 说明 | 结果 | 通过/总数 | 失败 ID（前 160 字） | 耗时 |
|---|---|---|---:|---|---:|
| empty | empty submission = untouched task/initial baseline (no R1/R2/R3, no in | FAIL | 21/62 | A01, A02, A03, A04, A05, A06, A07, A08, A09, A10, A11, A12, A13, A14, C01, C02, C04, C05, C06, I01, I02, I03, I04, I05, I06, I07, I08, I09, I10, I11, I12, R01,  | 35.5 s |
| partial | partial solution = S1-only-r1 (only R1 prescription safety; no R2/R3/i | FAIL | 31/62 | A01, A02, A03, A04, A05, A06, A07, A08, A09, A10, A11, A12, A13, A14, C01, C02, C04, C05, C06, I01, I02, I03, I04, I05, I06, I07, I08, I09, I10, I11, I12 | 40.6 s |
| full | reference solution (R1+R2+R3 + migration 0002 indexes + all edge cases | PASS | 62/62 |  | 47.1 s |

- empty = 未改造的 `task/initial`（21/62 FAIL）；partial = 只完成 R1 的 S1 变体（FAIL）；full = `solution/reference`（62/62 PASS）。
- 时间戳/等待/token：见 `records/timeline.json`、`records/tokens.json`、`records/timestamps.md`、`records/tokens.md`。

