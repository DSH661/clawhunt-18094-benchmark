# 第三方组件（THIRD-PARTY）

本仓库 **不随包分发任何第三方源代码、二进制、字体、图片或数据**；以下仅列出运行/判分环境依赖（由 `requirements.txt` 或系统提供）：

| 组件 | 版本 | 许可 | 用途 | 是否随包分发 |
|---|---|---|---|---|
| Django | 5.2.20 | BSD-3-Clause | Web 框架（settings / ORM / migrations / management commands / test runner / runserver） | 否（pip 安装） |
| psycopg | 3.3.11 | LGPL-3.0（仅作为未修改的库链接使用） | PostgreSQL 驱动（应用 `scripts/seed.py` 与判分器 `verifier/`） | 否（pip 安装） |
| PostgreSQL | 16.10 | PostgreSQL License | 数据库（原生实例，需由环境提供，未随包分发） | 否 |
| Python | 3.12 | PSF License | 运行时 | 否 |

- 未使用 DRF、Celery、Redis、Docker 镜像、前端框架或任何素材库。
- `environment/Dockerfile`、`task/initial/Dockerfile`、`task/initial/docker-compose.yml`、`task/initial/Makefile`、`solution/solve.sh`、`tests/test.sh` 仅作 Harbor/参考交付物，造题机无 Docker/make/bash 运行器，未在造题机执行（`solve.sh`/`test.sh` 已做 `bash -n` 语法检查）。
- 所有素材（数据、SQL、脚本、文档、测试）均由本任务原创生成，无第三方版权内容。
