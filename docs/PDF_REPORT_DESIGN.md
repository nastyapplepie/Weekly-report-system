# FutureComm.AI PDF 周报模块技术设计

源码基线为 `2c84ba5`。第一阶段按已确认的业务口径实现。浏览器验收发现原生阅读器空白，预览改用站内 PDF.js 阅读页。

## 1. 现状与复用点

| 现有机制 | 源码行为 | PDF 模块用法 |
| --- | --- | --- |
| 用户与角色 | `User.account` 用于登录，学生身份包含硕士、博士和不分硕博的学生。`access.is_super()` 将有效的 `is_staff` 账号视为最高权限。组长来自当前生效且未归档小组的组长记录。停用账号由 `ActiveMembershipMiddleware` 登出。 | 上传者取登录会话。教师可以自愿提交，也可以担任组长。最高权限账号负责管理。沿用现有停用规则。见 [用户模型](../reports/models.py#L25)、[权限](../reports/access.py#L44)、[中间件](../reports/middleware.py)。 |
| 周次与截止 | `domain.period_dates()` 按 `Asia/Shanghai` 计算周六至周五，周五 18:00 截止。`services.period_for()` 取得或创建当前 `Period`，`first_deadline()` 处理开户时间恰好达到截止线的情况。 | 共用 `Period` 及其持久化的 `deadline`。当前周由已有服务创建，历史周选择读取已有 `Period`。见 [周次函数](../reports/domain.py#L56)、[资格函数](../reports/services.py#L21)。 |
| 提交与统计 | 结构化周报使用 `Report`、`Draft` 和 `Submission`。管理页按 `Obligation`、按周分组及免交规则统计。`rows()` 会补应交记录，还会读取结构化周报和草稿。 | PDF 建独立主表和版本表。读取共用的应交名册和免交资料，按 PDF 版本计算统计。新增 PDF 查询服务，沿用既有资格和权限函数。见 [结构化周报模型](../reports/models.py#L97)、[统计行](../reports/services.py#L145)。 |
| 分组范围 | `scopes_for()` 和 `resolve_scope()` 解析全部、未分组、单组和组长所带小组并集。`can_view()` 允许本人或有管理权限者查看。组长权限取当前负责的组，查询成员归属取目标报告周。 | 所有列表、详情、版本和文件请求共用相同的服务端范围规则。成员历周记录逐周鉴权。见 [范围规则](../reports/access.py#L85)、[对象级权限](../reports/access.py#L126)。 |
| 导航与页面 | `base.html` 有组长的“我的 / 小组管理”两组导航，`context.py` 提供 `is_super`、`is_leader`、`can_manage` 等标记。`portal.html` 已有周次、范围选择及统计表。 | 复用侧栏角色条件、表单和表格样式。新增独立页面和菜单，沿用登录、消息、CSRF 及基础布局。见 [主布局](../templates/base.html)、[管理页面](../templates/portal.html)、[上下文](../reports/context.py)。 |
| 文件及任务 | 现有合订输出位于 `/app/private/exports`。`download()` 先查导出任务权限，再通过 `FileResponse` 返回文件。Worker 使用 PostgreSQL advisory lock 保持单实例，启动时恢复中断的导出任务。 | 共用 `private_data` 挂载、私有响应模式和 worker 进程。ZIP 使用独立任务和自己的下载权限。见 [导出视图](../reports/views.py#L770)、[Worker](../reports/management/commands/worker.py)、[Compose](../compose.yaml)。 |

PDF 第一阶段提供直接正式提交及历次版本，范围包括上传、阅览、统计及 ZIP 下载。结构化周报、批示、退回、催交、任务、原导出及网盘汇总均沿用原有入口和数据。[交接文档](../Weekly-report-system-handover.md)

## 2. 业务口径

### 2.1 提交与历史周

- 启用功能后，个人入口默认打开当前周，展示本周日期、截止时间、状态、最新版本及提交时间。历史下拉列出当前及已存在的历史周期，并标明可补交情况。个人历史可随时查看自己已提交的周和全部版本，历史查看与当前上传资格分别判断。
- 有效的非最高权限账号复用 `services.can_write(user, period)` 的身份、开户、首个应交截止点及停用周判断。将来周期拒绝上传，历史周无需经过退回即可首次补交或重新提交。在 PDF 模块里，**同周任何时间都可追加新版本**，包括已截止且已提交的周。历史 `Period` 的范围以数据库已有记录为准。
- 上传校验完成后，由服务器在提交事务中记录受理时间。`submitted_at >= Period.deadline` 为逾期，恰好周五 18:00 也算逾期。历史周的新提交通常同时满足补交及逾期条件。个人和管理页面均展示北京时间，管理默认取最高版本号的有效版本。
- 首次提交时间决定整周是按时已交还是逾期已交。按时交过后再修改，整周仍为按时已交，新版本单独标记为逾期更新。教师若该周无历史应交记录，标记“自愿提交”，可显示实际时间及“截止后上传”事实，提交率不受影响。
- 每个版本保存原始 PDF 字节；正常再次选择并提交相同文件也可以形成新版本。同一次表单请求的重复发送通过请求令牌去重。第一阶段有效版本指通过校验且完成入库的正式版本，历史版本可查；文件丢失属于运维故障，查询仍显示版本记录并提示文件不可用。

### 2.2 名册、免交与统计

建议沿用现有 `Obligation` 和 `GroupExemption` 作为两类周报共用的应交政策，PDF 的已交判定只读取自身版本。PDF 查询先取该周已存在的 `Obligation`，保留过去学生转为教师前已留下的应交记录。对未生成记录、目前满足 `eligible(user, period)` 的成员，在查询结果中计算应交资格，PDF 页面不调用会写入结构化应交记录的 `ensure_obligations()` 或 `rows()`。历史资格精度取决于已有 `Obligation` 及当前系统保留的身份变更记录，历史周页面会按 PDF 实际记录展示，既有结构化提交或网盘文件不会自动计为已交。

以报告周的 `GroupMembership` 与已验证的 `Scope` 裁剪成员。最高权限的全体页面包括该周已存在且未到停用周的成员，以及该周保留有应交或 PDF 提交记录的历史成员。组长和指定小组的页面还需有目标周的组内归属。教师自愿及开户尚未应交的成员可显示为非应交，最高权限管理账号通常排除；若账号历史上以成员身份提交过，按现有历史记录和权限展示。离组或停用后，历史数据按对应报告周和当前访问者权限读取。同一个人属于多组时在同一范围只计一次。

| 指标或筛选 | 计算规则 |
| --- | --- |
| 应交人数 | 所选周、范围内属于应交名册且未免交的人数。全局免交对所有范围生效。按组免交仅在所涉及范围内生效；成员在该范围内相关的所有组都免交才从分母移除。未分组只适用全局免交。 |
| 已交人数 | 应交成员中拥有至少一个 PDF 正式版本的人数，迟交及补交计入。教师自愿和免交成员即使上传，也仅在列表显示。 |
| 未交人数、提交率 | 未交 = 应交 − 已交。提交率 = 已交 ÷ 应交，沿用现有看板的整数百分比显示；应交为零显示 `—`。 |
| 列表状态 | 按时已交、逾期已交、待提交、逾期未交。免交、自愿和本周不应交作为资格标记。未交筛选选中待提交及逾期未交的应交成员，已交筛选显示所有拥有 PDF 的可见成员。 |
| 筛选范围 | 周次和小组影响统计卡片及名单。姓名及状态只筛列表，卡片旁注明统计口径。姓名在有权限的名单内做大小写不敏感的包含匹配，沿用成员排序和主键顺序。ZIP 使用所选周与小组，按钮旁注明打包该范围全部已交成员的最新版本。 |

## 3. 数据模型与提交事务

模型放在现有 `reports` 应用，通过新增 Django migration 创建表。`User`、`Period` 和父记录外键使用 `PROTECT`，沿用历史留存策略。

| 模型 | 字段与约束 |
| --- | --- |
| `PdfReport` | `id`、`user`、`period`。唯一约束 `(user, period)`，列表查询按 `period` 走索引。主记录和第一个版本在同一事务创建，避免空主记录进入统计。 |
| `PdfSubmission` | `id`、`report`、`version`、`submitted_at`、`upload_token`、`storage_key`、`original_name`、`size_bytes`、`sha256`。`(report, version)`、`(report, upload_token)` 和 `storage_key` 唯一，版本号和大小必须大于零。历史版本通过服务层追加，新增 PostgreSQL 触发器可复用现有 `weekly_immutable()` 防止直接更新或删除版本行。 |
| `PdfZipJob` | `id`、`period`、`creator`、`scope_key`、`manifest`、`state`、`error_code`、`created_at`、`updated_at`、`expires_at`。清单冻结归档的版本 ID 和归档名，状态为 `queued`、`running`、`done`、`failed`、`expired`。按状态、创建时间领取。同一用户只有一个排队或运行任务，使用条件唯一约束。归档文件键由任务 ID 生成。 |

`PdfReport` 的首版和最新版分别来自该报告最小和最大版本号。管理列表使用有索引的子查询或同等批量查询一次取得所需版本和时间，避免逐人查询或批量读取历史文件。版本记录保存文件元数据及相对路径，数据库无 PDF 内容。迁移依赖当前的 `0010_user_topic`，实施时以实际最新迁移为准。迁移只建新表、约束、索引和 PDF 专用触发器，旧数据无需回填。

提交顺序如下。

1. 从会话和 URL 确定成员与 `Period`，验证账号及周次资格，从 HTML 表单取得单个文件和 UUID 令牌。对文件分块写私有暂存文件，同时计算实际字节数和 SHA-256，再做内容校验。这一步在数据库行锁之外执行。
2. 在 `transaction.atomic()` 中锁定登录成员行并复核资格，再取得主记录。所有同一成员的 PDF 写入使用同样的锁顺序，覆盖首次建记录、重传与账号停用的并发。以数据库唯一约束作为最后一道保护。找到同一令牌且文件摘要一致时返回原版本，令牌相同但内容不同返回 `409`。
3. 生成独立随机文件键并在同一卷内原子移动暂存文件，在提交数据库前将文件及最终目录同步到磁盘。保存下一版本及受理时间，用 `services.audit()` 记录 `pdf_submit`。文件落盘失败时回滚且保留上一版本。能确认数据库未提交的普通失败清理本次文件；提交结果不确定时保留文件，待按版本记录核对。定期用只读盘点找出无引用的旧文件和缺失文件，确认无在途上传后再处理。
4. 成功后重定向到该周页面，刷新页面不会重传。校验失败重显表单并提示重新选择文件。文件丢失、磁盘写满或数据库失败要给出可理解的错误信息，内部路径仅见于受限日志。

## 4. 路由、视图、表单和模板

建议在 `config/urls.py` 接入命名空间 `pdf_reports`，实现放在 `reports/pdf_urls.py` 及 `reports/pdf_views.py`。所有入口检查功能是否启用，业务入口通过 `login_required`、现有会话中间件及对象权限校验。

| 方法和路由 | URL 名及视图 | 模板或响应 |
| --- | --- | --- |
| `GET /my/pdf-reports/` | `my_home` → `my_pdf_home`。打开当前周。 | 重定向到本人的当前周页面。 |
| `GET /my/pdf-reports/weeks/<period_id>/` | `my_week` → `my_pdf_week`。显示上传资格、最新版本、状态及该周版本列表。 | `pdf_reports/my_week.html` |
| `POST /my/pdf-reports/weeks/<period_id>/submit/` | `submit` → `submit_pdf`。解析 multipart 表单，调用提交服务。 | 表单有误时重显个人页，成功后重定向到 `my_week`。 |
| `GET /my/pdf-reports/history/` | `my_history` → `my_pdf_history`。按周倒序列出本人已提交的记录。 | `pdf_reports/history.html`，可以打开某周的全部版本。 |
| `GET /manage/pdf-reports/` | `manage_home` → `manage_pdf_home`。校验管理权限后打开当前周。 | 重定向到 `manage_week`。 |
| `GET /manage/pdf-reports/weeks/<period_id>/` | `manage_week` → `manage_pdf_week`。处理 `scope`、`q`、`state`，查询统计及成员列表。 | `pdf_reports/manage_week.html` |
| `GET /manage/pdf-reports/members/<user_id>/` | `member_history` → `member_pdf_history`。管理员查该成员历周，组长只查有权查看的报告周。 | 复用 `pdf_reports/history.html`。支持展开可见周的版本清单。 |
| `GET /pdf-reports/versions/<version_id>/reader/` | `reader` → `read_pdf`。验证版本权限，提供站内分页预览及下载。 | `pdf_reports/reader.html`，在新标签页打开。 |
| `GET /pdf-reports/versions/<version_id>/preview/` | `preview` → `preview_pdf`。对该版本所属成员及报告周再次鉴权。 | `application/pdf`、`Content-Disposition: inline`，供站内阅读页读取。 |
| `GET /pdf-reports/versions/<version_id>/download/` | `download` → `download_pdf`。与预览使用同一个鉴权及文件定位流程。 | `application/pdf`、`Content-Disposition: attachment`，返回原始字节。 |
| `POST /manage/pdf-reports/weeks/<period_id>/zip/` | `zip_create` → `create_pdf_zip`。验证周次和小组范围并冻结最新版清单。 | 重定向到 ZIP 任务页。 |
| `GET /manage/pdf-reports/zip/<job_id>/` | `zip_job` → `pdf_zip_job`。显示任务状态，支持手动刷新。 | `pdf_reports/zip_job.html` |
| `GET /manage/pdf-reports/zip/<job_id>/download/` | `zip_download` → `download_pdf_zip`。在文件打开前重新鉴权和检查有效期。 | `application/zip` 附件。 |

`PdfUploadForm` 定义 `FileField` 和隐藏的 UUID 字段。文件控件提示 PDF 和当前大小上限，所有约束均由服务端执行。`PdfManageFilterForm` 校验姓名长度、状态及范围键，范围以 `resolve_scope()` 验证的结果为准。`PdfZipForm` 只接收受验证的 `scope`，成员与版本由服务端生成。上传表单以 `multipart/form-data` 提交，两个 POST 入口均使用 CSRF token。

`templates/base.html` 在组长“我的”及学生、教师主导航显示“PDF 周报”，在最高权限或组长的管理区域显示“PDF 周报管理”。PDF 页面继承现有基础布局，周次选择、表格和按钮使用 `site.css` 的现有类。可复用 `pdf_reports/_version_list.html` 显示版本号、实际时间、逾期标记和文件操作。上传是成员自己的提交动作，查看、下载和生成 ZIP 沿用现有管理页无需进入编辑模式的交互。

## 5. 权限与文件处理

| 操作 | 成员及教师 | 组长 | 最高权限 |
| --- | --- | --- | --- |
| 上传与重传 | 仅本人且当周有资格 | 自己有资格时同成员 | 不代交 |
| 个人历史、预览与原件 | 仅本人 | 本人及 `can_view` 允许的报告周 | 全部成员 |
| 管理列表与成员历周 | 无 | 可管理范围，逐周验证小组归属 | 任意合法范围 |
| ZIP 创建、任务和下载 | 无 | 无 | 仅当前有效的最高权限发起者可取自己的任务文件 |

管理列表的 `scope` 验证失败按现有约定返回 `403`。个人管理入口或 ZIP 角色不符同样为 `403`。版本或成员历史直接链接采用 `404` 隐去无权限对象的存在，管理成员历史页应先裁剪可见周次再生成页面。所有文件请求重新检查会话与目标周权限；链接不携带授权令牌。页面过滤器只控制展示范围，服务端权限决定能否读取对象。

### 5.1 上传内容与资源边界

- `PDF_REPORT_MAX_BYTES` 正整数，默认 `10485760` 字节（10 MiB，界面显示 10 MB 或精确标注 10 MiB）。只接受一个非空 `.pdf` 文件，大小写不敏感。用文件实际字节数约束上限，浏览器提供的 MIME 仅用作辅助提示。校验 PDF 文件头和末尾结构后，仍需结构化解析并检查文档至少有一页。
- 使用一个锁定版本的 PDF 解析依赖，候选为 `pypdf`。对暂存文件使用严格解析，限制解析时间、内存、交叉引用数量、对象遍历深度及总量。从文件目录和可达对象检查动作、表单、嵌入内容等策略项，保留普通静态文字、图片、字体及普通阅读链接。拒绝损坏、无法完整校验、加密、含脚本或启动动作、嵌入文件、多媒体、XFA、外部文件引用及外部表单提交的文件。验证过程使用同容器内的非特权受限子进程，给出超时和 Linux CPU、地址空间上限，限制日志输出，运行中只读暂存文件，不调用渲染器也不读取外部 URL。实施时用常用工具生成的样本验证这一策略，明确用户提示。内容检查与浏览器阅读器共同构成防线，解析通过仍不能证明任意文档无害。[pypdf 资源限制](https://pypdf.readthedocs.io/en/stable/user/security.html) · [OWASP 文件上传](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html)
- PDF 上传路由应在 CSRF 中间件触发 multipart 解析前安装专用 Django upload handler，以计数和拒绝超限文件。解析过程中检查字段名和文件数量，表单及落盘时继续检查实际大小。大文件用 Django 的磁盘暂存机制，尽早中断超限请求并确认暂存文件清理。现有 `DATA_UPLOAD_MAX_MEMORY_SIZE` 对 multipart 表单的非文件字段生效，`FILE_UPLOAD_MAX_MEMORY_SIZE` 决定在内存或磁盘暂存。文件上限由 PDF 路由独立控制，已有 XLSX 导入和其他上传保持原行为。若生产入口另有请求体限制，应核对其阈值能容纳文件上限和 multipart 开销。[Django 上传机制](https://docs.djangoproject.com/en/5.2/topics/http/file-uploads/) · [Django 上传配置](https://docs.djangoproject.com/en/5.2/ref/settings/#data-upload-max-memory-size)

### 5.2 私有存储与预览

沿用 `/app/private`，新建顶层 `pdf-reports` 子目录。文件、临时目录和 ZIP 均由应用容器的 `weekly` 用户访问。目录和文件在 Linux 上分别使用最小可用权限，建议 `0700` 和 `0600`。记录的文件键限定在预期子目录，打开前拒绝越出根目录和符号链接。文件名携带原名的安全展示版本，清除目录分隔符、控制字符和危险保留名，限制长度并统一 `.pdf` 后缀。真实路径只含服务器生成的标识。

```text
/app/private/pdf-reports/
  uploads/<period-id>/<user-id>/<uuid>.pdf
  staging/
  zip/<job-id>/reports.zip
```

Caddy 只挂载并直出 `/static/*`，所以 PDF 只通过 Django 打开。预览数据和下载均复用 `FileResponse` 及私有缓存中间件。显式设置 `application/pdf` 与 `X-Content-Type-Options: nosniff`，保留 `Cache-Control: no-store, private` 并拦截外部嵌入。预览链接在新标签页打开站内 PDF.js 阅读页，按页渲染。PDF.js 资源在构建时从固定版本包安装并核对摘要，运行中同源加载。PDF 始终走需登录鉴权的端点。[Django FileResponse](https://docs.djangoproject.com/en/5.2/ref/request-response/#fileresponse-objects) · [PDF.js](https://mozilla.github.io/pdf.js/examples/)

### 5.3 批量 ZIP

提交任务时冻结每位已交成员的最新版本，包含有权限的教师自愿和免交已交版本。文件用 `<成员ID>_<安全姓名>_v<版本号>.pdf` 命名。在同周同范围内按成员去重，同名成员各自保留文件。ZIP entry 必须是平面文件名且按字节数截断，长度限制不能截掉成员 ID、版本号或后缀。空范围显示“本范围暂无可下载的 PDF”，不创建任务。

复用现有 worker 进程及单实例锁。ZIP 有独立的任务领取、恢复及清理，数据库事务只负责领任务和变更状态。用标准库 `zipfile` 将原件逐个分块写入临时归档，建议 `ZIP_STORED` 以控制 CPU，完整写完后原子改名、再标记完成。缺件、越权或读写失败时整份任务失败并清理半成品，用户可以按最新范围重新创建。中断的 `running` 任务在 worker 重启时恢复，且用同一冻结清单重建；单个任务按大小和时间预算执行，避免长时间占用同一 worker。现有合订任务每轮仍能获得执行机会。

建议归档默认有效期 24 小时，从成功生成起算。限制每个范围的归档总字节数，建议默认 256 MiB，超出时提示按更小的小组范围打包，实施时增加可配置值并验证生产容量。队列及归档状态需要 worker 日志可观测，过期清理限于生成的 ZIP。创建、执行、状态和下载各阶段复核操作者及 `scope`，执行与下载前对冻结清单使用批量查询校验版本均属于目标周、当前仍在允许范围内。若数据回溯调整造成其中一个文件出范围，整个归档拒绝下载并需重新生成。源 PDF 文件和版本永久保留至另行制定留存策略。

## 6. 验收计划

后续实现后使用非生产 PostgreSQL、虚构账号和合成 PDF 测试。测试文件使用独立临时目录，迁移及重建测试使用隔离的 Compose 项目名和独立命名卷。Linux 资源边界在与生产一致的容器内验证。

| 验收项 | 场景与通过条件 |
| --- | --- |
| 1. 正常上传 | 登录学生提交真实结构的合成 PDF，记录关联到会话本人和 URL 对应周。验证实际字节、摘要、版本、显示时间、预览及下载一致。教师自愿、最高权限不代交、停用和未来周也覆盖。 |
| 2. 类型及内容 | 拒绝非 PDF 改后缀、伪 MIME、截断、零页、加密、脚本或嵌入内容，以及超出解析资源限制的样本。Word、LaTeX 等常见静态 PDF 示例可正常提交。 |
| 3. 大小限制 | 验证默认 10 MiB 边界、配置覆盖、多文件、multipart 上传临时文件清理。确认原 XLSX 导入行为仍有效。 |
| 4. 多版本与一致性 | 相同 token 重发只产生一版；同 token 换文件冲突；新 token 创建新版本；并发首次上传只有一个主记录。模拟磁盘失败及数据库回滚，旧文件和最新版均可用。 |
| 5. 补交与迟交 | 周五截止前、恰好 18:00、截止后及周六切换；历史第一次补交、截止后再次提交、跨年、开户恰好截止、教师自愿。核对整周状态与版本状态各自正确。 |
| 6. 最高权限文件访问 | 在全部、指定组及未分组查看成员，包括历史版本。核对预览和下载的类型、处置头、缓存头、原始字节及浏览器展示。 |
| 7. 学生越权 | 匿名、停用及修改 URL 指向他人的版本或历史页；篡改上传字段不能替其他用户提交。确认没有对应公开静态路径。 |
| 8. 组长边界 | 自己组、本周期移组、历史周期移组、卸任、未分组、多个组和跨组版本 ID。成员历史页只列有权查看的周。验证组长对 ZIP 入口和任务链接无权限。 |
| 9. 提交率 | 构造应交、免交、教师自愿、迟交、空分母、跨组成员和结构化周报已交但 PDF 未交的数据。核对统计卡片、姓名/状态筛选及历史教师应交记录。 |
| 10. ZIP | 同名同周、首次任务无文件、按组及全体、跨组去重、排队后重传、途中缺件、过期、越权及任务重启。检查成员名单、文件名唯一、ZIP CRC 及每个条目原始摘要，记录大范围内存、磁盘和耗时。 |
| 11. 容器重建 | 在隔离项目提交文件，保留命名卷重建 Web 和 worker 容器。核对数据库记录、预览、下载及文件摘要。另从配对备份在全新隔离项目恢复并复核。 |
| 12. 迁移兼容 | 从 `0010` 携带合成的用户、分组、结构化草稿、提交、批示和导出状态迁移到最新版。验证旧业务记录、触发器、应用数据库角色权限及 migration plan，再验证空库直接安装。 |
| 13. 原系统回归 | 运行全量 Django 测试及前端字数测试。手工覆盖登录、结构化填报和退回、统计、任务、成员导入、批示反馈及合订导出。验证关闭 PDF 功能时原入口正常。 |

实现包含 PDF 上传、ZIP 和迁移兼容测试。测试在 PostgreSQL 上执行，文件响应对比完整摘要，容器持久化与恢复通过隔离 Compose 项目验收。实际命令与结果见 [验收报告](PDF_REPORT_TEST_REPORT.md)。

## 7. 发布、备份和恢复

建议以 `PDF_REPORTS_ENABLED` 控制导航和路由，默认关闭，验证迁移和卷之后启用。功能关闭时 worker 暂停领取 PDF ZIP，原有 Worker 任务照常运行。采用现有 `private_data` 卷，不增加公开媒体服务。核对服务器实际 Compose 项目名、卷挂载、非特权应用账号权限、磁盘和入口请求限制。功能上线不需要例行修改 Caddy，生产实际 Caddy 和 `.env` 由维护方按现场配置保管。[部署教程](deployment.md) · [交接文档](../Weekly-report-system-handover.md#9-生产更新备份与回滚)

1. 在获授权后，记录生产当前提交、运行镜像、迁移状态及卷信息，并核对修改和再分发授权。先在隔离环境用合成数据演练升级与恢复。保留应用镜像、Compose 配置和旧版启动方法，配置备份只在受控环境保存。
2. 迁移前安排停写窗口。在同一窗口停 Web 和 worker，保持 PostgreSQL 可备份；使用维护角色 `pg_dump -Fc` 导出数据库，并做 `pg_restore -l` 校验。在持久卷仍使用原名称的情况下，用受控的只读辅助挂载归档 `private_data`，保存权限、文件摘要和对应提交号。备份至少覆盖 PDF 原件及数据库；已有合订文件属于同一私有卷，也随卷归档。临时 ZIP 可重建，若恢复方案排除 ZIP，则恢复后将相应记录置为可重建或过期，避免显示不可下载的成功任务。
3. 应用版本更新后构建 web、worker 镜像，先用计划检查待执行迁移。使用一次 `docker compose run --rm --no-deps web python manage.py migrate --noinput` 执行，启动 Web 时已有脚本会再做无待办检查，worker 在迁移完成后启动。启动后核对日志、挂载和旧功能，通过受控测试账号确认 PDF 上传、读回与重建后持久化，再启用入口。若测试需要短时启用，按维护窗口控制可访问范围。
4. 应用回滚优先关闭 PDF 入口并停发 ZIP，使用先前镜像恢复服务。新增表及私有文件随卷保留，既有功能不依赖新增表。若需要恢复数据库或卷，先隔离演练，将同一备份批次的数据库和私有卷恢复到独立环境，校验角色、权限、记录和摘要后再切换。上线后发生的新写入需明确处理，按备份时间恢复会丢失此后的写入。回退迁移可能删除 PDF 表，只能在有一致性备份并确认影响后执行。

## 8. 预计修改文件与实施顺序

| 阶段 | 预计文件 | 交付内容 |
| --- | --- | --- |
| 1. 记录、上传与个人页面 | `reports/models.py`、`reports/migrations/0011_*.py`、`reports/pdf_services.py`、`reports/pdf_storage.py`、`reports/pdf_validation.py`、`reports/pdf_forms.py`、`reports/pdf_views.py`、`reports/pdf_urls.py`、`config/urls.py`、`config/settings.py`、`reports/middleware.py`、`reports/context.py`、`templates/base.html`、`templates/pdf_reports/`、`requirements.lock`、`THIRD_PARTY_NOTICES.md` | 增量迁移、独立业务服务、资源受限校验、个人入口、历史和私有文件。若 ZIP 表随第二批开发可独立迁移。依赖及第三方声明仅在实际引入解析库时更新。 |
| 2. 统计与 ZIP | 上述 PDF 文件、`reports/pdf_zip.py`、`reports/management/commands/worker.py`、`templates/pdf_reports/manage_week.html`、`templates/pdf_reports/zip_job.html` | 周次和小组统计、管理筛选、成员历周、冻结清单、异步打包和过期清理。 |
| 3. 验收及交付 | `tests/test_pdf_reports.py`、`tests/test_pdf_zip.py`、`tests/test_pdf_migrations.py`、`.env.example`、`.env.production.example`、`docs/deployment.md`、PDF 模块测试报告 | 合成数据回归、容器重建和恢复验收、配置项、生产升级与回滚说明。界面优先复用现有 `site.css`，按需补充局部样式。 |

## 9. 实施口径

1. PDF 统计共用现有全局、按组免交记录，并允许该周可填报成员补交任一已存在的历史周。历史周应交人数按现有名册与资格计算，即使该周发生在 PDF 模块上线之前。
2. 截止后可以重复提交；整周按首次提交判定是否迟交，新版本显示自己的受理时间和逾期标记。
3. 小组长可查看和下载权限内的单个 PDF，第一阶段 ZIP 仅开放给最高权限。ZIP 默认保留 24 小时、每份默认上限 256 MiB。
4. 教师可以自愿上传，在线 PDF 预览在新标签页打开。内容策略拒绝加密、脚本、嵌入文件等无法作为普通静态周报处理的 PDF。
