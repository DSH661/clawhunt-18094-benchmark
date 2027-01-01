# repro.md — 稳定复现步骤（原生 PostgreSQL 16.10 + Python 3.12）

> 造题机为 Windows 11，**没有 Docker / make / bash 运行器**；`environment/Dockerfile`、`task/initial/docker-compose.yml`、`solution/solve.sh`、`tests/test.sh` 仅作 Harbor/参考交付（`solve.sh`/`test.sh` 已做 `bash -n` 静态语法检查），全部实测使用原生 PostgreSQL 16.10 + venv Python 3.12（Django 5.2.20、psycopg 3.3.11）。

## 0. 准备（一次性）

```powershell
# 任选一个可用的 PostgreSQL 16.10 实例（user=postgres / trust），下面以 127.0.0.1:54330 为例
$PY = "<venv>\Scripts\python.exe"      # 任意装好 requirements.txt 的 Python 3.12（造题机为 venv312）
$env:PYTHONUTF8 = "1"
$env:EMR_DB_HOST = "127.0.0.1"
$env:EMR_DB_PORT = "54330"
$env:EMR_DB_USER = "postgres"
$env:EMR_DB_PASSWORD = ""
$env:EMR_SECRET_KEY = "local-dev-secret"
$env:EMR_DEBUG = "0"
# 每次实验用独立库名（命名为 emr_18094_<purpose>），结束后可 DROP DATABASE ... WITH (FORCE)
$env:EMR_DB_NAME = "emr_18094_demo"
```

建库（用 psql 或任意客户端）：`CREATE DATABASE emr_18094_demo;`（若用 Docker：`docker compose up -d db` 暴露 54330 端口）。

## 1. 基线复现（initial）

```powershell
cd task\initial
& $PY -X utf8 manage.py migrate --noinput          # Applying records.0001_initial ... OK
& $PY -X utf8 scripts\seed.py                      # seed: OK patients=20000 encounters=30000 ... secs≈9
& $PY -X utf8 manage.py test tests.legacy -v 1     # Ran 20 tests ... OK
cd ..\..
```

## 2. 判分（独立 verifier，全量数据，临时一次性库）

```powershell
python -X utf8 verifier\run_verifier.py --target solution\reference --out verifier\report.json          # 62/62 PASS, 约 50 s
python -X utf8 verifier\run_verifier.py --target task\initial       --out verifier\starter-report.json # 21/62 FAIL
python -X utf8 verifier\check_discrimination.py    # 9 变体：ALT 62/62 PASS；S1–S8 FAIL 且命中 must_fail -> ALL OK（约 9 分钟）
python -X utf8 tools\mutate_tests.py               # 12 逻辑变异体全 killed（约 11 分钟）
```

verifier 用法：`run_verifier.py --target <工作区> --out <报告.json>`；环境变量 `EMR_DB_HOST/EMR_DB_PORT/EMR_DB_USER/EMR_DB_PASSWORD`（默认 `127.0.0.1:54330/postgres/空`）。
它在 `%TEMP%\emr_v18094_*` 复制目标工作区、创建一次性库 `emr_v18094_<pid>_<rand>`、跑目标的 `migrate`/`seed.py`/`runserver`（随机端口），结束后 `DROP DATABASE ... WITH (FORCE)` 并删除临时目录（`EMR_VERIFY_KEEP=1` 可保留现场调试）。

## 3. 参考解补丁验证

```powershell
# 在 task/initial 的副本上应用 patch，结果必须与 solution/reference 逐字节一致
$tmp = Join-Path $env:TEMP "emr18094_patch_check"
Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
Copy-Item -Recurse task\initial $tmp
git -C $tmp init -q
git -C $tmp -c core.autocrlf=false apply --whitespace=nowarn (Resolve-Path solution\reference-solution.patch)
# 比较 $tmp 与 solution/reference（应无差异）
```

## 4. 里程碑 / 试做 / 反作弊 / 打包自检

```powershell
python -X utf8 milestones\run_all.py        # MILESTONES 5/5 OK
python -X utf8 tools\run_trial.py           # trial/trial.json、trial/TRIAL.md、logs/trial.log
python -X utf8 tools\run_anti_cheat.py      # ANTI_CHEAT 16/16 OK -> audit/anti_cheat_checks.json
python -X utf8 tools\check_package.py       # 写 package-report.json
# 将上面 stdout 原样写入 logs\check_package.log 后：
python -X utf8 tools\make_manifest.py       # 生成 MANIFEST.sha256
python -X utf8 tools\check_package.py --no-write   # 必须 4/4 parts present + manifest: ok（exit 0）
```

## 5. 常见问题

- **种子时间**：全量 COPY 约 9 s（本机 SSD）；测试只需小规模时可 `scripts/seed.py --scale small`（2,000/3,000/…），但 verifier 固定全量（golden 摘要基于全量）。
- **端口/并发**：verifier 用随机空闲端口启动 runserver，互不冲突；但每个 verifier 持有独立数据库且在重任务时应串行（造题机用目录锁 `build\pg.lock` 串行重任务）。
- **时区**：`seed.py` 会话固定 UTC，Django `TIME_ZONE="UTC"`；`created_at` 等列为 `timestamptz`，审计哈希按 UTC 格式化（`%Y-%m-%dT%H:%M:%S.%f`）。
- **会话被中断**：所有重任务可单独重跑（report/日志是幂等覆盖）；`verifier/.work/` 与 `tools/` 的临时目录可删。
