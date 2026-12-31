# FutureComm.AI 课题组周报管理系统

**南京邮电大学 FocusLab 实验室制作**

成员可以在线填写周报摘要，也可以上传自定义格式的 PDF。管理员和组长在「周报管理」中按周查看两类提交，在同一行打开摘要或完整 PDF，并跟进成员任务和批示反馈。

> **这不是开源软件。** 源代码可查看，可按 [LICENSE](LICENSE)（PolyForm Strict 1.0.0）用于非商业目的；**不得修改、不得再分发**，商业使用需取得著作权人书面授权。中文说明见 [NOTICE.md](NOTICE.md)。

## 每周怎么交

系统按北京时间划分周次，周一开始，周日 18:00 截止，次周一切换到新一周。摘要和 PDF 分别记录提交时间、状态和提交率。

| 提交方式 | 操作 | 重新提交 |
|---|---|---|
| 周报摘要 | 在「填写本周周报」中填写科研进展和项目推进。两部分各含本周工作、下周计划。要点必填，详细阐述可留空，两栏均无字数限制。没有内容可勾选暂无。 | 自动暂存草稿，点击提交后生成正式版本。截止后已交的学生周报需由管理人员退回才能修改。 |
| PDF 周报 | 启用后，从「PDF 周报」或「pdf附件上传」进入，选择所属周，再上传 PDF。可补交、在线预览和下载原件。 | 同一成员同一周只保留最新文件。首次提交时间用于判断迟交。替换文件后，含旧文件的 ZIP 需重新生成。 |

## 身份和权限

学生和老师是成员身份。小组长和 Leader 是管理角色，管理员在「成员管理」或「分组管理」中进入编辑模式后设置。

| 身份或角色 | 可用功能 |
|---|---|
| 学生 | 提交周报，查看个人历史，管理任务，反馈批示 |
| 老师 | 首页集中显示任务和批示，隐藏个人周报、PDF 上传和历史周报入口。老师周报选填，不计入应交人数 |
| 小组长 | 查看所带小组的周报和提交率，退回摘要，设置组内免交，分派任务，维护课题，导出本组材料 |
| Leader | 对所有在用小组拥有组长权限，新建小组自动纳入管理范围。学生或老师身份仍决定个人周报要求 |
| 最高权限 | 管理全部成员、小组和系统设置，查看未分组成员，写批示，查看反馈，按周或小组打包下载 PDF |

- **成员管理**支持单个新建、批量导入、设置 Leader、重置密码、停用和删除。删除后登录立即失效，原登录名和邮箱可复用，历史周报保留。
- **分组管理**支持一个成员加入多个小组。选择组员或组长并保存即可生效，也可直接移出小组。
- **周报管理**可从首页「周报汇总查看」进入。按周次、小组、姓名及两类提交状态筛选，在成员状态栏点击「周报摘要」或「完整pdf查看」。还可导出摘要合订 Word、PDF 和统计 Excel。
- **任务管理**通过甘特图展示个人任务、小组任务、进度和里程碑。

## 快速试用

安装 Git 和 [Docker](https://docs.docker.com/get-docker/)（含 Docker Compose），在新目录中执行以下命令。

```sh
git clone https://github.com/nastyapplepie/Weekly-report-system.git
cd Weekly-report-system
cp .env.example .env
```

在本地 `.env` 中为 `DB_PASSWORD` 和 `DB_ADMIN_PASSWORD` 设置两个不同的密码。试用 PDF 功能时，将 `PDF_REPORTS_ENABLED` 改为 `true`。开发模式会挂载源码目录，以下命令将 PDF.js 资源安装到该目录。

```sh
docker compose -f compose.yaml -f compose.dev.yaml build web worker
docker compose -f compose.yaml -f compose.dev.yaml run --rm --no-deps web python scripts/install_pdfjs.py
docker compose -f compose.yaml -f compose.dev.yaml up -d db web
docker compose -f compose.yaml -f compose.dev.yaml exec web python manage.py migrate
docker compose -f compose.yaml -f compose.dev.yaml up -d worker
docker compose -f compose.yaml -f compose.dev.yaml exec web python manage.py init_admin --account admin --name 管理员
```

按提示设置密码后，打开 <http://localhost:8000> 登录。这种方式只用于本机试用；正式上线请看部署教程。

## PDF 配置与备份

| 环境变量 | 默认值 | 用途 |
|---|---|---|
| `PDF_REPORTS_ENABLED` | `false` | 启用个人上传、管理页 PDF 功能和后台打包 |
| `PDF_REPORT_MAX_BYTES` | `10485760` | 单份 PDF 上限 10 MiB |
| `PDF_ZIP_MAX_BYTES` | `268435456` | 每次打包的源文件总量上限 256 MiB |
| `PDF_ZIP_TTL_HOURS` | `24` | ZIP 下载有效期，单位为小时 |

PDF 原件保存在 Web 和 worker 共享的 `private_data` 卷中，预览和下载均经过后端权限检查。升级前请同时备份 PostgreSQL 和 `/app/private`，恢复时使用同一批次的备份。详见 [PDF 周报升级与恢复](docs/PDF_REPORT_DEPLOYMENT.md)。

## 文档

| 文档 | 适合谁 | 内容 |
|---|---|---|
| [部署教程](docs/deployment.md) | 负责搭建系统的人 | 本机试用、云服务器上线、接入已有 Nginx、备份、恢复、升级、排错 |
| [使用入门](docs/user-guide/README.md) | 所有人 | 从建账号到第一份周报的完整流程 |
| [最高权限手册](docs/user-guide/admin.md) | 管理员 | 账号、分组、周报管理、批示、导出 |
| [小组长手册](docs/user-guide/leader.md) | 组长 | 查看组员、派任务、设课题、退回 |
| [组员手册](docs/user-guide/member.md) | 组员和老师 | 写周报、反馈批示、管理任务 |

系统登录后左下角的“使用说明”也有这三份手册，并可下载 Word 版。

## 技术栈

Python 3.12 · Django 5.2 · PostgreSQL 17 · Gunicorn · Caddy（可选）· PDF.js（在线预览）· LibreOffice（生成合订 PDF）· Docker Compose。第三方组件及其许可证见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 许可与版权

Copyright (c) 2026 Kilimetarlop。

本软件按 [PolyForm Strict License 1.0.0](LICENSE) 提供。需要商业使用、修改或再分发授权，请通过 GitHub 联系著作权人。
