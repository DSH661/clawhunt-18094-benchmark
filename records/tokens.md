# Token 估算（tokens）

方法：**char/4 粗估**（已明确标注为估算，未使用外部 tokenizer）；真实模型试做的 token（若有）为 OpenCode 会话库原始字段实测值。

| 范围 | 字符数 | 估算 token |
|---|---:|---:|
| task docs (TASK/BASELINE/repro) | 22561 | 5640 |
| initial workspace (code + tests + scripts) | 69092 | 17273 |
| reference solution (code + migrations + docs) | 90833 | 22708 |
| verifier (run_verifier + oracle + goldens + variants + reports) | 397095 | 99274 |
| docs/rubric/milestones/trial/audit/records/tools | 792348 | 198087 |
| logs raw outputs | 10732 | 2683 |
| **合计** | **1382661** | **345665** |

## 真实模型试做 token（实测，非估算）

来源：OpenCode 会话数据库原始字段（见 `trial/model-trial/session-meta.json`）。

| 字段 | 值 |
|---|---:|
| input | 55393 |
| output | 28305 |
| reasoning | 32241 |
| cache_read | 3139840 |
| cache_write | 0 |
