# PDF 周报生产升级与恢复

`reports.0013_merge_december_week` 将 2026 年 12 月 12–18 日的提交归入 12 月 7–13 日。两周均有提交时，保留结构化正式版本及最新 PDF。部署前按下文备份数据库和私有文件卷，再执行迁移。

## 合并管理与仅保留最新 PDF 的升级

- `reports.0012_keep_latest_pdf` 会为每个成员每周保留最高版本号的 PDF 和首次提交时间。旧 PDF 记录将在迁移中删除，旧文件由启用 PDF 功能的 worker 在迁移后清理。已有周次及结构化报告保留原日期与归属。新周次为北京时间周一至周日，周日 18:00 截止。
- 升级前停止 Web 和 worker，再按下文同时备份并校验 `db.dump` 与 `private.tar`。迁移完成后启动新版本 Web，再启动 worker。确认周报管理页面的历史摘要、最新 PDF 与 ZIP 可用。
- 若需恢复本次升级清理的旧版本，使用同一批次的数据库与私有卷备份，并搭配升级前的镜像。逆向迁移无法还原删除的 PDF 数据。

本次新增独立的 PDF 周报、提交版本、ZIP 任务及 `reports.0011_pdf_reports`。代码沿用现有 PostgreSQL 和 `/app/private` 命名卷。历史结构化周报不需要回填。部署以实际生产 Compose 配置为准，所有命令须由获授权的维护者执行。

## 配置

| `.env` 配置 | 默认值 | 作用 |
| --- | --- | --- |
| `PDF_REPORTS_ENABLED` | `false` | `true` 开放入口，并允许 worker 生成 PDF 周报 ZIP。 |
| `PDF_REPORT_MAX_BYTES` | `10485760` | 单个 PDF 上限，单位为字节，默认 10 MiB。 |
| `PDF_ZIP_MAX_BYTES` | `268435456` | 单任务原始文件总大小上限，单位为字节。超限时可按更小的小组生成。 |
| `PDF_ZIP_TTL_HOURS` | `24` | 归档从生成完成起计的有效小时数。 |

PDF 原件保存在 `private_data` 卷的 `pdf-reports/uploads/`，ZIP 放在 `pdf-reports/zip/`。Web 与 worker 使用同一私有卷。若另有反代请求体上限，应验证它可容纳 PDF 上限加上 multipart 表单开销。账号权限复用现有会话与分组，不需要开放额外端口或增加静态文件路径。

构建通过 `scripts/install_pdfjs.py` 从 npm 官方仓库安装固定版本并校验摘要。预览所需的 PDF.js、字体及辅助资源由本系统的 `/static/` 提供。开发 Compose 使用源码挂载，启动前在工作区执行 `python scripts/install_pdfjs.py`，避免挂载覆盖镜像内的静态资源。生产启动脚本会执行 `collectstatic`。

## 升级前与备份

1. 记录已部署提交、Compose 项目名和实际启用的 Compose 文件，核对 Git 工作区和服务器专属配置。查看数据库、Web、worker 状态，检查磁盘可用空间及 `/app/private` 的实际卷。保留旧的 Web 和 worker 镜像 ID，并为旧镜像分别创建备份标签。保留受控的 `.env` 原件和实际 Caddy 配置。
2. 在本地验证升级提交和恢复演练后安排维护窗口。下例从项目目录执行。备份目录应由维护账号独占，包含数据库和整份私有卷，其中可能有成员报告。

```bash
set -eu
umask 077
backup="$HOME/weekly-report-backups/pdf-release-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$backup"
git rev-parse HEAD > "$backup/git-head.txt"
web_container=$(docker compose ps -q web)
worker_container=$(docker compose ps -q worker)
test -n "$web_container" && test -n "$worker_container"
web_image=$(docker inspect --format '{{.Image}}' "$web_container")
worker_image=$(docker inspect --format '{{.Image}}' "$worker_container")
printf '%s\n' "$web_image" "$worker_image" > "$backup/image-ids.txt"
docker image tag "$web_image" "weekly-report-web:pre-pdf-$(basename "$backup")"
docker image tag "$worker_image" "weekly-report-worker:pre-pdf-$(basename "$backup")"
docker compose stop web worker
docker compose exec -T db sh -c \
  'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$backup/db.dump"
docker compose exec -T db pg_restore -l < "$backup/db.dump" > "$backup/db.contents"
docker run --rm --volumes-from "$web_container:ro" --entrypoint tar "$web_image" \
  -C /app/private -cf - . > "$backup/private.tar"
tar -tf "$backup/private.tar" > "$backup/private.contents"
(cd "$backup" && sha256sum db.dump private.tar > SHA256SUMS)
```

记录实际配置及镜像标签，按课题组备份策略保存。归档过大或任一完整性检查失败时暂停迁移，保留原版本并恢复原服务。数据库备份账号应对原有业务表拥有读权限。旧库的生产备份只在授权环境处理。

## 更新、迁移与开放入口

合并后的发布提交应已在 GitHub 确认。按现有运维方式快进更新生产 checkout，若包含服务器本地 Caddy 修改，先处理工作区差异。保持 `.env` 的生产参数并在维护窗口内暂时将 `PDF_REPORTS_ENABLED` 设为 `false`。

```bash
docker compose build web worker
docker compose run --rm --no-deps web python manage.py migrate --plan
docker compose run --rm --no-deps web python manage.py migrate --noinput
docker compose up -d --no-deps web
docker compose logs --tail=80 web
docker compose exec -T web python manage.py migrate --check
docker compose up -d --no-deps worker
docker compose logs --tail=50 worker
```

在 Gunicorn 启动并复核原登录、周报管理及结构化周报后，再将 `PDF_REPORTS_ENABLED=true`。运行 `docker compose up -d --no-deps web worker` 使新配置生效。使用受控测试账号依次验证当前和历史周、预览和下载、管理统计及 ZIP，并检查 Web 与 worker 仍挂载原私有卷。若生产有 HTTPS 域名，使用实际入口确认登录及 multipart 提交，兼顾会话 Cookie 和反代限制。[通用部署教程](deployment.md)

## 应用回滚和数据恢复

- 应用问题优先关闭 PDF 功能并重新加载 Web 与 worker。若仍需旧版本，使用发布前保留的镜像标签，在受控的 Compose override 为 `web`、`worker` 指定旧镜像，使用原生产 Compose 组合并加 `--no-build` 重建。保留数据库和命名卷，新增 PDF 表与文件可以留待修复后重新启用。
- 数据恢复使用同一批次的 `db.dump` 与 `private.tar`。在独立 Compose 项目初始化空库及私有卷，确认 PostgreSQL 角色和表所有权与归档匹配。使用 `pg_restore --exit-on-error` 恢复，启动应用前将 `private.tar` 解包到该项目私有卷，保留目录及文件的 UID/GID 和权限。校验 `SHA256SUMS`、迁移状态，以及样本 PDF 的下载摘要和历史版本后，再决定是否切换目标环境。归档包含 ZIP 时同步恢复 ZIP 状态与对应目录，过期文件由 worker 清理。
- 回退到发布前的数据库备份会丢失备份之后的写入。恢复前记录停写时点并保留当前数据库和卷的副本。避免通过删除卷或逆向迁移处理应用回滚。
