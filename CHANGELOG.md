# 更新日志 · Changelog

本项目的所有重要变更都会记录在此文件中，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [0.1.25] - 2026-12-29

安全边界、扫描 / 播放健壮性与前端轮询一致性版本：聚焦访问令牌与改密 / 重置强绑定、市场下载与投屏发现的受限网络防护、扫描器损坏媒体拒绝与外挂字幕同步批量 SQL 化、跨数据库字段截断、SQLite / PostgreSQL 稳定排序、事件总线同步处理器线程化超时，以及 WebDAV 非根路径、AI 编号 WebVTT 切块、SDK 排除规则 / 下载锁、原生壳超时与 iOS 主线程访问修复；同步修复管理侧轮询互相淘汰、播放器错误未收尾、详情页季加载阻塞整页、语言 / TV 偏好单向锁死、覆盖层 Escape 冲突、轮播可访问性与管理端英文类型标签；保持 `solune_api = 1.0` / SDK `API_VERSION = "1.0"` 兼容性不变。

### 修复与增强

- **认证与安全边界**：访问令牌新增由密码哈希派生的 `pwd` 声明，自助改密或管理员重置密码后旧 Access Token 立即失效（未携带声明的旧令牌仍按原有效期兼容）；插件市场下载拒绝未配置的 loopback / link-local / 未指定 / 组播 / 保留地址并只允许配置的市场源主机，关闭自动重定向并逐跳重新校验受限网络策略；DLNA 投屏发现拒绝指向本机 / 链路本地 / 云元数据地址的 `LOCATION`，设备描述抓取增加 5 秒总截止时间避免慢响应长期占用发现锁。
- **扫描与跨数据库一致性**：新扫描文件在 ffprobe 不可读或图片无法解析时直接记为失败且不入库，避免损坏媒体永久成为空编码条目；外挂字幕同步合并为单次会话 + 每 400 项分批查询并按内存比对增删；`to_sort_title()` 截断到 512 字符，审计日志 `target` 截断到 255 字符 / `action` 64 字符，避免 PostgreSQL 超长写入失败；待确认队列、管理条目、任务与审计日志排序增加 `id` 第二排序键，保证相同时间戳下分页稳定；`run_ffprobe()` 解析阶段同样限制最多 128 条流；片头片尾章节解析拒绝 `NaN` / 无穷大 / 负起始时间。
- **事件总线、助手与一起看**：`EventBus` 的同步处理器改到工作线程执行并纳入单项超时，异常同步回调不再阻塞事件循环；AI 自然语言搜索本地回退仅识别独立年份（保留「2001太空漫游」等片名中的数字，不再过度剥离「的」），并在移除年份短语后清理悬空的「的」；`PartyManager` 增加每用户最多 20 个房间配额，防止单账号创建未连接房间耗尽全局容量。
- **插件、SDK 与原生端**：WebDAV 非根目录 `_root_url()` 补全结尾 `/`，避免 PROPFIND 重定向与相对 `href` 解析到父目录；SDK 含 `/` 的排除规则同时匹配其全部后代路径（修复远程扁平遍历），下载路径锁改为引用计数在有等待者归零后自动回收；AI 字幕切块支持带数字编号的标准 WebVTT cue，续块保留编号与时间轴且不再产生只有表头的空块；OpenSubtitles JWT 缓存键绑定 `base_url` / API Key / 用户名 / 密码摘要，切换账号或镜像后不会复用旧令牌；原生壳 `probeServer()` 以 `Promise.race` 强制超时，即使旧 WebView 无 `AbortController` 或 `fetch` 忽略 abort 也不会永久卡住；iOS 插件统一经 `soluneOnMain` 在主队列读取 `WKWebView.url`，服务器 URL 归一化折叠重复斜杠并按路径段比较页面归属。
- **用户侧前端**：播放器 HLS 致命错误与 `<audio>` 错误统一收尾，停止进度上报定时器、停止活跃播放会话、清除失效媒体源并重置状态；`DetailView` 剧集首屏在季请求返回前即渲染主视觉与标题（季区域使用本地骨架屏），收藏 / 追更 / 海报下载增加操作令牌并捕获下载标题与 URL，Escape 捕获阶段关闭弹窗并阻止下层浮层同时关闭；语言与 TV 模式记录服务端同步标记，已同步设备会跟随账号后续变更而显式本机选择仍保留；`library` store 新增原子 `reload()`（失败保留旧导航数据），`AppShell` 加载失败显示重试入口并响应 `online`，家长控制更新失败提示；`HeroCarousel` 支持焦点 / 页面隐藏 / 减少动态偏好实时暂停并提供显式暂停按钮，`Row` / Hero 箭头在 `:focus-within` / `:focus-visible` 显示；TV `focusableElements()` 过滤 `opacity:0` 与 `pointer-events:none` 元素；`SearchPalette` 在捕获阶段消费 Escape 避免与音乐 / 引导浮层冲突，`MusicBar` / `OnboardingTour` / `PhotoLightbox` 增加 `defaultPrevented` 与传播保护；`party` store 仅在连接稳定 30 秒后重置重连退避。
- **管理侧前端**：`DashboardView` / `LibrariesView` / `LayoutView` 定时轮询在上一次请求未完成时跳过，避免慢响应持续被新请求淘汰导致界面永不更新，手动刷新仍保留序号丢弃过期结果；`ReviewView` 使用独立翻页偏移追踪并跳过重复页、分页全为重复项时不再提前隐藏「加载更多」；`LibrariesView` 英文界面使用 `labelEn` 与英文类型描述；管理侧 i18n 同步标记与用户侧一致。
- **兼容与测试**：73 个源码版本标记同步为 `0.1.25`（Android `versionCode 26` / iOS `CURRENT_PROJECT_VERSION 26`、三份 Logo、锁文件与 compose 默认标签），不新增数据库迁移或破坏性 API；新增 `backend/tests/test_v0125_kernel_plugin_improvements.py` 16 项回归测试，新增 / 更新 Web 7 项与管理侧 6 项 Vitest 用例，并更新版本契约断言。

### 版本与质量

- **版本**：73 个源码版本标记、三份品牌 Logo 版本徽章、`uv.lock` 24 个 workspace 成员、`Cargo.lock` 的 `solune-desktop` 与三个 `package-lock.json` 统一升级为 `0.1.25`；Android `versionCode 26` / `versionName 0.1.25`，iOS `CURRENT_PROJECT_VERSION 26` / `MARKETING_VERSION 0.1.25`；`deploy/compose.yaml` 默认标签升级为 `0.1.25`。
- **测试**：后端 456 项 pytest（38 文件）、前端 728 项 Vitest（Web 520 + Admin 208）、72 项 Playwright E2E / 视觉 / 验收 / 原生壳测试、456 项真实服务器系统测试通过；完整本地与发布验证记录见 `docs/测试报告.md`。

[0.1.25]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.25

## [0.1.24] - 2026-12-28

批处理、并发健壮性与前端交互一致性版本：聚焦扫描追更 / 相册封面 / FTS 清理 / 后台总览的批量 SQL 化与 ffmpeg 探测缓存、片头片尾检测与弹幕 / 字幕挂载并发去重、115 / WebDAV 远程存储边界、AI 字幕翻译与 TMDB 多季并发，以及播放器 / 一起看 / 短视频 / 管理后台分页与多语言切换、鉴权刷新、TV 对话框作用域、相册灯箱与音乐浮层的交互竞态和可访问性修复；保持 `solune_api = 1.0` / SDK `API_VERSION = "1.0"` 兼容性不变。

### 修复与增强

- **扫描与后台批处理**：`scanner.py` 的追更事件收集批量加载订阅 / 用户 / 剧集标题并复用 `filter_accessible_items` 统一执行可见性与年龄分级过滤；相册容器同步批量校验照片 `file:` 封面并改用窗口函数选取替换封面；移除 `_resolve_series()` 内重复的条目索引，顶层容器仅在新建时索引一次。`search.py` 新增 `SearchService.remove_items()` 每 400 项按表分批执行 `DELETE ... IN`，删除媒体库时批量清理 FTS 索引。
- **后台总览与 ffmpeg 探测**：`/admin/overview` 标量统计合并为单条标量子查询 SELECT；`AppContext.ffmpeg_available()` 增加 60 秒 TTL 单飞缓存，`probe.ffmpeg_available()` 并发探测 ffmpeg / ffprobe，总览与系统页复用缓存避免重复探测。
- **并发与资源去重**：片头片尾检测先以最多 3 并发探测章节，章节已命中时跳过对应抽帧，无章节场景按剧集最多 3 并发抽取头尾帧并保持原顺序与时长对齐；弹幕 `fetch()` 按「条目 + 提供方签名」单飞并在锁内重查缓存；在线字幕挂载锁由全局单锁改为按文件分锁；照片变体清理改用定向 `glob` 匹配同照片同尺寸旧文件；自助改密成功后立即停止该用户全部活跃播放会话，与管理员重置密码保持一致。
- **一起看广播收敛**：`PartyManager` 拆分发送与成员通知逻辑，死连接清理后最多 4 轮补发 `members` 与 `sync`，处理成员通知过程中再次遇到死连接的级联场景，剩余客户端不再停留在过期成员 / 房主状态。
- **插件边界与并发**：115 云盘遇到满页重复（>=1000 条）时中止遍历并抛出明确错误，避免误标文件缺失，同时保留小页重复视为分页结束的兼容；WebDAV 真实客户端改为流式 PROPFIND 并在 8 MiB 提前中止，保留 fake client 兼容路径；OpenAI 字幕翻译以最多 3 并发调用并保序落盘，`split_vtt_chunks` 切分超大字幕块且每块不超过上限；TMDB 多季分集以最多 4 并发拉取并保持季 / 集顺序。
- **用户侧前端交互一致性**：`PlayerView` 为继续观看标记增加互斥、投屏请求以序号与加载代数丢弃过期响应且过期请求仅 best-effort 停止旧投屏、设备列表与放映厅加入结果按序号 / 路由校验，窗口尺寸与全屏变化时重算弹幕层尺寸；`ShortsView` 自动播放后校验序号与索引避免过期结果覆盖播放状态；`CollectionsView` 重试时清除错误；`SearchPalette` 关闭时清空查询与结果避免重开出现假空态；Web 鉴权刷新重试仍 401 时清理令牌并派发 `solune:unauthorized`；Web / 管理侧 `updateProfile` 串行队列避免响应乱序覆盖；`sanitizeFilename` 截断不拆断 UTF-16 代理对并再次清理尾部点 / 空格；TV 方向键与 Enter 在存在 `[role="dialog"]` 时限定在对话框内；音乐「正在播放」浮层支持 Escape 关闭；相册灯箱关闭按钮自动聚焦、卸载恢复焦点并拦截已处理按键的默认滚动行为。
- **管理侧前端**：`LayoutView` 切换语言防重入、仅提交语言字段并在失败时回滚到原语言；`ItemsView` / `JobsView` / `SystemView` 分页仅在请求成功后提交页码，加载期间禁用翻页按钮，系统信息加载以序号丢弃过期响应。
- **iOS 原生壳**：`AppDelegate.clearServer` 仅允许从本地壳页面调用，收紧来源校验。
- **兼容与测试**：73 个源码版本标记同步为 `0.1.24`（Android `versionCode 25` / iOS `CURRENT_PROJECT_VERSION 25`、三份 Logo、锁文件与 compose 默认标签），API 契约不新增不兼容变更；新增 `backend/tests/test_v0124_kernel_plugin_improvements.py` 15 项回归测试（115 满页重复、WebDAV 流式上限、AI 并发切块、TMDB 多季并发、片头片尾跳过抽帧与并发、扫描 FTS 去重索引、追更批量与权限过滤、相册封面批量校验与回退、删除库 FTS 批量、总览 ffmpeg 缓存、改密停会话、一起看级联死连接收敛、弹幕单飞、照片变体定向清理、iOS `clearServer` 契约），并新增 Web 9 项、管理侧 5 项 Vitest 用例；同步更新版本契约断言。

### 版本与质量

- **版本**：73 个源码版本标记、三份品牌 Logo 版本徽章、`uv.lock` 24 个 workspace 成员、`Cargo.lock` 的 `solune-desktop` 与三个 `package-lock.json` 统一升级为 `0.1.24`；Android `versionCode 25` / `versionName 0.1.24`，iOS `CURRENT_PROJECT_VERSION 25` / `MARKETING_VERSION 0.1.24`；`deploy/compose.yaml` 默认标签升级为 `0.1.24`。
- **测试**：后端 440 项 pytest（37 文件）、前端 715 项 Vitest（Web 513 + Admin 202）、72 项 Playwright E2E / 视觉 / 验收 / 原生壳测试、456 项真实服务器系统测试通过；完整本地与发布验证记录见 `docs/测试报告.md`。

[0.1.24]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.24

## [0.1.23] - 2026-12-28

常规优化、提供方并发与状态一致性版本：聚焦用户首页 / 后台媒体库与总览的批量 SQL 化、元数据 / 字幕 / 弹幕 / 投屏提供方并发调用、一起看广播失败后的成员与房主同步、字幕翻译并发单飞与缓存保护、照片变体生成锁内重读源指纹，以及音乐 / 相册 / 片单页面的请求竞态与重复提交；保持 `solune_api = 1.0` / SDK `API_VERSION = "1.0"` 兼容性不变。

### 修复与增强

- **批量媒体库与后台概览**：用户侧新增 `library_payloads()`，媒体库计数与封面（窗口函数选取最新海报）按批次查询，`/libraries` 与 `/me/home` 不再随媒体库数量线性增加查询；管理侧新增 `_admin_library_payloads()` 统一批量加载条目数、文件数、路径与活跃扫描任务，`/admin/libraries` 与媒体库创建 / 更新返回保持原字段语义；`/admin/overview` 批量统计各媒体库条目数并批量加载活跃播放会话的用户与条目信息。
- **提供方并发调用**：元数据 `search` / `enrich` 以最多 4 并发查询全部适用 provider 并按注册优先级顺序处理结果；在线字幕搜索、弹幕聚合同样以最多 4 并发查询提供方并保留原有结果排序 / 去重 / 失败回退 / 缓存语义；DLNA 投屏设备描述抓取以最多 8 并发执行并按 SSDP 发现顺序保留设备。
- **一起看广播一致性**：`PartyManager.broadcast()` 在发送失败清理死连接后，如成员列表或房主发生变化，立即向剩余连接重新广播 `members` 与 `sync`（含新房主提升），不再让客户端停留在过期成员 / 房主状态；单人房间死连接清理保持幂等。
- **字幕翻译并发与缓存**：`translate_subtitle` 按「字幕流 + 目标语言」串行单飞，并发请求同一翻译只调用一次翻译插件，其余请求复用刚写入的缓存；翻译期间源字幕发生变化时不写入过期缓存，缓存清理只删除不晚于新缓存文件的旧版本，避免旧请求误删新缓存。
- **照片变体与图片缓存并发**：`ImageService.photo_variant()` 在生成锁内重新读取源文件指纹并检查目标，避免源文件在等待期间变化后写入旧指纹文件；旧变体清理移入同一把锁内；`_note_growth()` 的待处理字节与扫描标记更新加锁，缓存淘汰在锁外执行避免嵌套死锁。
- **检索大小写一致性**：媒体库条目搜索与管理侧条目搜索统一使用 `lower()` 比较标题 / 原始标题 / JSON 别名，修复 PostgreSQL 上 `LIKE` 区分大小写、与 SQLite 行为不一致的问题。
- **用户侧前端竞态**：`MusicView` / `PhotosView` 为完整刷新与加载更多增加请求序号与令牌，刷新后忽略过期响应并重置加载更多状态；`MyView` 取消追更后使在途订阅列表响应失效，不再恢复已取消条目；`CollectionDetailView` 删除片单增加全局互斥，删除期间禁用按钮并忽略重复点击（补齐英文词条）。
- **兼容与测试**：73 个源码版本标记同步为 `0.1.23`（Android `versionCode 24` / iOS `CURRENT_PROJECT_VERSION 24`、三份 Logo、锁文件与 compose 默认标签），API 契约不新增不兼容变更；新增 `backend/tests/test_v0123_kernel_plugin_improvements.py` 10 项回归测试（用户 / 管理侧批量查询次数恒定、年龄分级过滤、大小写检索、四类提供方并发与顺序、一起看死连接成员 / 房主通知、字幕翻译单飞与缓存更新、照片变体锁内指纹重读、批量助手空集返回），并新增 Web 4 项 Vitest 用例；同步更新版本契约断言。

### 版本与质量

- **版本**：73 个源码版本标记、三份品牌 Logo 版本徽章、`uv.lock` 24 个 workspace 成员、`Cargo.lock` 的 `solune-desktop` 与三个 `package-lock.json` 统一升级为 `0.1.23`；Android `versionCode 24` / `versionName 0.1.23`，iOS `CURRENT_PROJECT_VERSION 24` / `MARKETING_VERSION 0.1.23`；`deploy/compose.yaml` 默认标签升级为 `0.1.23`。
- **测试**：后端 425 项 pytest（36 文件）、前端 701 项 Vitest（Web 504 + Admin 197）、72 项 Playwright E2E / 视觉 / 验收 / 原生壳测试、456 项真实服务器系统测试通过；完整本地与发布验证记录见 `docs/测试报告.md`。

[0.1.23]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.23

## [0.1.22] - 2026-12-27

常规优化、批量查询与真实缺陷修复版本：聚焦列表 / 详情 / 权限与片单导入的批量 SQL 化消除 N+1、内封字幕与远程缓存的并发去重、任务队列共享唤醒丢失修复、媒体文件缺失时照片与字幕的一致性拒绝、相似推荐并发评分，以及用户侧「我的 / 片单 / 搜索面板」过期响应竞态；保持 `solune_api = 1.0` / SDK `API_VERSION = "1.0"` 兼容性不变。

### 修复与增强

- **批量查询与 N+1 消除**：`build_item_detail` 将剧集每个季的 `episodeCount` / `watchedCount` 汇总为两条分组查询；`/me/subscriptions` 一次批量加载系列并复用 `filter_accessible_items` 统一执行库可见性 / 继承年龄分级过滤；`/me/collections` 以批量方式加载全部片单的条目、协作者与所有者并保持条目顺序 / 封面 / `contains` / `itemCount` / `role` / 分享令牌语义，片单导入改为按显式 ID 与标题（含 `kind` / `year` 过滤）批量预取匹配，最多 10000 项不再逐条查询；`_image_key_accessible` 改为批量可见性过滤并用 `MediaItem.id.in_(subquery)` 替代对含 JSON 列条目行的 `SELECT DISTINCT`（修复 PostgreSQL 上演员头像访问的潜在 SQL 错误）；管理侧待确认队列一次加载全部文件与候选；`home()` 首页 Hero / 最近入库按「媒体库 + 条目 kind」配对查询；媒体库筛选项过滤空白类型并稳定排序；`similar_items` 以最多 8 个并发调用推荐打分插件并保留 5 秒单项超时、非有限值拒绝与默认相似度回退。
- **并发与资源去重**：内封字幕提取以缓存路径为键做单飞（WeakValueDictionary 异步锁），并发请求同一字幕只启动一次 ffmpeg；`JobQueue` 以唤醒纪元 + 等待 future 取代多 worker 共享清理的 `asyncio.Event`，任务提交落在 worker 正在查询数据库期间也不会丢失唤醒（立即重查）；SDK `RemoteCacheBackend` 为每个缓存路径增加线程锁，`resolve()` / `walk()` 并发下载同一远程文件只执行一次，manifest 读取统一受锁保护。
- **媒体可用性一致性**：`MediaFile.missing_at` 非空时照片原图 / 变体、外挂 / 内封字幕读取与字幕翻译统一返回 404，与媒体流与播放决策保持一致。
- **用户侧前端竞态**：`MyView` 以页面纪元丢弃刷新后返回的过期加载更多响应，刷新时重置历史 / 收藏加载状态，并以订阅序号避免重试请求被旧响应覆盖（重试会重新发请求而不是被旧 loading 挡住）；`CollectionsView` 删除片单期间禁用删除按钮并忽略重复点击；`SearchPalette` 关闭 / 卸载时取消待触发的防抖定时器并递增查询序号，关闭后才返回的联想响应不再回写结果或 loading。
- **兼容与测试**：73 个源码版本标记同步为 `0.1.22`（Android `versionCode 23` / iOS `CURRENT_PROJECT_VERSION 23`、三份 Logo、锁文件与 compose 默认标签），API 契约不新增不兼容变更；新增 `backend/tests/test_v0122_kernel_plugin_improvements.py` 9 项回归测试（批量统计与查询次数稳定、订阅 / 片单批量与导入匹配、图片权限与头像、字幕单飞、缺失文件拒绝、任务唤醒、远程缓存并发去重、推荐并发评分），并新增 Web 3 项 Vitest 用例；同步更新版本契约断言。

### 版本与质量

- **版本**：73 个源码版本标记、三份品牌 Logo 版本徽章、`uv.lock` 24 个 workspace 成员、`Cargo.lock` 的 `solune-desktop` 与三个 `package-lock.json` 统一升级为 `0.1.22`；Android `versionCode 23` / `versionName 0.1.22`，iOS `CURRENT_PROJECT_VERSION 23` / `MARKETING_VERSION 0.1.22`；`deploy/compose.yaml` 默认标签升级为 `0.1.22`。
- **测试**：后端 415 项 pytest（35 文件）、前端 697 项 Vitest（Web 500 + Admin 197）、72 项 Playwright E2E / 视觉 / 验收 / 原生壳测试、456 项真实服务器系统测试通过；完整本地与发布验证记录见 `docs/测试报告.md`。

[0.1.22]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.22

## [0.1.21] - 2026-12-27

常规优化、并发竞态与真实缺陷修复版本：聚焦会话瞬时故障恢复闭环、自服务账号与密钥并发串行、一起看 / 搜索 / 筛选分页竞态、配置与请求标识边界、远程路径与用户白名单校验、媒体探测字段截断与音频标签容错、图片缓存并发维护，以及 Android / iOS 原生壳 URL 与文件名边界；保持 `solune_api = 1.0` / SDK `API_VERSION = "1.0"` 兼容性不变。

### 修复与增强

- **会话瞬时故障恢复**：Web 与管理侧 `ApiError` 新增 `transient` 标记；401 后刷新令牌遇到网络错误、429 或 5xx 时保留 token 并把该标记透传给调用方；两侧 auth store 在启动阶段 `/auth/me` 因瞬时刷新失败返回 401 时不再清空令牌，改为挂接 `online` 重试并在恢复后派发会话恢复事件。
- **账号与认证并发**：`PATCH /auth/me`、修改密码、创建个人 API 密钥统一在 `admin_lock` 下刷新用户状态并提交；并发偏好 PATCH 合并而非互相覆盖，API 密钥配额在并发请求下严格生效，并发改密仅有一个请求能用旧密码成功；禁用 / 删除后的账号请求在锁内被拒绝。
- **一起看容量与状态竞态**：`PartyManager` 新增房间上限（默认 1000，超出返回 429 `party_capacity`）；Web `party` store 以连接 / 动作序号丢弃过期 ticket 与旧 socket 回调，离开房间或新连接接管后旧请求不再清空或覆盖新会话，`create` 在取消后不再重新激活房间或弹出无效提示。
- **分页与页面竞态**：`SearchView` 为 `loadMore` 增加独立令牌避免旧请求清理新加载状态；`BrowseView` 筛选重置时同步清除 `loadingMore`；`DetailView` 的 `loadMoreChildren` 与跳转条目隔离并重置收藏 / 订阅忙碌标记；管理侧 `ReviewView` 仅在请求仍为当前序号时清理加载更多状态并重置切换列表的旧分页状态。
- **配置、请求标识与输入边界**：`SOLUNE_BASE_PATH` 拒绝 `.` 与 `..` 路径段（与一键安装器一致）；`X-Request-Id` 仅接受 1–64 位 `[A-Za-z0-9._:-]`，其余生成 16 位十六进制，避免日志 / 响应头注入；媒体库白名单限制最多 500 个用户且拒绝超长 ID；远程存储根路径统一折叠空段 / `.` 并拒绝控制字符、反斜杠与 `..`。
- **媒体探测与缓存健壮性**：ffprobe 输出的容器 / 编解码 / profile / 语言 / 字幕格式字段按数据库列宽截断，时长 / 码率 / 索引等整数钳制到 32 位范围；音频标签数字解析拒绝超长数字串、字段截断至 512 字符并钳制时长；元数据 `extra` 递归丢弃 `_` 前缀隐藏键并限制顶层最多 100 项；图片缓存淘汰仅删除已完成 `.jpg` 派生文件，不再误删并发写入的 `.tmp` 临时文件。
- **原生移动壳**：Android `ServerUrlPolicy` 在原始路径与解码后路径双重拒绝 `.` / `..` 段、编码斜杠 / 反斜杠、编码空白与控制字符；iOS `sanitizeFilename` 截断 120 字符后再次清理新暴露的尾部点 / 空格并保证非空回退。
- **兼容与测试**：73 个源码版本标记同步为 `0.1.21`（Android `versionCode 22` / iOS `CURRENT_PROJECT_VERSION 22`、三份 Logo、锁文件与 compose 默认标签），API 契约不新增不兼容变更；新增 `backend/tests/test_v0121_kernel_plugin_improvements.py` 9 项、安装器 `.` 路径段校验、Web / 管理侧 / 原生壳回归与契约测试。

### 版本与质量

- **版本**：73 个源码版本标记、三份品牌 Logo 版本徽章、`uv.lock` 24 个 workspace 成员、`Cargo.lock` 与三个 `package-lock.json` 统一升级为 `0.1.21`；Android `versionCode 22` / `versionName 0.1.21`，iOS `CURRENT_PROJECT_VERSION 22` / `MARKETING_VERSION 0.1.21`；`deploy/compose.yaml` 默认标签升级为 `0.1.21`。
- **测试**：后端 406 项 pytest、前端 694 项 Vitest（Web 497 + Admin 197）、Playwright E2E / 视觉 / 验收 / 原生壳测试、Android JVM 单测与真实启动验收通过；完整本地与发布验证记录见 `docs/测试报告.md`。

[0.1.21]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.21

## [0.1.20] - 2026-12-27

常规优化、安全边界与真实缺陷修复版本：聚焦元数据图片 SSRF / 重定向与演职员边界、插件沙箱探针与市场更新回滚、远程存储下载上限、图片缓存容量淘汰与照片变体清理、可信代理客户端 IP、查询分页 / 年份 / 排序边界与可见性过滤，Web / 管理侧并发竞态与键盘可达性，以及 Tauri / Android / iOS 原生壳资源与导航安全；保持 `solune_api = 1.0` / SDK `API_VERSION = "1.0"` 兼容性不变。

### 修复与增强

- **内核、媒体与元数据**：`metadata.py` 新增元数据图片 URL / DNS 校验与逐跳重定向校验（默认拦截内网 / 回环 / link-local，仅显式开启 `SOLUNE_ALLOW_PRIVATE_METADATA_IMAGES=true` 放行），写入前预取季 / 集图片，限制演职员最多 200 条、分块查询并最多预取 32 个头像、批量 flush；NFO 插件演职员上限 200；`danmaku.py` 容错 `OverflowError` 并逐条跳过畸形弹幕；`playback.py` 超长 Range 数字返回 416；`storage.py` 跳过越界文件符号链接并记录失败保护；`probe.py` 流式限制 4 MiB 输出并裁剪 `raw`；`scanner.py` 将抽帧移至写事务之前。
- **插件沙箱与远程存储**：`plugins/sandbox.py` bwrap 同样应用 rlimits 并新增 `bwrap_usable()` 探针；`plugins/process.py` 仅在 bwrap 探针不可用时降级 limits，启动失败清理子进程与任务，`ProcessPlugin.setup` 失败关闭 RPC；`marketplace.py` 更新后启动失败恢复旧版本目录；SDK 与 `storage.cloud` / `storage.webdav` / `storage.smb` 远程下载统一 64 GiB 单文件上限并支持按声明大小提前截断，SDK 以可选 `max_bytes` 关键字兼容第三方插件；JSON 响应增加上限。
- **图片缓存**：`images.py` 按 `image_cache_mb` 淘汰派生 JPG（保留 `.src`），并清理旧时间戳照片变体；`context.py` 传入缓存容量配置。
- **API、权限与认证**：`ws.py` 将 `item.metadata.updated` 收窄为管理员专属事件；`auth.py` 原子化 logout 更新，登录限流与审计 IP 使用可信代理来源（`SOLUNE_TRUSTED_PROXIES`，默认 `127.0.0.1` / `::1`）解析 `X-Real-IP` 与最右不可信 `X-Forwarded-For`；`admin.py` 角色变更同时停止活跃播放会话；`library.py` / `playback.py` 补全可见性与年龄分级过滤；分页 / 年份 / `sortOrder` 参数增加范围上限；`search.py` 在候选窗口填满时继续全量扫描以返回稳定 `total`。
- **脚本与发布校验**：`deploy/install.sh` 卸载始终校验运行时目录包含关系且仅 `has_unit=1` 时删除运行时；`seed_demo.py` 禁止 `--force` 删除受保护目录；`verify_release.py` 精确匹配 compose 镜像标签边界；`verify_python_dist.py` 校验 sdist `PKG-INFO` 版本；`smoke_python_dist.py` 要求 21 个官方插件全部 `running`；`assemble_release_assets.py` 拒绝未知附件。
- **Web 前端**：Web 与管理侧 `/auth/me*` 纳入 401 刷新重试；播放器 HLS `seekRatio` / `prev` 依据 `hls` 状态并支持无 `src` 媒体；`SearchPalette` 忽略输入法组合中的 Enter，并支持焦点离开输入框后的全局 Esc / 方向 / Enter；`ShortsView` 全局键盘事件忽略聚焦交互控件；`party` store 在 4401 / 4403 / 4404 终止关闭时清空房间并保留错误；`PlayerView` 修复结束自动续播与创建放映厅 / 离开的竞态、监听放映厅终止并在面板提示、播放档位标签本地化；`DetailView` 季加载失败显示错误与重试且订阅切换使旧 GET 失效；`MyView` 追更加载态；补充放映厅结束文案；iOS `openServerSettings` 优先调用 `SoluneLink.openSetup` 并失败回退。
- **管理侧**：`ReviewView` 修复被后发请求抢占后 `loading` / `loadingMore` 永久卡住；`LoginView` 初始化遇到 409 `already_initialized` 自动刷新状态；`StoragesView` 对必填字段 trim 校验，并校验端口 1–65535 与超时 1–300 秒，补齐英文词条。
- **原生壳**：Tauri 改为 app 级菜单安装、下载目录使用系统 `download_dir()`、最小化 / 非法尺寸回退 `normal_size` 或默认值并抽出 `effective_geometry_size`、文件名截断 120 字符后再次清理尾部点 / 空格并新增 Rust 单测；Android 新增 `SoluneBridgeWebViewClient` 在远程服务器下从 `assets/public` 提供 `index.html` / `error.html` / `shell.css` / `shell.js` / `error.js`，修复离线错误页资源与 `openSetup`；iOS 新增 `SoluneNavigationGuard` 将顶层导航锁定到已存服务器 origin 或本地壳，阻止旧服务器历史回退并将外部链接交给系统浏览器，`SoluneFilePlugin` / `SoluneLinkPlugin` 校验页面来源并新增 `setServer` / `clearServer` / `openSetup`，`shell.js` 连接前同步服务器地址。
- **兼容与测试**：73 个源码版本标记同步为 `0.1.20`（Android `versionCode 21` / iOS `CURRENT_PROJECT_VERSION 21`、三份 Logo、锁文件与 compose 默认标签），API 契约不新增不兼容变更；新增 `backend/tests/test_v0120_kernel_plugin_improvements.py` 18 项与安装器 2 项回归测试，并扩展 Web / 管理侧 / 脚本契约测试。

### 版本与质量

- **版本**：73 个源码版本标记、三份品牌 Logo 版本徽章、`uv.lock` 24 个 workspace 成员、`Cargo.lock` 与三个 `package-lock.json` 统一升级为 `0.1.20`；Android `versionCode 21` / `versionName 0.1.20`，iOS `CURRENT_PROJECT_VERSION 21` / `MARKETING_VERSION 0.1.20`；`deploy/compose.yaml` 默认标签升级为 `0.1.20`。
- **测试**：后端 397 项 pytest、前端 685 项 Vitest（Web 490 + Admin 195）、72 项 Playwright E2E / 视觉 / 验收 / 原生壳测试、14 项 Rust 单测与 11 项 Android JVM 单测通过；完整本地与发布验证记录见 `docs/测试报告.md`。

[0.1.20]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.20

## [0.1.19] - 2026-12-26

内核、插件运行时、管理侧 / 用户侧交互与桌面 / 移动客户端链路完整性及缺陷修复版本：聚焦插件 SQL 守卫与进程外结果边界、任务取消与最终状态原子性、在线字幕并发挂载、投屏 XML / URL 校验、SDK 语义化版本校验，一起看 / 播放器 / 设置页 / 管理后台竞态与陈旧响应，以及 Tauri / Android 客户端边界加固；保持 `solune_api = 1.0` / SDK `API_VERSION = "1.0"` 兼容性不变。

### 修复与增强

- **内核与插件运行时**：`PluginDB` 对禁止 SQL 函数的检查同时覆盖带引号标识符（`"pg_read_file"`、`[readfile]`、反引号 `load_extension` 及 schema 限定形式），并补充 PostgreSQL 文件 / 目录函数黑名单；`JobQueue` 将任务完成（成功 / 失败重试 / 取消）收口到与 `cancel` 共用的 `_claim_lock` 原子事务 `_finish_job`，消除「取消已返回成功却被成功结果覆盖」的竞态；`ProcessRpc` 的结果解析容忍非列表 / 标量字段、拒绝非有限评分与布尔数值、限制标题简介长度；SDK `parse_semver` 拒绝空段 / 空版本 / 超过 3 段 / 非 ASCII 数字，防止损坏版本号进入清单校验与插件市场比较。
- **插件与媒体链路**：在线字幕下载在文件写入后将索引查询、复用判断与轨道插入 / 更新纳入锁内，避免并发下载同一字幕生成重复外挂轨道；字幕搜索容忍提供方 `downloads` 非有限值等异常；投屏 DIDL 元数据对 URL / 标题 / MIME 完整 XML 转义（不信任预置实体），`/cast/play` 严格拒绝缺主机、带凭据、空白 / 控制字符 / 反斜杠与非法端口地址。
- **用户侧 Web**：`party` store 在等待 ticket 期间离开房间不再创建残留连接；握手 / 重连收到 4401 / 4403 / 4404 终止码立即停止重连并退出失效房间；音乐 `handleEnded` 以播放代次与结束令牌防止切歌后旧上报完成再推进 / 重播当前曲目；`PlayerView` 过期的加载响应只停止自己创建的播放会话（不再误停新播放会话），投屏控制响应过期不再清除新建投屏状态；设置页修改密码后立即清空已撤销的 API 密钥并丢弃在途旧列表，自动连播与密钥加载防并发乱序；`MediaImage` 在鉴权令牌刷新后重试失败图片；`PluginSlot` 插件热重载替换失败组件后自动重置错误边界；`BrowseView` 筛选重载清除陈旧加载更多错误。
- **管理侧**：`LayoutView` 为角标刷新增加请求序号，丢弃晚到的过期总览响应；`ItemsView` 重新刮削增加全局互斥并仅在仍为当前任务时释放状态；`PluginsView` 配置保存防重复提交。
- **桌面 / 移动客户端**：Tauri 仅将 `tauri://localhost` 与 `http(s)://tauri.localhost` 识别为本地壳页，`record_normal_size` 忽略最小化 / 过渡期间的非有限或低于最小尺寸占位值以免丢失正常窗口尺寸；Android `DownloadPolicy.sanitizeFilename` 截断 120 字符时保留 UTF-16 代理对并再次清理截断后暴露的尾部点 / 空格。
- **兼容与测试**：73 个源码版本标记同步为 `0.1.19`（Android `versionCode 20` / iOS `CURRENT_PROJECT_VERSION 20`、三份 Logo、锁文件与 compose 默认标签），API 契约不新增不兼容变更；新增 `backend/tests/test_v0119_kernel_plugin_improvements.py` 6 项，并扩展前端 / 管理侧 / Rust / Android JVM 回归测试。

### 版本与质量

- **版本**：73 个源码版本标记、三份品牌 Logo 版本徽章、`uv.lock` 24 个 workspace 成员、`Cargo.lock` 与三个 `package-lock.json` 统一升级为 `0.1.19`；Android `versionCode 20` / `versionName 0.1.19`，iOS `CURRENT_PROJECT_VERSION 20` / `MARKETING_VERSION 0.1.19`；`deploy/compose.yaml` 默认标签升级为 `0.1.19`。
- **测试**：后端 377 项 pytest、前端 673 项 Vitest（Web 482 + Admin 191）、72 项 Playwright E2E / 视觉 / 验收 / 原生壳测试、13 项 Rust 单测与 11 项 Android JVM 单测通过；完整本地与发布验证记录见 `docs/测试报告.md`。

[0.1.19]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.19

## [0.1.18] - 2026-12-26

桌面 / 移动客户端可靠性与 PWA 体验优化版本：聚焦 Tauri 下载防覆盖与窗口状态恢复、窗口置顶 / 缩放持久化，Android URL 策略边界加固，iOS 保存插件生命周期、系统外链打开与返回滑动手势，共享设置 / 错误页地址校验与探测缓存，以及 PWA 独立离线缓存、等待中更新提示与一键刷新；保持 `solune_api = 1.0` / SDK `API_VERSION = "1.0"` 兼容性不变。

### 修复与增强

- **Tauri 桌面壳**：`handle_download` 清理 WebView 文件名中的控制 / 非法字符与 Windows 保留设备名并截断至 120 字符，下载目录目标已存在时自动编号 `name (1).ext` 等避免覆盖已有文件；`window-state.txt` 升级为 4 字段（兼容旧 3 字段）保存并恢复页面缩放，通过 `WindowEvent::Resized` 记录非最大化 / 非全屏时的正常窗口尺寸，使最大化 / 全屏后仍可还原到可用大小；菜单新增「窗口置顶」勾选项并在切换时同步勾选状态，缩放调整后立即落盘。
- **Android 壳**：`ServerUrlPolicy` 解析阶段拒绝内部空白 / NBSP / 控制字符与反斜杠，校验阶段拒绝 `.` / `..` 路径段以及空查询 / 片段（`?` / `#`）；补充对应 JVM 回归测试（7 项 URL 策略 + 3 项下载策略 + 1 项 Capacitor 模板，共 11 项）。
- **iOS 壳**：`SoluneFilePlugin` 将保存状态与弹窗生命周期收敛到主线程，拒绝在已有弹窗或窗口不可用时呈现，并实现 `UIAdaptivePresentationControllerDelegate` 处理交互式取消、保证回调只完成一次并清理临时目录；新增 `SoluneLinkPlugin` 通过系统打开经校验的 `http(s)` / `mailto` / `tel` 外链，前端 `openExternal` 对 `mailto` / `tel` 不再调用仅支持 `http(s)` 的 Browser 插件并在 Browser 失败时回退到系统打开器；`MainViewController` 开启 WKWebView 返回 / 前进滑动手势，iOS 设置页进入本地配置页改用 `location.replace` 避免旧服务器残留在历史中。
- **共享原生设置 / 错误页**：`native/shell` 的 `/healthz` 探测强制 `cache: 'no-store'`；`shell.js` 与 `error.js` 统一拒绝含内部空白 / 控制字符、查询串（含空 `?`）与片段（含空 `#`）的地址，错误页不再静默丢弃查询 / 片段而正确回退原生有效地址。
- **PWA / Web 前端**：Service Worker 安装时独立缓存应用壳与 manifest，单个请求失败不再放弃整个离线壳；更新监听兼容页面加载时已处于 `waiting` 的 worker；新版本 Toast 增加「立即刷新」动作按钮并支持执行后关闭（12 秒展示并调用 `window.location.reload()`），补齐中英文词条与 Toast / UI / PWA / 原生桥测试；新增原生壳错误页校验与探测缓存 E2E 用例。
- **兼容与测试**：73 个源码版本标记同步为 `0.1.18`（Android `versionCode 19` / iOS `CURRENT_PROJECT_VERSION 19`、三份 Logo、锁文件与 compose 默认标签），API 契约不新增不兼容变更；新增 `backend/tests/test_v0118_client_improvements.py` 4 项客户端静态 / 行为契约测试，更新前端 / E2E / 安装器 / 发布测试版本断言。

### 版本与质量

- **版本**：73 个源码版本标记、三份品牌 Logo 版本徽章、`uv.lock` 24 个 workspace 成员、`Cargo.lock` 与三个 `package-lock.json` 统一升级为 `0.1.18`；Android `versionCode 19` / `versionName 0.1.18`，iOS `CURRENT_PROJECT_VERSION 19` / `MARKETING_VERSION 0.1.18`；`deploy/compose.yaml` 默认标签升级为 `0.1.18`。
- **测试**：后端 371 项 pytest、前端 660 项 Vitest（Web 471 + Admin 189）、72 项 Playwright E2E / 视觉 / 验收 / 原生壳测试、12 项 Rust 单测与 11 项 Android JVM 单测通过；完整本地与发布验证记录见 `docs/测试报告.md`。

[0.1.18]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.18

## [0.1.17] - 2026-12-26

管理侧与用户侧体验优化及缺陷修复版本：聚焦断网 / 5xx 时会话刷新恢复与登录状态重试、搜索 / 历史 / 收藏 / 片单的批量访问过滤、片单与详情页并发竞态、音乐与相册分页统计、管理接口输入边界与个人 API 密钥上限、偏好保存并发锁以及系统页审计日志刷新；保持 `solune_api = 1.0` / SDK `API_VERSION = "1.0"` 兼容性不变。

### 修复与增强

- **会话恢复与登录体验**：用户侧 `api.ts` 新增 `refreshSessionWithStatus`，401 后刷新遇到网络错误、429 或 5xx 时保留 access token 且不派发 `solune:unauthorized`，仅确证的 401 / 403 才清理会话；用户侧与管理侧 auth store 在瞬时失败后挂接 `online` 重试并分别派发 `solune:session-restored` / `solune:admin-session-restored`，显式退出时解除挂起重试；用户侧登录页支持服务状态检查失败后的内联重试（失败期间禁用提交）、在恢复事件后按安全的 `redirect` 目标自动跳转并防重复提交；Toast 最多保留 5 条避免刷屏堆积。
- **访问控制查询与分页性能**：新增 `accessible_item_conditions` / `filter_accessible_items` 批量访问过滤助手（公开库 / 受限库白名单、删除状态、递归继承年龄分级一次 SQL 判定，结果与逐条 `item_accessible` 一致并保持顺序）；应用 `/search`、`/search/suggest`（隐藏候选不再消耗配额）、`/me/home` 继续观看 / 收藏、`/me/history`、`/me/favorites`（改为数据库层过滤 / 计数 / 分页并批量加载剧集）、片单列表 / 公开分享页 / 添加条目 / 导入匹配，消除逐条访问检查的 N+1 查询。
- **用户侧交互与竞态**：`BrowseView` 媒体库元信息加载失败不再以整页错误遮蔽已加载条目，改为顶部警告条 + 内联重试，条目请求返回的 library 信息可自动清除警告；`SearchView` 在新搜索加载期间忽略加载更多请求，清空查询时重置错误与 AI 解释；`CollectionsView` 防重复创建并拒绝超过 5 MB 的片单导入文件（读取前拦截）；`CollectionDetailView` 所有更新操作校验来源片单 ID，避免切到新片单后被旧请求覆盖，单次只允许一个条目移除并重置编辑 / 协作者输入状态；`DetailView` 加入片单弹窗使用请求序号防过期响应，同一时刻仅允许一个片单增删 / 新建操作；`MyView` 追更列表独立加载并提供失败重试（不再拖垮历史 / 收藏），空昵称给出提示并防止重复保存；`SettingsView` 主题 / 语言 / TV 模式 / 自动连播 / 家长控制写偏好期间忽略重复点击并在失败时回滚，密码卡片明确提示修改密码会一并删除个人 API 密钥；`MusicView` / `PhotosView` 页头统计改用实际总数并在分页未加载完时显示已加载 / 总数；播放器跳过标记探测与保存 / 清除互斥，在线字幕下载同一时间只处理一项。
- **管理侧体验与 API 边界**：`/admin/libraries` 与 `PATCH` 的路径列表最多 64 条、排除模式最多 200 个（清理空白、去重、截断至 256 字符），本地路径解析遇到 NUL、符号链接循环等异常返回 422 `invalid_path` 而非 500；个人 API 密钥每账号上限 50 个（超出 422 `api_key_limit`），设置页文案同步；`SystemView` 为审计日志请求增加序号防乱序，顶部「刷新」同时刷新系统信息与当前审计日志页并在加载中禁用翻页；`UsersView` 防过期列表响应 / 重复保存与删除、更新删除确认文案说明会删除历史 / 收藏 / 片单 / 追更 / API 密钥，编辑自己时提示重置密码会退出其他设备并删除 API 密钥；`StoragesView` 删除确认文案与实际引用校验一致，启停 / 删除 / 保存加入并发与重复提交保护；`PluginsView` 在加载或切换期间忽略重复启停 / 重启；媒体库 / 条目 / 待确认编辑保存防重复提交。
- **兼容与测试**：保持 73 个源码版本标记同步为 `0.1.17`（Android `versionCode 18` / iOS `CURRENT_PROJECT_VERSION 18`、Logo、锁文件、compose 默认标签），API 契约不新增不兼容变更；新增 `backend/tests/test_v0117_interface_improvements.py` 验证批量访问过滤与逐条判定一致（管理员 / 普通 / 家长限制 / 匿名公开分享 / 空库 / 继承分级）、路径非法字符 / 路径与排除上限 / 清理，以及 API 密钥上限；更新前端 API / 认证 / 登录 / 浏览 / 搜索 / 片单 / 详情 / 我的 / 设置 / 音乐 / 相册 / 系统页 / 用户管理测试与 i18n 词典。

### 版本与质量

- **版本**：73 个源码版本标记、三份品牌 Logo 版本徽章、`uv.lock` 24 个 workspace 成员、`Cargo.lock` 与三个 `package-lock.json` 统一升级为 `0.1.17`；Android `versionCode 18` / `versionName 0.1.17`，iOS `CURRENT_PROJECT_VERSION 18` / `MARKETING_VERSION 0.1.17`；`deploy/compose.yaml` 默认标签升级为 `0.1.17`。
- **测试**：后端 367 项 pytest、前端 657 项 Vitest（Web 468 + Admin 189）、Playwright E2E / 视觉 / 验收 / 原生壳测试与新增访问过滤 / 会话恢复 / 片单竞态 / 系统页回归测试全部通过，完整记录见 `docs/测试报告.md`。

[0.1.17]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.17

## [0.1.16] - 2026-12-26

内核、插件运行时、一起看同步与一键安装器加固版本：聚焦继承年龄分级过滤一致性、插件 SQL / HTTP / 进程边界与资源上限、在线字幕 / 弹幕 / 推荐提供方超时、字幕文件与内封提取大小限制、市场索引与下载安全、前端竞态与一起看重连同步、安装器卸载与输入校验加固；保持 `solune_api = 1.0` / SDK `API_VERSION = "1.0"` 兼容性不变。

### 修复与增强

- **一键安装器校验与卸载**：`validate_app_env_inputs` 增加 `SOLUNE_BASE_PATH` 语法与路径段校验、布尔开关 / `SOLUNE_HWACCEL` 枚举 / 转码并发的取值范围校验；安装 / 数据 / 媒体目录保护扩展到 `/etc`、`/usr`、`/proc`、`/sys` 等系统目录的子目录；`canonical_path` 在缺少 `realpath` 时回退 `readlink -m` / 父目录解析并规范化重复斜杠；所有 GitHub / uv / Docker / Compose 外部下载增加 `--proto '=https' --proto-redir '=https'`。卸载容忍损坏的端口 / 数据目录 / 来源 / 版本配置，未受管的 systemd 预览文件不再阻断卸载（保留文件并警告），Docker 卸载在 `compose.yaml` 缺失时仍通过 `docker rm -f solune` 清理残留容器，并仅接受 Docker Compose v2；`detect_lan_ip` 不再误排除 `172.16/12` 局域网地址。
- **systemd 单元与服务安装**：新增 `ProtectKernelLogs` / `ProtectClock` / `ProtectHostname` / `RestrictNamespaces` / `RestrictRealtime` / `RestrictAddressFamilies` / 空 `CapabilityBoundingSet` 与 `AmbientCapabilities` / `UMask=0077` 加固；systemd 模式尝试安装 `bubblewrap`（失败仅告警并回退 rlimits）。
- **访问控制与图片权限**：`age_condition` 改为递归 CTE 沿 `parent_id` 与 `series_id` 传播祖先链最高年龄分级，与 `item_accessible` 的有效分级保持一致；`_image_key_accessible` 不再只检查前 20 个引用条目 / 40 条演职员引用，共享海报或被前序受限条目占用时不再误拒合法用户。
- **插件运行时、SQL 与 HTTP 边界**：`PluginDB` 额外拒绝 PostgreSQL 服务端文件 / 管理函数（`pg_read_file`、`pg_ls_dir`、`lo_import`、`dblink`、`pg_sleep` 等）与 SQLite 文件 / 扩展函数（`load_extension`、`readfile`、`writefile` 等）；`GuardedHttp` 改为流式读取响应并限制单个响应不超过 16 MiB（同时保留逐跳白名单与跨主机凭据剥离）；`ProcessRpc` 调用超时后标记 worker 不可用、终止子进程并保留超时原因，后续调用立即失败而不再复用卡死 worker。
- **提供方超时与资源上限**：在线字幕搜索 / 下载、AI 字幕翻译、自然语言搜索助手与相似推荐插件调用增加统一超时；在线字幕下载在解码前拒绝超过 2 MiB 的字节或字符串内容，外挂与翻译字幕文件统一限制 5 MiB；内封字幕 ffmpeg 提取改为分块读取并限制 5 MiB 输出与进程清理；弹幕提供方调用增加 15 秒超时与单项 16,000 条上限后再排序截断 8,000 条；云盘 / WebDAV 响应与投屏设备描述增加大小上限并使用流式读取；市场索引响应限制 2 MiB 并拒绝非 `http(s)` 下载地址。
- **前端会话与页面竞态**：一起看 store 在非主动断开时按 1s / 2s / 4s / 8s / 15s 退避自动重连并发送 `sync_request`，显式离开或房间失效（4401 / 4403 / 4404）停止重连；播放器在 `ready` 前缓存并延后应用房主同步、使用本地接收时间并对齐服务端 `at` 时钟（偏差超过 30 秒不采用服务端时间）、重连后房主重播当前状态 / 访客重新请求同步、访客就绪跳过本地续播覆盖、切到非放映厅条目自动离开放映厅；`ShortsView` 加载 / 分页与卸载增加序号保护，`CollectionDetailView` 路由切换忽略过期响应；管理侧补全云存储表单英文词典，桌面端下载目标始终限制在下载目录内，Android `ServerUrlPolicy.isLocalPage` 不再将 `https://localhost` 视为受信本地壳。
- **工程与质量**：CI 顶层增加 `permissions: contents: read`，PyPI Trusted Publishing 增加 `attestations: write`；`verify_release.py` 严格解析 Tauri CSP 指令并校验 iOS 后台音频 / 加密声明，安装器契约新增 systemd 加固与 `bubblewrap` 检查；`verify_python_dist.py` 对 sdist 同步检查全部前端 / 迁移 / SDK / 插件资源；`assemble_release_assets.py` 拒绝输出目录与输入目录重叠，避免误删下载制品。

### 版本与质量

- **版本**：73 个源码版本标记、三份品牌 Logo 版本徽章、`uv.lock` 24 个 workspace 成员、`Cargo.lock` 的 `solune-desktop` 与三个 `package-lock.json` 统一升级为 `0.1.16`；Android `versionCode 17` / `versionName 0.1.16`，iOS `CURRENT_PROJECT_VERSION 17` / `MARKETING_VERSION 0.1.16`；`deploy/compose.yaml` 默认标签升级为 `0.1.16`。
- **测试**：新增 `backend/tests/test_v0116_kernel_plugin_improvements.py` 覆盖继承年龄分级 / 共享图片权限、插件 SQL / HTTP 响应上限 / RPC 超时终止、字幕与弹幕超时和大小上限、市场索引与下载协议；扩展 `backend/tests/test_install_script.py`（输入校验、systemd 加固、局域网 IP、损坏配置卸载、无 compose 残留容器清理）与前端一起看重连 / 缓冲同步 / 时钟偏差 / 页面竞态测试；完整后端 / 前端 / E2E / 系统测试与发布记录见 `docs/测试报告.md`。

[0.1.16]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.16

## [0.1.15] - 2026-12-26

内核、内置插件与一键在线安装器加固与缺陷修复版本：聚焦安装器路径 / 配置归属 / 管理员密码传递安全、插件 SQL 命名空间与进程 / 队列并发可靠性、元数据 / 扫描 / 命名 / 播放容错、字幕路径边界与 API / 前端会话安全；保持 `solune_api = 1.0` / SDK `API_VERSION = "1.0"` 兼容性不变。

### 修复与增强

- **一键安装器路径与配置归属**：路径校验规范化末尾斜杠并拒绝 `.` / `..` / `//` 路径段、根目录、受保护系统目录（`/etc`、`/usr`、`/var`、`/home`、`/tmp`、`/opt` 等本身）、安装 / 数据 / 媒体目录互相重叠；systemd 模式额外禁止安装 / 数据目录包含空白，并把路径字符限制为 `A-Za-z0-9._/+@:~-`。所有配置文件通过 `mktemp` 临时文件 + `chmod`（`.env` / `app.env` 600，`compose.yaml` / unit 644）+ `mv -f` 原子写入并在 EXIT / INT / TERM 时清理临时文件；写入受管标记 `# Solune installer managed file (do not remove this marker)` 并兼容旧版（v0.1.14 及更早）标记；拒绝覆盖符号链接、目录与未受安装器管理的配置，`--uninstall` 同样拒绝未受管配置，未发现受管配置时幂等提示并成功返回。
- **安装器 Compose、环境变量与生命周期**：`compose.override.yaml`（或 `.yml`）现作为 `-f` 显式传给 `pull` / `up` / `logs` / `run` / `down`（此前仅写入注释说明并未真正传给 Compose），安装器仍永不创建或修改该文件；`SOLUNE_*` 环境变量拒绝换行符与结尾反斜杠，安装器自身变量不写入 `app.env`，自定义应用变量继续透传；新增 `SOLUNE_INSTALL_DIR` / `SOLUNE_DRY_RUN` / `SOLUNE_INSTALL_SCRIPT_URL`；Docker 官方固定标签重跑默认升级 `latest`，自定义 `--image` 地址保留，显式 `--version` 覆盖；`pacman` 安装使用 `pacman -Syu`；Docker / uv / Compose 官方脚本与二进制下载使用 HTTPS 限制与 `--tlsv1.2`，Compose 插件二进制原子下载并 `chmod +x`。
- **安装器管理员、systemd 与健康检查**：新增 CLI `solune create-admin --password-stdin`（与 `--password` 互斥、限制输入长度），安装器创建管理员改用 stdin 传递密码，不出现在命令行参数或日志；Docker 模式管理员创建移至容器健康检查之后；systemd 模式前置检查（`systemctl` 与 `/run/systemd/system`）在写入任何配置前执行，`systemd-run` 不可用或失败时回退 `runuser` 并从 `app.env` 读取 `SOLUNE_DB_URL` 导出；`/healthz` 等待在显式指定版本时校验 `version` 字段；卸载时显式 `--mode` 与已有模式不符改为警告并按现有模式处理，systemd 卸载先校验 unit 归属当前安装目录再移除并执行 `systemctl reset-failed`，保留其他目录的 unit。
- **插件运行时与内核并发**：`PluginDB` 拒绝括号内逗号多表列表（如 `FROM ({p}notes, users)`）与未带 `{p}` 前缀的 `CREATE INDEX` / `DROP INDEX` 索引名，`FROM ({p}notes)` 等合法括号引用继续放行；插件发现跳过 `.` 开头隐藏临时目录（如市场 staging）；`ProcessRpc.call` 先完成 JSON 序列化再登记 pending future（不可序列化参数不泄漏等待项），启动 `ping` 握手携带合并后的插件配置 `{"config": ...}`；`JobQueue` 在等待按类型并发信号量期间检查取消并直接结束任务，结果统一转换为有界 JSON 安全值、错误截断至 2000 字符；`PartyManager.disconnect_user` 关闭仅剩房主的空房间 socket，陈旧 WebSocket 的 `detach` 不再误移除成员；市场安装 / 更新重载失败时回滚旧版本目录并清理隐藏临时目录。
- **元数据、扫描与命名**：`MetadataService` 的 `search` / `fetch` 增加 30 秒超时；无新候选时保留既有待确认候选；`overview` 截断至 50,000 字符；`extra` 做 JSON 安全清洗（丢弃 `_` 前缀键、NaN/Inf→null、字符串 ≤2000、列表 / 对象 ≤100 项、嵌套深度 4）；`force=True` 时可覆盖已有 `age_rating`（仍尊重字段锁）；URL 抓取 User-Agent 升级为 `Solune/0.1.15`。扫描逐条捕获刮削异常不中断整批入库，并重试历史 `discovered` / `pending` 条目；刮削成功发布 `item.metadata.updated`；删除文件后相册 / 专辑 / 剧集计数按未缺失子文件去重重算，相册封面失效时自动回退到下一个可用文件；剧集库根直接作为剧集目录时的标题回退。命名归一化通过 OpenCC `t2s` 繁转简（`normalize_title` / 标题相似度对称），拼音索引保留英文词，`is_special_dir` 支持 `SP` / `特别篇` / `特別篇` / `番外篇` 等；`parser.zh` 电影年份规则支持全角括号前后缀；`probe` 按 EXIF Orientation 交换图片宽高。
- **播放、搜索、片头与弹幕**：显式转码档位受客户端 `maxHeight` 约束并决定是否强制缩放转码；显式降档在直链 / 重封装之前强制执行转码；`PCM_*` / `wav` 编解码归一到 `pcm`，WAV 音频容器可直链 / 重封装；`transcode.profile` 插件元数据校验归一化 `max_height` / `maxrate_kbps`（100–100000）/ `crf`（0–51）/ `preset` 字符白名单 / `audio_bitrate`。搜索 `LIKE` 兜底同时匹配 JSON 转义的 Unicode 别名（SQLite 与 PostgreSQL）；片头章节分类优先识别 `Ending Theme` / `ED` 等片尾关键词，特别篇不参与片头采样；弹幕颜色正确区分 `#RGB` 十六进制与十进制，异常提供方结果不再影响聚合，缓存淘汰在空快照时保护最后可用快照。
- **字幕、API 与认证安全**：外挂字幕统一通过 `resolve_external_subtitle_path` 只解析到媒体根目录、在线字幕缓存目录或远程存储缓存根内，拒绝 `..` 与符号链接逃逸；字幕接口与 ASS 响应统一 `Cache-Control: private, no-cache`；翻译缓存指纹包含源字幕文件指纹（`size` + 纳秒 mtime）并在源字幕更新后自动重译。`422 validation_error` 的 `details` 移除原始 `input` 与 `ctx`，避免登录 / 密码校验失败回显凭据；未捕获异常返回安全响应头与 `X-Request-Id`；`item_accessible` 在条目所属媒体库缺失时 fail-closed；修改密码、管理员重置密码、禁用 / 删除用户与 CLI `create-admin` 重置同步删除用户 API Key 并撤销刷新令牌 / 断开实时连接；最后管理员保护只统计未禁用管理员、组合更新 `role + disabled` 正确校验，并在 `admin_lock` 下串行执行用户更新 / 删除；`WsHub.ADMIN_EVENTS` 补齐 `library.scanned` 与 `item.imported`；HLS 清单 / 分片每次请求重新校验条目访问权限；片单位置取最大值 +1 修复位置回退；媒体库年份筛选支持 `year_from=0` 并校验区间；管理侧 `enrich` / `match` 提交后发布 `item.metadata.updated`；市场 API 将文件系统 `OSError` 包装为 502 / 422。
- **内置插件**：`storage.webdav` 对绝对 URL 与编码路径规范化并拒绝 `..` 路径段；`storage.smb` 关闭 `scandir` 迭代器并在 `download_remote` 校验 `remote_id` 为配置共享内的 UNC 路径；`notify.bark` / `notify.wecom` 严格校验响应 JSON 与业务错误码；`ai.openai` 分块上限从 120,000 降至 30,000 字符并修正 `merge_vtt_chunks` 首块为空时丢失 `WEBVTT` 头的问题；`AssistantService.interpret` 对插件全空解析结果回退本地启发式；`metadata.*` / `storage.cloud` / 字幕插件 User-Agent 版本同步为 `0.1.15`。
- **前端与发布校验**：用户侧与管理侧 `withBase` 对已带 `BASE_PATH` 前缀的路径幂等（插件 UI 子路径不再重复拼接）；管理侧刷新锁名统一为 `solune-auth-refresh` 与用户侧共享跨标签互斥；用户侧 Web API 对成功但非 JSON 的响应抛出 `ApiError`（`code: "invalid_response"`）；用户侧片单页在导入 / 新建 / 删除后忽略仍在途的初始列表响应，避免旧响应覆盖刚导入的片单（修复 E2E 暴露的加载 / 导入竞态）；`verify_release.py` 示例与当前版本同步为 `0.1.15`（73 个版本标记计数不变）。`deploy/install.sh` 帮助示例与版本校验示例更新为 `0.1.15`。

### 版本与质量

- **版本**：73 个源码版本标记、三份品牌 Logo 版本徽章、`uv.lock` 24 个 workspace 成员、`Cargo.lock` 的 `solune-desktop` 与三个 `package-lock.json` 统一升级为 `0.1.15`；Android `versionCode 16` / `versionName 0.1.15`，iOS `CURRENT_PROJECT_VERSION 16` / `MARKETING_VERSION 0.1.15`；`deploy/compose.yaml` 默认标签升级为 `0.1.15`。
- **测试**：`backend/tests/test_install_script.py` 扩展至 15 项（路径 / 系统目录 / 重叠 / systemd 字符校验、受管标记与旧版升级 / 未受管拒绝 / 模式冲突卸载、环境变量驱动与原子权限、官方镜像升级 / 自定义镜像保留、fake Docker 全流程校验 Compose override `-f` 与管理员 stdin、systemd 管理员 `systemd-run` / `runuser` + `SOLUNE_DB_URL` 回退）；新增 `backend/tests/test_v0115_kernel_plugin_improvements.py` 25 项内核 / 插件 / API 回归测试；完整后端 / 前端 / E2E / 系统测试与发布记录见 `docs/测试报告.md`。

[0.1.15]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.15

## [0.1.14] - 2026-12-25

一键在线安装脚本新增 PyPI / GitHub Release + systemd 裸机部署模式：一条命令自动装齐 ffmpeg、uv、Python 3.13、venv 与 systemd 服务，支持 PyPI 最新 / 固定版本、GitHub Release wheel（SHA-256 校验）与 PyPI 镜像源；保持 `solune_api = 1.0` / SDK `API_VERSION = "1.0"` 兼容性不变。

### 新增与增强

- **双模式一键安装**：`deploy/install.sh` 新增 `--mode systemd`（默认仍为 Docker），自动安装 ffmpeg / ffprobe、uv 管理的 Python 3.13（隔离在 `<安装目录>/python`）、虚拟环境 `<安装目录>/venv` 与 `solune` 包，创建系统用户 `solune`、数据目录（`<安装目录>/data`，solune 可写）与媒体目录（`<安装目录>/media`），写入 `/etc/systemd/system/solune.service`（`EnvironmentFile=<安装目录>/app.env`、`ExecStart=.../venv/bin/solune serve --host 0.0.0.0 --port <port> --data-dir <data>`、`Restart=on-failure`、`NoNewPrivileges=true`、`PrivateTmp=true`、`ProtectSystem=strict`、`ReadWritePaths=<data>`），执行 `daemon-reload` / `enable` / `restart` 并等待 `/healthz`。
- **PyPI / Release 来源**：`--source pypi`（默认）安装 PyPI 最新 `solune` 或 `--version` 指定版本（`solune==x.y.z`）；`--source release` 解析最新 GitHub Release 或 `--version` 指定版本，下载 `solune-<version>-py3-none-any.whl` 并用 `SHA256SUMS.txt` 校验后安装（依赖仍从 PyPI 解析）；`--index-url` / `SOLUNE_INDEX_URL` 支持 PyPI 镜像源（如清华源）。
- **生命周期与安全**：支持 `--mode docker|systemd`、`--source pypi|release`、`--index-url`、`--dir` / `--port` / `--version` / `--data-dir` / `--media-dir` / `--site-name` / `--reconfigure` / `--uninstall` / `--dry-run` 与对应 `SOLUNE_*` 环境变量；已有安装自动识别模式，跨模式切换需先卸载；systemd 模式端口限制 1024–65535（非 root 服务用户），安装目录与数据目录禁止空白字符（systemd 单元路径），校验版本号与索引 URL；`--dry-run` 生成 `solune.service` 预览；`--uninstall` 停止并禁用服务、移除 unit / venv / Python 运行时与安装器配置，保留数据与媒体目录；升级时停止服务、安装失败尝试恢复旧服务、保留 `app.env` 与数据 / 媒体；支持 `SOLUNE_ADMIN_USERNAME` + `SOLUNE_ADMIN_PASSWORD` 自动创建管理员（优先 `systemd-run` 加载 `app.env`，回退 `runuser`）；`verify_release.py` 安装脚本契约校验扩展 systemd 约束。
- **文档与测试**：README、`docs/部署指南.md` 新增 PyPI / GitHub Release + systemd 一键安装、参数、文件布局、升级 / 卸载与故障排查；新增 3 项安装器测试（systemd dry-run unit / config、输入校验与模式冲突、systemd uninstall）并扩展安全引导契约；CI 后端 Job 继续执行 `shellcheck deploy/install.sh`。

### 版本与质量

- **版本**：73 个源码版本标记、品牌 Logo 版本徽章与锁文件（`uv.lock` 24 个 workspace 成员、`Cargo.lock` 的 `solune-desktop`、三个 `package-lock.json`）统一更新为 `0.1.14`；Android `versionCode 15` / `versionName 0.1.14`，iOS `CURRENT_PROJECT_VERSION 15` / `MARKETING_VERSION 0.1.14`；`deploy/compose.yaml` 默认标签升级为 `0.1.14`。
- **测试**：`backend/tests/test_install_script.py` 增至 9 项；本地 `bash -n` / `shellcheck`、Docker 与 systemd 模拟全流程（含 PyPI 与 GitHub Release wheel、管理员创建、升级 / 卸载）验证通过；完整后端 / 前端 / E2E / 系统测试与发布验收记录见 `docs/测试报告.md`。

[0.1.14]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.14

## [0.1.13] - 2026-12-25

一键在线安装与部署体验版本：新增 Linux 服务器一键在线安装脚本，一条命令自动装齐 Docker Engine / Compose、官方镜像与持久化目录，无需用户额外手动安装 Docker、Python、ffmpeg 等运行时或依赖；保持 `solune_api = 1.0` / SDK `API_VERSION = "1.0"` 兼容性不变。

### 新增与增强

- **一键在线安装脚本**：新增 `deploy/install.sh`，支持 `curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash` 一行命令完成部署。自动检测并安装 Docker Engine（优先 `get.docker.com`，失败回退 apt / dnf / yum / pacman / zypper / apk 系统软件源）与 Docker Compose v2（系统包或官方 CLI 插件二进制），启动 Docker 服务；创建 `/opt/solune` 下的 `compose.yaml`、`.env`、`app.env`（600 权限）、`data/`（自动设为容器 UID 10001 可写）与 `media/`（只读挂载到 `/media`）；拉取内置 ffmpeg、双前端与 21 个官方插件的官方 GHCR 镜像，以非 root 用户启动并等待 `/healthz` 就绪，最后打印用户侧 / 管理后台地址、局域网 IP 与 UFW / firewalld 放行提示。
- **安装参数与生命周期**：支持 `--dir` / `--port` / `--version` / `--image` / `--data-dir` / `--media-dir` / `--site-name` / `--reconfigure` / `--uninstall` / `--dry-run` 与对应 `SOLUNE_*` 环境变量；首次安装可将任意 `SOLUNE_*` 应用配置写入 `app.env`，可选 `SOLUNE_ADMIN_USERNAME` + `SOLUNE_ADMIN_PASSWORD` 在启动前自动创建管理员（不写入 `app.env`）；再次执行同一条命令即可升级并保留数据、媒体与手工修改的 `app.env`，`--reconfigure` 按当前环境变量重新生成配置；`--uninstall` 停止并移除容器与安装器配置但保留数据与媒体目录；`--dry-run` 仅生成配置并显示操作，不安装 Docker / 不拉取镜像 / 不启动服务且非 root 可用。
- **输入校验与安全边界**：校验端口、安装 / 数据 / 媒体目录（绝对路径、非根目录、数据与媒体不能相同）、镜像地址、站点名称与等待秒数；`app.env` / `.env` 以 600 权限写入并拒绝换行注入；容器启用 `no-new-privileges`、日志轮转 3×10 MiB、`restart: unless-stopped`；安装器维护的 `compose.yaml` 不覆盖用户自行创建的 `compose.override.yaml`（可用于 GPU 设备或额外挂载）；卸载永不递归删除安装 / 数据 / 媒体目录。
- **文档与发布校验**：README「快速开始」「生产部署」与 `docs/部署指南.md` 新增一键在线安装章节、参数表、环境变量、升级 / 卸载 / 故障排查与手动 Docker Compose 备选路径；`scripts/verify_release.py` 新增安装脚本存在性、可执行权限、引导 / 安全 / 生命周期契约与禁止递归删除安装目录校验（不改变 73 个版本标记计数）；CI 后端 Job 增加 `shellcheck deploy/install.sh` 静态检查。

### 版本与质量

- **版本**：73 个源码版本标记、品牌 Logo 版本徽章与锁文件（`uv.lock` 24 个 workspace 成员、`Cargo.lock` 的 `solune-desktop`、三个 `package-lock.json`）统一更新为 `0.1.13`；Android `versionCode 14` / `versionName 0.1.13`，iOS `CURRENT_PROJECT_VERSION 14` / `MARKETING_VERSION 0.1.13`；`deploy/compose.yaml` 默认标签升级为 `0.1.13`。
- **测试**：新增 `backend/tests/test_install_script.py` 6 项安装器测试（帮助与可执行性、dry-run 配置生成、升级保留 / `--reconfigure`、输入校验、卸载保留数据与自定义目录、安全引导契约）；本地 `bash -n` / `shellcheck` 与模拟 Docker 全流程安装 / 卸载验证通过；完整后端 / 前端 / E2E / 系统测试与发布验收记录见 `docs/测试报告.md`。

[0.1.13]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.13

## [0.1.12] - 2026-12-25

桌面与移动客户端体验优化及缺陷修复版本：聚焦 Tauri 桌面壳下载/窗口状态/缩放全屏、Capacitor 移动壳文件保存与桥接安全边界、原生设置页地址校验与离线提示、PWA 子路径资源与更新提醒、短视频媒体会话与移动端安全区；保持 `solune_api = 1.0` / SDK `API_VERSION = "1.0"` 兼容性不变。

### 修复与增强

- **Tauri 桌面壳**：注册 `on_download` 下载处理器，修复无下载委托时 macOS / Linux WebView 中「下载海报 / 导出片单」无法可靠落盘的问题，并为缺失或非绝对目标路径回退到系统下载目录与创建父目录；新增窗口尺寸 / 最大化状态持久化（`window-state.txt`，写入非法或非有限值时安全限制到最小/最大边界）并在关闭隐藏到托盘与退出时保存；应用菜单新增「切换全屏」（F11 / macOS `Ctrl+Cmd+F`）、放大 / 缩小 / 重置缩放（`Cmd/Ctrl+=` / `-` / `0`）并同步 WebView 缩放级别；Rust 单测增至 11 项。
- **Android 移动壳**：文件保存改用 `ACTION_CREATE_DOCUMENT` + `StartActivityForResult` 并透传校验后的 MIME 类型（`DownloadPolicy.sanitizeMimeType`），数据先暂存到缓存文件，配置变更 / Activity 重建后仍可完成保存；增加 `AtomicBoolean saveBusy` 单次保存锁，并发或非法请求返回 `false` 让 Web 端回退；`openExternal` / `saveFile` 在桥线程同步校验当前页面是否位于已配置服务器或本地壳，并拒绝越界路径；`ServerUrlPolicy.isConfiguredServerPage` 收紧为同时校验 origin 与子路径（`/solune` 不再信任 `/` 或 `/other`）；JVM 单测增至 11 项。
- **iOS 与原生壳设置页**：`SoluneFilePlugin` 的 `{saved:false}` 取消结果在 `saveBlob` 中识别为 `cancelled`，海报下载与片单导出显示「已取消保存」而不再误报成功或重复触发下载；`openServerSettings` 仅信任 `capacitor://` 本地壳地址，避免异常桥接把设置页导航到远程服务器；共用 `native/shell` 拒绝含空格、查询参数（`?`）或片段（`#`）的服务器地址，与 Android/iOS 策略保持一致；设备离线时 `/healthz` 探测返回明确的离线提示。
- **PWA 子路径与更新提示**：用户侧 `index.html` 的 favicon、Apple Touch Icon 与 manifest 改用 `%BASE_URL%` 相对注入，修复 `SOLUNE_BASE_PATH` 子路径部署时这些资源请求落到站点根路径 404 的问题；新增 `lib/pwa.ts` 监听 Service Worker `updatefound` / `statechange`，已受控页面发现新版本安装完成后弹出「发现新版本，刷新页面即可更新」提示，并在卸载时清理监听。
- **移动端 Web 体验**：短视频接入 Media Session（标题 / 作者 / 封面元数据、播放状态与进度、播放 / 暂停 / 停止 / 上一首 / 下一首 / 跳转 / 快进快退动作），切条与卸载时释放处理器并清除元数据；短视频舞台启用 `touch-action: none` 避免触摸滑动触发页面手势；App 侧边栏 / 顶栏、登录页与短视频页补齐顶部 / 底部安全区（刘海、状态栏、Home Indicator）并调整移动端短视频高度计算；图片灯箱关闭时恢复原有 `body` 溢出状态。
- **客户端信息与下载安全**：用户侧 `native.ts` 新增 `nativeClientVersion` / `isStandaloneDisplay` / `nativeClientInfo`，设置页原生客户端卡片展示运行平台、客户端版本与连接地址（Android / iOS / 桌面 / 网页 PWA）；下载文件名清洗补充 Windows 保留设备名（`CON` / `PRN` / `AUX` / `NUL` / `COM1-9` / `LPT1-9`）前缀保护。
- **发布校验与测试**：`verify_release.py` 新增原生客户端检查（`%BASE_URL%` PWA 资源引用、Tauri 默认 capability 仅 `core:default` 且不向远程 origin 授权、CSP 限制、iOS 后台音频 / 加密合规声明、Web manifest 有效性，不改变 73 个版本标记计数）；新增 `backend/tests/test_v0112_client_improvements.py` 与前端 `pwa` / 原生桥 / 设置页 / 短视频 / 保存取消回归用例，并更新原生壳 E2E 覆盖查询串拒绝与离线探测。

### 版本与质量

- **版本**：73 个源码版本标记、品牌 Logo 版本徽章与锁文件（`uv.lock` 24 个 workspace 成员、`Cargo.lock` 的 `solune-desktop`、三个 `package-lock.json`）统一更新为 `0.1.12`；Android `versionCode 13` / `versionName 0.1.12`，iOS `CURRENT_PROJECT_VERSION 13` / `MARKETING_VERSION 0.1.12`；`verify_release.py` 继续以 73 个版本标记计数并加强原生客户端校验。
- **测试**：后端新增 `backend/tests/test_v0112_client_improvements.py` 7 项回归测试；前端 Vitest、Playwright E2E / 视觉基线、真实服务器系统测试、单包 `solune` 分发与发布验收记录见 `docs/测试报告.md`。

[0.1.12]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.12

## [0.1.11] - 2026-12-25

管理侧与用户侧体验优化及缺陷修复版本：聚焦管理后台输入/会话/并发可靠性、用户侧登录自助注册与播放器/弹幕/一起看状态机、媒体缓存与内置插件容错，以及发布校验补强；保持 `solune_api = 1.0` / SDK `API_VERSION = "1.0"` 兼容性不变。

### 修复与增强

- **认证、权限与会话**：`PATCH /auth/me` 及管理侧更新用户统一校验偏好字段（`theme` / `language` / `parentalMaxAge` / `autoplayNext` / `tvMode` / `onboardingDone`，拒绝未知键、类型错误与越界值）；管理员重置密码、禁用账号、角色变更（含降级）与删除用户时关闭其全部 WebSocket 与一起看连接，禁用/重置同时停止活跃播放会话；修改密码后同步断开实时连接；删除管理员前保留最后一个管理员保护；创建用户与初始化/注册共享 `setup_lock` 串行化同名竞态；一起看新增按用户断开并提升房主。
- **管理侧 API 与数据一致性**：服务端媒体库/存储名称空白返回 422 `invalid_name`，禁止停用内置 `local` 存储（422 `local_storage_protected`）；媒体库 `allowedUserIds` 校验用户存在性；更新媒体库时已有路径在存储停用后仍可保留/移除，新增/替换路径继续校验存储启用与远程存在性；媒体库 `fileCount` 排除软删除条目；`/admin/items` 新增 `kind` 过滤，条目更新限制文本/列表长度并校验 `locked` 字段白名单（422 `invalid_locked`）；`/admin/overview` 新增 `stats.activeJobs` 与 `activeSessionsTotal`；`/admin/audit-logs` 新增 `action` / `actor_id` 过滤并批量加载操作者；插件启停/重启/配置补获 `KeyError` 返回 404。
- **实时事件与片单并发**：`WsHub` 仅向管理员连接投递管理事件，定向用户事件不再泄漏给匿名连接，事件广播改为并发发送；片单条目与协作者改用方言原子 upsert，重复协作者幂等，禁用用户不能成为协作者；社区跳过标记建议仅保留 `0 <= start < end` 的有效中位数结果。
- **搜索、播放与媒体安全**：`/search/assistant` 返回真实 `total` 与 `hasMore`，支持仅含类型/年份字段的插件解析结果；播放转码会话启动异常转换为 503 `transcode_failed`；HLS 端点校验播放会话所属用户仍存在且未禁用；元数据管线校验年份 1800–2200、首映年份回填范围与时长上限（7 天），清洗布尔/非有限评分；弹幕颜色支持 `#RGB` 短十六进制。
- **用户侧与音乐播放器**：音乐播放器支持 HLS 转码/重封装音轨（`hls.js` 绑定音频元素，失败回退与关闭/切歌清理），播放器暂停时不再持续上报进度、`finished` 在重播/回拖后复位并取消自动下一集定时器，横竖屏菜单/弹幕/投屏打开时保持控件可见；一起看连接超时/失败关闭残留 socket 与半加入状态，邀请面板/片单切换保持集合索引并先销毁旧播放器再等待片单；弹幕切换条目使过期响应失效，加载失败清空渲染器与画布；管理员修复 Artplayer 内部层级压住自定义浮层问题并让播放器语言跟随界面；Web 登录页在 `allowRegistration=true` 时支持自助注册；媒体会话卸载仅清理自己安装的 handler；弹幕短 `#RGB` 颜色解析与短视频错误/按住方向键防重复；用户侧补齐媒体类型/“期”英文词条与音乐收藏方形海报比例；播放器时间同步兼容缺失 `at`。
- **管理侧前端**：登录状态检查失败提供重试；管理 API 在刷新令牌瞬时失败（网络/5xx/429）时保留会话，401 重试仍失败与 403 `forbidden` 则清理会话，非 JSON 200 响应返回 `invalid_response`；任务中心卸载后停止轮询、总览/侧栏使用新统计字段并暂停隐藏页轮询、插件中心初始失败不渲染空内容/刷新失败保留卡片/并发保护、插件市场刷新防乱序并用明确的内置更新提示、待确认列表操作后保留已加载分页并防并发、存储编辑保留未知配置字段与 `timeout_seconds`/云盘默认值并隐藏内置停用按钮、复制失败时清理临时 textarea；媒体库/内容页刷新与筛选行为保持一致。
- **存储 SDK 与内置插件**：远程缓存下载校验非空与字节数、跳过越界缓存路径并回收坏临时文件；SMB 正确透传 `port` 给 `scandir`/`open_file`；TMDB 支持剧集 `keywords.results`、电影 `append_to_response` 增加 `release_dates` 并按地区优先映射 release_dates 分级；NFO 文件查找大小写不敏感并容错裸 `&`/控制字符；弹弹play 修复短色值、丢弃畸形 `p` 行、位置兜底限制最佳匹配组，HTTP 401/403/429/5xx、网络异常与无效 JSON 抛出 `RuntimeError` 以保留 last-known-good 快照；OpenSubtitles 支持可选用户名/密码登录 JWT 缓存，下载 401 时重登并重试一次。
- **发布与测试工程**：`verify_release.py` 修复同文件多个 UA 版本只保留最后一个的问题、校验缺失 `deploy/compose.yaml` 与 Capacitor Android/iOS 双平台 UA；`system_test.py` 与 E2E 启动脚本清理继承的 `SOLUNE_*` 环境变量避免外部配置污染；新增 `backend/tests/test_v0111_interface_improvements.py` 以及前端 Vitest 回归用例；`deploy/compose.yaml` 默认标签升级为 `0.1.11`。

### 版本与质量

- **版本**：73 个源码版本标记、品牌 Logo 版本徽章与锁文件（`uv.lock` 24 个 workspace 成员、`Cargo.lock` 的 `solune-desktop`、三个 `package-lock.json`）统一更新为 `0.1.11`；Android `versionCode 12` / `versionName 0.1.11`，iOS `CURRENT_PROJECT_VERSION 12` / `MARKETING_VERSION 0.1.11`；`verify_release.py` 继续以 73 个版本标记计数并加强 Capacitor 双平台 UA / `deploy/compose.yaml` 校验。
- **测试**：后端新增 `backend/tests/test_v0111_interface_improvements.py` 17 项回归测试；前端 Vitest、Playwright E2E / 视觉基线、真实服务器系统测试、单包 `solune` 分发与发布验收记录见 `docs/测试报告.md`。

[0.1.11]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.11

## [0.1.10] - 2026-12-25

内核与内置插件核心功能增强与缺陷修复版本：聚焦插件 SQL 命名空间守卫与进程 RPC / 任务队列 / 播放进度并发可靠性、实时通道账号状态校验、音乐标签与合辑 / 多碟整理、字幕编码 / 语言与元数据边界容错、内置插件分页与畸形响应处理；新增可选自助注册 API，保持 `solune_api = 1.0` 兼容性不变。

### 修复与增强

- **插件运行时与内核安全**：`PluginDB` 拒绝 SQLite DQS 单引号字符串作为表名（覆盖 FROM / JOIN / INTO / UPDATE / REFERENCES / CREATE INDEX / 逗号连接与括号），彻底堵住命名空间绕过；`ProcessRpc.call` 在写入 stdin / 等待 `drain()` 阶段被取消时也清理 pending future，并将显式 `error` 载荷（含空串 / 0）按错误处理；`JobQueue` worker 捕获最终状态持久化异常不再整条 worker 退出，`retry` 与领取 / 取消共用 `_claim_lock`，`recover` 清理取消标记；`EventBus` 队列溢出丢弃关闭哨兵时记录真实事件；`StorageManager.path_for` 捕获后端构造 / 解析异常并返回不可用占位路径，拒绝声明式字典后端充当存储实现；`ImageService` 校验图片哈希键（防路径穿越）、原子写入源标记并在写入失败时清理临时文件；`WsHub` 票据上限 1024、按用户关闭全部实时连接并失效未用票据（禁用 / 删除 / 角色变更 / 重置密码时同步踢下线），WebSocket 连接时重新读取账号启用状态与当前角色；`solune create-admin` 校验用户名 3–32 位与密码 8–128 位，重置已有账号时撤销全部旧刷新令牌。
- **认证与 API**：新增可选自助注册 `POST /api/v1/auth/register`（需 `SOLUNE_ALLOW_REGISTRATION=true`，不能绕过 `/auth/setup` 初始化顺序，创建普通用户、写审计日志并签发会话；未开放返回 403 `registration_disabled`，用户名冲突 409）；追更订阅仅允许剧集类顶层条目（否则 422 `not_a_series`）；收藏 / 追更 / 跳过标记改用方言原生原子 upsert（`DO NOTHING` / `DO UPDATE`），并发重复写入不再唯一约束冲突；播放进度 `PlaybackState` 改为方言原子 upsert，并发首次进度写入不再主键冲突且 `finished` 仅在 false→true 转换时 `playCount` 递增一次；社区跳过标记聚合排除已禁用账号并校验缓存探测值。
- **扫描、音乐与字幕**：`read_audio_tags` 支持 MP4 / M4A 原子标签（`©nam` / `©ART` / `aART` / `©alb` / `trkn` / `disk` / `©day`）与 Vorbis 大写键，并从 tuple 曲目 / 碟号安全提取数字；音乐合辑在无 `album_artist` 标签时用 `Artist/Album` 目录的歌手目录归组，避免不同曲目歌手被拆成多张专辑；专辑 / 相册扫描结束同步 `extra.trackCount` / `extra.photoCount`（兼容旧 `photo_count` / `track_count` 序列化）；剧集同名年份匹配优先精确年份再回退无年份条目；外挂字幕匹配大小写不敏感并刷新已有字幕轨语言 / 格式 / 编解码；`decode_subtitle_bytes` 在 GB18030 与 Big5 同时可解时按文本合理性评分避免 Big5 乱码；`normalize_date` 校验真实日历日期，`chinese_to_int` 仅接受十进制数字。
- **播放、元数据与辅助服务**：`intro_detect` 支持 `OP1` / `ED2` / `NCOP` / `NCED` 章节标题并在未知时长时跳过尾段抽帧，避免把头段误判为片尾；`AssistantService.local_interpret` 清理年份区间（`2020-2022` / `2020 2022` 年）与英文类型 / 填充词，纯年份类型查询不再把原句污染为关键词；元数据管线统一截断标题 / 原名 / 外部 ID / 流派标签与制片国家、强制字符串与类型白名单、过滤非有限评分与畸形演职员、非词典类型安全跳过，未识别数值不覆盖已有标签；海报评分归一化到有限 0–10 并忽略 NaN/Inf；投屏 DIDL `protocolInfo` MIME 属性转义；`probe` 容忍畸形 ffprobe streams / format / tags 与异常数值，子进程超时统一回收。
- **内置插件**：`storage.cloud` 阿里云盘分页游标重复显式报错，115 重复页安全终止兼容不分页服务端，115 / 夸克跳过缺失目录 ID；`danmaku.dandanplay` 支持 `#RGB` 短十六进制颜色且不误改十进制颜色；`metadata.tmdb` 对畸形演职员 / 季 / 关键词 / 网络 / 语言 / 外部 ID / content_ratings 与 NaN/Inf 数值全面容错；`metadata.bangumi` / `metadata.douban` / `metadata.nfo` 校验年份 1800–2200，Bangumi 评分限有限 0–10，豆瓣补全协议相对海报地址；`api.playback` 进度锁 / 计数与 `party.sync` 补齐 `itemId`。

### 版本与质量

- **版本**：73 个源码版本标记、品牌 Logo 版本徽章与锁文件（`uv.lock` 24 个 workspace 成员、`Cargo.lock` 的 `solune-desktop`、三个 `package-lock.json`）统一更新为 `0.1.10`；Android `versionCode 11` / `versionName 0.1.10`，iOS `CURRENT_PROJECT_VERSION 11` / `MARKETING_VERSION 0.1.10`；`verify_release.py` 新增品牌 Logo / 锁文件一致性校验（不改变 73 个源码标记计数）。
- **测试**：后端新增 `backend/tests/test_v0110_kernel_plugin_improvements.py` 24 项回归测试（总 281 项，覆盖率见 `docs/测试报告.md`）；前端 608 项 Vitest、71 项 Playwright E2E 与 42 张视觉基线、7 项 Rust 单测、9 项 Android JVM 单测、真实服务器系统测试与单包 `solune` sdist/wheel 验收记录见 `docs/测试报告.md`。

[0.1.10]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.10

## [0.1.9] - 2026-12-25

内核与内置插件核心功能增强与缺陷修复版本：聚焦插件生命周期与运行时安全边界、后台任务队列竞态、媒体扫描多碟音乐与异常目录保护、播放决策/转码宽高适配、元数据/字幕/弹幕插件容错与凭据持久化；保持 `solune_api = 1.0` 兼容性不变。

### 修复与增强

- **插件运行时与生命周期**：插件启动/停止/启停/重启/配置更新/重载/卸载统一由生命周期锁串行，避免并发管理操作互相踩踏；`enable`、`restart`、`reload` 与启动阶段统一校验 `solune_api` 兼容性，修复禁用插件启用后绕过内核 API 校验的问题；`disable` 清除数据库/状态中的过期错误，`reload` 按依赖拓扑顺序重启已启用且处于错误态的插件并清理陈旧错误；插件卸载/重启时同步失效并关闭其创建的远程存储后端缓存（`StorageManager.invalidate_plugin`），清理状态中残留的插件上下文；重载后未变更的内置运行实例保持原对象。
- **内核安全与并发**：`GuardedHttp` 重定向时丢弃原请求查询参数并在跨主机跳转时继续剥离凭据头，避免 API Key 等通过重定向泄漏；`TaskRegistry` 拒绝插件注册/覆盖其他插件或内核拥有的任务类型；`JobQueue.cancel` 与任务领取串行化，消除取消处于待领取/运行边界时数据库状态与真实运行结果不一致的竞态，并为待取消任务补写「已取消」消息；`ProcessRpc.call` 在调用方取消时清理 pending future；`EventBus` 队列丢弃日志记录真实的被丢弃事件。
- **缓存与数据库**：`PluginKV.set` 与 `MetadataService.cache_set` 改用方言原生 `ON CONFLICT DO UPDATE` 原子 upsert（SQLite/PostgreSQL），并发写入同一缓存键不再触发唯一约束错误或丢失更新。
- **扫描与音乐/字幕**：音乐扫描支持从 `Disc N` / `CD N` / `第 N 碟` 目录名称推断碟号（标签优先），同名曲目按标题 + 碟号 + 曲目号匹配，修复多碟专辑重复曲名被错误合并；字幕语言识别改用词边界匹配，避免 `machine` / `scene` 等普通单词误判为中文语言而新增裸 `zh` 识别；`LocalStorageBackend` 记录目录遍历/文件 stat 失败，扫描器遇到不完整本地枚举时保留既有文件记录，不再误标缺失。
- **播放与转码**：`decide_playback` 将分辨率限制判定置于容器/音频 remux 之前，避免需要缩放的视频被 remux 直拷绕过客户端宽高限制；自动档位选择同时考虑客户端 `maxWidth`，`build_ffmpeg_args` 按源宽高与客户端宽高上限计算等比偶数缩放尺寸（含 VAAPI 滤镜链），修复只按高度缩放导致输出宽度仍超限的问题；非法/零/负 `maxWidth` / `maxHeight` 归一化；Range 请求 `bytes=-` 返回 416。
- **媒体缓存与字幕**：图片相册缩略图缓存键改用 `mtime_ns + 文件大小`，修复同一秒内修改图片仍返回旧缩略图；内封字幕提取缓存键改用文件大小 + 微秒级 mtime，并忽略空缓存文件重新提取；在线字幕缓存文件名加入哈希后缀，修复超长 provider/resultId 截断导致的不同字幕互相覆盖；ASS 时间解析拒绝 NaN/Inf 与异常超大时间，SRT→ASS 标题清洗换行，避免畸形字幕中断转换或注入 ASS 头。
- **元数据与助手**：元数据数值解析拒绝 NaN/Inf/布尔与溢出值；`apply_result` 尊重 `locked` 的年份字段（含首映日期回填年份）并限制远端图片大小/协议/重定向次数；助手服务对插件返回的关键词/类型/标签/年份/说明归一化限长，修复异常字段导致检索查询异常；本地自然语言年份区间排序（倒序年份输入不再收窄为空区间）。
- **一起看与账号**：一起看成员支持同账号多标签页/多设备 WebSocket，关闭单个连接不会误移除仍有存活连接的成员或房主，全部连接关闭后才移除成员并按最早加入的在线成员晋升房主；管理侧禁用用户时同步撤销其全部刷新令牌，重新启用后旧会话不会复活。
- **内置插件**：NFO / WebDAV / 投屏设备描述 XML 解析在全文范围拒绝 `DOCTYPE` / `ENTITY`（不再只检查前 8 KiB），NFO 嵌套评分跳过非法值并选择首个有效评分；Bangumi 分集分页后续页网络/解析失败时保留已获取分集，并缓存 7 天主题详情；弹弹play 颜色/模式/时间解析容忍 Inf/NaN/溢出，避免单条畸形弹幕清空全部结果；伪射手搜索结果携带语言/发布名到下载 payload；AI 插件 JSON 提取支持正文包裹与多个对象片段并过滤畸形关键词/类型/标签；TMDB logo 评分容忍非有限数值；阿里云盘保存轮换后的 refresh_token（按初始凭据摘要隔离、0600 权限、原子写入）并在进程重启后恢复，刷新令牌加线程锁避免并发重复刷新。

### 版本与质量

- **版本**：所有 73 个版本标记更新为 `0.1.9`；Android `versionCode 10` / `versionName 0.1.9`，iOS `CURRENT_PROJECT_VERSION 10` / `MARKETING_VERSION 0.1.9`；Service Worker 缓存、原生壳版本、品牌 Logo 版本文案与各锁文件同步。
- **测试**：后端 257 项 pytest（新增 `backend/tests/test_v019_kernel_plugin_improvements.py` 22 项）；前端 Vitest 608 项（Web 429 / Admin 179）；71 项 Playwright E2E 与 42 张视觉基线、7 项 Rust 单测、9 项 Android JVM 单测、真实服务器系统测试、单包 `solune` sdist/wheel 与干净环境 wheel 冒烟；完整测试与发布记录见 `docs/测试报告.md`。

[0.1.9]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.9

## [0.1.8] - 2026-12-25

管理侧与用户侧体验优化与缺陷修复版本：聚焦搜索/首页访问控制一致性、播放器与弹幕/一起看可靠性、管理后台错误恢复与登录会话稳定性，以及认证边界与播放/HLS 就绪判定加固；保持 `solune_api = 1.0` 兼容性不变。

### 修复与增强

- **用户侧搜索与首页**：`/search` 与 `/search/suggest` 在应用媒体库可见性/家长分级过滤时按需扩大候选窗口，隐藏条目不再挤占可见结果名额；`/search` 返回 `hasMore` 并支持跨隐藏前缀分页，`/search/assistant` 在检索阶段应用 AI 解析出的类型/类型标签/年份过滤；`SearchView` 使用后端 `hasMore` 判断加载更多；全局搜索面板切换关键词时立即清除旧联想结果并拒绝过期响应与 loading 竞态；`/me/home` 的继续观看与收藏在访问过滤前不再截断原始候选，确保受限用户仍能获得可见配额。
- **播放器与一起看**：视频开始播放时暂停后台音乐，避免音乐与视频同时出声；媒体会话动作处理器支持叠加与恢复，离开视频后音乐锁屏/硬件媒体键重新生效；播放器详情请求失败时回收已创建的转码会话；切换画质时续播位置绑定条目，失败或跨条目不会错误恢复；一起看加入失败/抛出异常只提示错误，不再覆盖正常播放画面；视频元素或 HLS 致命错误展示可重试错误界面；弹幕提供方全部故障时不再缓存空结果，保留最近可用快照并在播放器弹幕菜单提供「重新加载弹幕」；短视频支持媒体错误重试遮罩并同样暂停背景音乐。
- **管理后台**：登录 bootstrap 在断网/5xx 瞬时失败时保留 token 并在恢复在线后自动重试并恢复管理员会话；管理侧刷新令牌使用 Web Locks 跨标签页串行并在其他标签已轮换令牌时复用，避免并发刷新互相登出；插件中心提供初始加载错误面板与重试、刷新失败保留旧卡片并显示警告，插件开关/重启请求防并发；存储、媒体库与任务中心刷新/静默轮询失败保留已有数据并显示重试提示；任务中心、媒体库、存储、总览与内容管理增加请求序号防止过期响应覆盖新结果；插件市场写操作全局防并发并禁用其他卡片操作；管理侧登录忽略重复提交并监听会话恢复事件跳转总览。
- **认证与核安全边界**：登录请求限制用户名/密码/设备名长度，修改密码当前密码限制长度；登录失败跟踪表默认 512 个 key 上限清理过期项并按最近时间保留，避免随机用户名耗尽内存且仍正确触发 429；删除用户时同步清理所有媒体库白名单 JSON 中的该用户 ID；插件市场安装/更新/卸载增加进程内互斥锁避免管理侧并发写坏插件目录；`decide_playback` 同时校验客户端 `maxWidth` 与 `maxHeight` 并在超限时转码；HLS 转码启动在 ffmpeg 提前退出但未生成有效分片时不再误判就绪，确保硬件编码失败可回退软件编码。
- **设置与基础状态**：设置页 API 密钥加载失败显示错误与重试，不再误显示「还没有创建任何 API 密钥」；用户侧库列表 store 合并并发加载并忽略 reset 后的过期响应；新增播放器/设置/管理侧提示文案的英文词条。

### 版本与质量

- **版本**：所有 73 个版本标记更新为 `0.1.8`；Android `versionCode 9` / `versionName 0.1.8`，iOS `CURRENT_PROJECT_VERSION 9` / `MARKETING_VERSION 0.1.8`；Service Worker 缓存、原生壳版本、品牌 Logo 版本文案与各锁文件同步。
- **测试**：后端 235 项 pytest（新增 `backend/tests/test_v018_interface_improvements.py` 8 项）；前端 Vitest 608 项（Web 429 / Admin 179）；71 项 Playwright E2E 与 42 张视觉基线、7 项 Rust 单测、9 项 Android JVM 单测、真实服务器系统测试、单包 `solune` sdist/wheel 与干净环境 wheel 冒烟；完整测试与发布记录见 `docs/测试报告.md`。

[0.1.8]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.8

## [0.1.7] - 2026-12-25

内核与内置插件核心功能增强与缺陷修复版本：聚焦访问控制与播放决策一致性、媒体扫描与音乐多碟整理、元数据多源回退、字幕翻译缓存、任务/事件/投屏容错与插件运行时安全边界；保持 `solune_api = 1.0` 兼容性不变。

### 修复与增强

- **访问控制、播放与片单权限**：家长分级继承改为遍历完整祖先链（`parent_id` 与 `series_id` 同时展开），分集同时继承季与剧集分级、曲目与图片继承父级专辑，修复仅设置季分级时可从分集绕过限制的问题；播放决策、继续/下一集与曲目选择在家长分级生效时过滤不可见子项，整季受分级限制时自动选择可见分集而不再返回 404 或把下一项指向被遮挡分集；片单协作者不可再修改公开/分享状态（仅创建者可切换，`PATCH isPublic` 返回 403）；字幕接口先校验条目访问权限再返回位图字幕 `422 subtitle_unsupported`，避免向无权用户泄露字幕格式；`Secure` Cookie 正确识别多值 `X-Forwarded-Proto`；个人 API Key 拒绝纯空白名称；`SOLUNE_BASE_PATH` 限制安全字符并拒绝 `..` 与 `//`。
- **扫描与音乐媒体库**：变更文件刷新成功后同步图片条目 `extra.width/height` 及未被元数据覆盖的条目时长；音乐标签新增 `album_artist`（`TPE2`/`aART`/`albumartist`）与碟号（`TPOS`）读取，多碟专辑按碟号排序并保留 `Disc N`/`CD N`/`第 N 碟` 目录剥离与无标签时的歌手/专辑目录推断；同名不同年份剧集区分处理，不再把翻拍版本合并到同一剧集；事件总线并发分发同事件订阅者，慢通知渠道不再阻塞其他处理器；一起看广播并发发送给各成员并安全回收失败连接。
- **任务、片头探测与投屏容错**：运行中取消即使处理器忽略检查点并正常返回也会判定为 `cancelled`；手动重试清理旧 `result`、错误与时间戳；自动片头探测单飞锁在异常路径同样清理；SSDP 发现遇到 socket/网络异常返回空设备列表而非 500；`GuardedHttp` 跨主机重定向除剥离敏感响应头外同时移除 `auth`/`cookies` 凭据参数。
- **搜索、元数据与字幕缓存**：ASCII 多词查询的 `LIKE` 兜底使用规范化原始查询（保留停用词与空格），同时保留紧凑形式回退；元数据刮削在某来源命中高置信候选但 `fetch` 失败时继续尝试该来源其余候选与更低优先级来源；评分优先级纳入 `nfo`；空演职员结果不再清空既有演职员；已有剧集的剧照仅在强制刷新时重新下载；TMDB 详情与季接口结果按地址/语言/条目缓存 7 天并去除配置首尾空白；Bangumi 单页 JSON 损坏时保留已取分集；NFO 解析 `<thumb>` 作为海报回退并支持分集 NFO `<thumb>` 作为剧集剧照；在线字幕翻译缓存按源字幕大小/mtime 指纹隔离，字幕内容更新后自动失效并清理旧缓存。
- **插件运行时与内置插件**：`PluginDB` 拒绝跨命名空间 `REFERENCES` 外键并支持 `UPDATE OR REPLACE/IGNORE` 合法语法；`PluginKV` 读取过期项时删除陈旧数据库行；`PluginRuntime.start_all` 对导入/清单损坏的内置插件直接标记 `error` 并保留原因，不再静默显示为停用；进程外插件超长 stderr 行不再中断日志转发；伪射手（Assrt）在缺少 payload 时解析 `id:index` 选择多文件字幕包中的对应文件，仍优先按文件名匹配；AI 自然语言解析结果去重并限制 `explanation` 长度；弹弹play / 豆瓣 / Bangumi / OpenSubtitles / 伪射手 / AI / 通知与远程存储插件的地址、Token、凭据等配置统一去除首尾空白。

### 版本与质量

- **版本**：所有 73 个版本标记更新为 `0.1.7`；Android `versionCode 8` / `versionName 0.1.7`，iOS `CURRENT_PROJECT_VERSION 8` / `MARKETING_VERSION 0.1.7`；Service Worker 缓存、原生壳版本、品牌 Logo 版本文案与各锁文件同步。
- **测试**：后端 227 项 pytest（新增 `backend/tests/test_v017_kernel_plugin_improvements.py` 19 项，覆盖率见 `docs/测试报告.md`）；前端 Vitest 592 项（Web 420 / Admin 172）；Playwright E2E 与视觉基线、7 项 Rust 单测、9 项 Android JVM 单测、真实服务器系统测试、单包 `solune` sdist/wheel 与干净环境 wheel 冒烟；完整测试与发布记录见 `docs/测试报告.md`。

[0.1.7]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.7

## [0.1.6] - 2026-12-24

内核与内置插件核心功能优化与缺陷修复版本：聚焦媒体扫描/元数据/播放/任务/认证与插件运行时可靠性，修复弹弹play 认证与弹幕解析、NFO/TMDB/豆瓣/解析规则/远程存储/字幕等内置插件的真实可用性问题；保持 `solune_api = 1.0` 兼容性不变。

### 修复与增强

- **访问控制与隐私**：家长分级现在继承剧集/父级条目的最高分级，修复通过分集、季、曲目、图片详情或公开片单分享绕过剧集年龄限制的问题；片单关闭公开时同步撤销既有分享链接；片单/历史/播放/字幕/弹幕/投屏/跳过标记等接口统一使用继承后的有效分级。
- **扫描与媒体库一致性**：`full=true` 全量扫描真正强制重新探测全部文件；变更文件刷新失败时不再提前写入新大小/时间戳导致永久跳过重试，指纹读取瞬时失败不再误标缺失；新增/删除/移动文件时同步外挂字幕轨道；支持「分类/剧名/Season 1」嵌套目录与裸 `S01E01`/`02` 文件名；将持续失败的远程文件下载标记为不完整枚举，扫描器不再误标缺失，并对 WebDAV/SMB/云盘遍历与分页上限显式报错；管理侧拒绝停用存储的新路径、相互包含/重复的媒体库路径与空路径列表。
- **播放与字幕**：音频直放仅在音频编码受支持时判定，修复容器受支持但 ALAC/AC3/DTS 等编码不兼容被误判直放；ffprobe 失败时保守按视频处理而非生成无声 HLS；转码创建在取消/DB 异常时清理进程、槽位与临时目录；探测/截帧/字幕提取/硬件探测/编码器自检在取消或超时时统一回收子进程；字幕解码按 BOM 正确识别 UTF-16/UTF-32 与 CJK 编码；在线字幕重复下载同一来源时复用已有轨道；外挂字幕与在线字幕生命周期分离，不误删在线字幕。
- **任务队列与元数据**：任务领取改为 SQL 过滤 `run_after`/优先级并限制单行、支持 `TaskSpec.max_concurrent` 类型级并发上限、`dedupe` 并发提交串行化、运行中取消优先于自动重试；元数据评分过滤非有限值并限制 0–10 与分级 0–21；演员头像下载/导入移至写事务之前并限制并发，避免慢网络长期占用 SQLite 写锁；NFO 查询分集文件上限提升至 300；Mongo/Postgres 迁移 URL 转义百分号编码密码。
- **插件运行时与安全**：`PluginDB` 改用词法分析校验 SQL，正确处理字符串/注释中的关键字与分号，拒绝 `FROM (users)` 等括号表引用绕过与 `ALTER TABLE ... RENAME TO` 跨命名空间改名，插件表前缀加入哈希避免 `.`/`-`/`_` 映射碰撞；`GuardedHttp` 跨主机重定向对 `dict`/列表/`httpx.Headers` 均剥离凭据头；进程外插件 RPC 校验请求 ID 类型并容忍畸形年份/评分/分集字段；`enable()`/`_start_plugin()` 不再把加载失败的插件标记为 running，热重载同步更新状态记录；登录按 `(peer, username)` 串行限流并将 Argon2 校验/哈希移入线程池；自动片头探测 CPU 计算移出事件循环并增加同目标单飞锁。
- **内置插件（弹幕 / 元数据）**：`danmaku.dandanplay` 适配当前开放平台鉴权（Unix 秒时间戳 + 请求路径签名，AppId/AppSecret 必填）与 `p`/`m` 弹幕结构（保留旧格式兼容），修复真实弹幕为空、集数查询与无关剧集误匹配/越界回退、空标题重复搜索，并放行 `*.dandanplay.net` 重定向主机；`metadata.nfo` 支持 UTF-16/UTF-32 BOM、嵌套 `<ratings>` 评分、`<set>` 合集与大小写不敏感海报/背景图查找；`metadata.tmdb` 年份过滤无结果时自动放宽重试并容错数值字段；`metadata.douban` 校验建议列表/详情页结构后再缓存，不再把反爬/错误页缓存 7 天；`metadata.bangumi` 按类型同时检索动画与三次元并记录分集错误；`parser.zh` 修正日期/字幕组/裸集数/综艺解析顺序与规则；`ai.openai` 支持无需 API Key 的自建 OpenAI 兼容端点（仍要求默认官方端点填写密钥）并交换非法年份范围。
- **内置插件（存储 / 字幕 / 通知 / 推荐 / UI）**：`storage.cloud` 修复 115/夸克字符串布尔目录判断、115/夸克分页截断与重复页、115 错误页面缓存为媒体、分页/目录上限显式报错；WebDAV 拒绝 `DOCTYPE/ENTITY`、跳过非 2xx `<response>`、限制根路径与下载在配置根目录内并禁用跨主机重定向；`storage.smb` 目录上限显式报错；`subtitles.assrt` 多文件字幕包展开为可选结果并按文件名下载；`notify.bark` 对设备 Key 做 URL 编码；`recommend.similar` 规范化类型/标签/合集、忽略非有限评分并正确处理缺失 ID；示例 UI 插件按本地日历日切换每日拾光；PWA Service Worker 不再把 4xx/5xx 导航响应写入离线应用壳。

### 版本与质量

- **版本**：所有 73 个版本标记更新为 `0.1.6`；Android `versionCode 7` / `versionName 0.1.6`，iOS `CURRENT_PROJECT_VERSION 7` / `MARKETING_VERSION 0.1.6`；Service Worker 缓存、原生壳版本与各锁文件同步。
- **测试**：后端 208 项 pytest（覆盖率 86.71%，新增 `backend/tests/test_v016_kernel_plugin_improvements.py` 23 项）；前端 Vitest 592 项（Web 420 / Admin 172）；71 项 Playwright E2E 与 42 张视觉基线；7 项 Rust 单测；9 项 Android JVM 单测；真实服务器系统测试；单包 `solune` sdist/wheel 与干净环境 wheel 冒烟；完整测试与发布记录见 `docs/测试报告.md`。

[0.1.6]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.6

## [0.1.5] - 2026-12-24

桌面与移动客户端体验增强与缺陷修复版本：聚焦 Tauri 2 桌面壳与 Capacitor 6 移动壳（Android / iOS）的可靠性与原生体验，同时修复配套用户侧 Web 的播放器触控、断网恢复、音乐切歌进度与移动端保存/剪贴板问题；保持 `solune_api = 1.0` 兼容性不变。

### 修复与增强

- **Tauri 桌面壳**：通过初始化脚本注入 `window.__SOLUNE_SHELL__` 与安全的重配置动作，Web 端设置页在 Tauri 中正确显示“客户端服务器”并可直接切换服务器，同时保持远程页面无法直接跳回本地设置页的 origin 锁定；新增“编辑”菜单（撤销/重做/剪切/复制/粘贴/全选）修复 macOS 剪贴板快捷键；点击 Dock 图标可恢复隐藏到托盘的窗口；同源 `target="_blank"` / `window.open` 留在应用内导航，外部链接仍交系统浏览器。
- **移动端文件保存与剪贴板**：Android 通过 `SoluneNative.saveFile` 使用系统文档选择器保存文件（无需存储权限），iOS 新增 `SoluneFilePlugin` 使用系统文件导出面板保存；海报下载与片单 JSON 导出在原生壳通过原生桥保存，浏览器/Tauri 继续走标准下载；剪贴板复制增加 `execCommand` 降级，修复局域网 HTTP 自托管场景下复制邀请链接 / API Key / 用户 ID 失败的问题。
- **移动端播放器触控与布局**：修复触摸手势在按钮、菜单、信息面板与一起看聊天等交互区域误触发亮度/音量/快进以及滚动被禁用的问题；`touchcancel` 与多指触摸会安全取消手势，不再错误提交快进或保持 2× 倍速；移动端播放器顶栏改为两行自适应布局并为刘海 / 状态栏 / 横屏安全区域留白，修复窄屏按钮被裁切与标题不可见。
- **用户侧稳定性**：音乐播放器切歌时先暂停旧音频并按旧曲目归属上报进度，修复切歌瞬间进度写到新歌的问题；修复单曲/重复随机播放时抽取到当前索引导致死循环的风险；认证 bootstrap 在断网/服务端瞬时错误时保留令牌并在网络恢复后自动重试；未授权事件会同时停止音乐播放；短视频按钮触控不再触发双击收藏或误切条，触摸双击与浏览器 `dblclick` 不重复触发收藏。
- **原生壳设置页与安全**：设置 / 错误页从 `localStorage` 或原生桥读取地址时校验合法性并回退，避免损坏的已保存地址阻塞启动；连接探测支持取消（清除地址可中止正在进行的自动连接）；Android 桥读取当前 URL 时切回主线程安全执行，服务器 URL 校验拒绝查询串/片段/非法端口并统一归一化，新增外链 `ACTION_VIEW` 桥接；错误页返回键直接最小化避免失败地址回退循环，切换服务器清空 WebView 历史。
- **管理后台与 API 时间格式**：管理后台 401 刷新后重试仍失败时会清理会话并跳转登录；修复总览“去创建媒体库”链接在自定义 `adminPath` 下错误；登录/初始化密码框补齐 `autocomplete`；API Key / 片单 / 追更的创建时间统一输出带 `Z` 的 UTC ISO 8601，移动客户端日期解析更可靠；内封图形字幕（PGS / VobSub）从播放决策字幕列表过滤并在字幕接口返回 422 `subtitle_unsupported`，避免默认选中后 500。
- **发布与版本校验**：版本标记扩展至 `73` 个，覆盖 Dockerfile / compose.build 默认标签、原生壳 `shell.js` / `index.html`、Service Worker 缓存名、前后端版本回退、Android `MainActivity` UA、SDK `__version__` 与 OpenSubtitles UA，并校验 Android `versionCode` 与 iOS `CURRENT_PROJECT_VERSION` 一致；CI 从 `verify_release.py` 动态读取版本并校验 Docker OCI 版本标签与 `.deb` 包版本。

### 版本与质量

- **版本**：所有 73 个版本标记更新为 `0.1.5`；Android `versionCode` 6 / `versionName 0.1.5`，iOS `CURRENT_PROJECT_VERSION` 6 / `MARKETING_VERSION 0.1.5`；Service Worker 缓存与原生壳版本同步。
- **测试**：后端 185 项 pytest（覆盖率 87.36%，新增 `backend/tests/test_v015_client_improvements.py` 4 项）；前端 Vitest 592 项（Web 420 / Admin 172）；71 项 Playwright E2E 与 42 张视觉基线；7 项 Rust 单测；9 项 Android JVM 单测；454 项真实服务器系统检查；单包 `solune` sdist/wheel 与干净环境 wheel 冒烟；完整测试与发布记录见 `docs/测试报告.md`。

[0.1.5]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.5

## [0.1.4] - 2026-12-24

管理侧与用户侧体验增强与缺陷修复版本：聚焦管理后台（总览、媒体库、存储、内容、用户、插件、市场、任务、系统）与用户侧 Web（搜索、详情、播放器、片单、设置、短视频、音乐、认证与 i18n）的可靠性、竞态与交互一致性，不改变对外 API 兼容版本（`solune_api` 仍为 `1.0`）。

### 修复与增强

- **管理后台可靠性**：总览与媒体库自动轮询失败时保留已有数据并显示非阻塞刷新提示（可重试），不再用错误页覆盖整屏；待确认队列增加加载/错误状态与重试（加载失败不再误显示“全部确认”），补齐 `no_provider` 刮削结果提示；系统页系统信息与审计日志分别提供错误面板与重试；内容、用户、任务中心增加加载失败重试面板并保留刷新失败时的旧数据；任务中心活跃任务 2 秒、空闲 10 秒轮询，取消/重试增加并发防抖，筛选控件补齐可访问名称。
- **管理后台交互与安全**：用户管理新增用户名/昵称/ID 搜索与角色/状态筛选；禁止修改当前登录管理员的角色（后端同步返回 `cannot_demote_self`），客户端校验用户名格式并同步当前账号昵称更新；媒体库弹窗支持编辑/清空排除目录（修复此前清空排除规则不生效的问题），禁用存储在下拉中标记且不可选，受限白名单每次打开刷新用户；插件中心新增名称/ID/描述搜索与状态筛选，仅渲染 `http(s)` 主页链接；插件市场刷新失败保留旧列表并显示警告，卸载增加二次确认；总览最近入库与待确认卡片支持点击/键盘跳转，内容管理页支持从链接参数带入搜索词；管理侧 401 刷新失败统一清理会话并跳回登录页。
- **登录页与版本信息**：管理侧登录页读取服务端版本号，管理侧与用户侧登录页增加登录前语言切换；前端运行时从注入配置读取版本号，插件宿主 `window.Solune.version` 与 `__SOLUNE_CONFIG__` 同步真实服务端版本；补全此前缺失的管理侧与用户侧英文词条。
- **用户侧播放器与字幕**：修复切换条目时旧跳过片头/片尾标记短暂残留；在线字幕搜索、下载、翻译与片尾标记探测在切换条目后忽略过期响应；已翻译的 AI 字幕不再重复调用翻译接口；重复下载同一在线字幕复用既有轨道；播放列表队列中当前条目不在片单内时，下一项从片单第一部开始（修复跳过首项）；一起看加入房间后若快照条目晚到会自动跳转到房间条目，聊天在连接断开时禁用，离开放映厅清理 `?party=` 参数；离开/切换条目时先同步发送进度上报请求再立即销毁播放器，减少卸载延迟。
- **用户侧页面与播放器状态**：搜索页加载更多遇到新查询时丢弃过期结果，AI 模式切换重置类型筛选；短视频播放决策失败显示带重试的错误遮罩，收藏双击/连点防抖；设置页主题保存失败真正恢复本地主题与存储，API 密钥删除增加二次确认，并区分“创建时间缺失”与“从未使用”；详情页片单创建后加入失败仍刷新列表，追更查询切换条目后忽略过期结果，支持 Escape 关闭片单/海报弹窗；片单导入校验 JSON 只能是对象且字段类型正确；我的页/浏览/音乐/图片分页遇到重复或空页时正确停止加载；音乐播放器切换曲目前暂停旧音频并提示音频加载错误；认证 bootstrap 并发去重。
- **国际化与可访问性**：补齐用户侧与管理侧英语词条（含登录页、错误提示、插件页、市场与用户筛选）；插件插槽错误提示接入 i18n；新增控件补充 `aria-label` / `input-props` / 键盘激活支持。

### 版本与质量

- **版本**：所有 63 个版本标记更新为 `0.1.4`；Android `versionCode` 5 / `versionName 0.1.4`，iOS `CURRENT_PROJECT_VERSION` 5 / `MARKETING_VERSION 0.1.4`；Service Worker 缓存版本与原生壳版本同步。
- **测试**：后端 181 项 pytest（新增 `backend/tests/test_v014_interface_improvements.py` 2 项）；前端 Vitest 578 项（Web 407 / Admin 171）；真实服务器系统测试与单包 `solune` 分发构建校验见 `docs/测试报告.md`。

[0.1.4]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.4

## [0.1.3] - 2026-12-24

官方内置插件优化与缺陷修复版本：聚焦 21 个内置官方插件的真实可用性、元数据/字幕/存储/通知链路与插件管理体验，不改变对外 API 兼容版本（`solune_api` 仍为 `1.0`）。

### 修复与增强

- **远程存储插件**：115 网盘下载改用官方 `GET /files/download?pickcode=…` 并兼容 JSON 下载地址与直链流，修复此前使用无效 `X-Pick-Code` 请求头的问题；云盘根路径存在性校验会执行真实鉴权请求，不再对缺失凭据误报存在；115 兼容 `data.list` 分页返回；夸克校验业务 `code`；云盘/WebDAV/SMB 目录遍历上限提高至 2000 并补齐配置参数校验。
- **WebDAV 安全加固**：`parse_multistatus` 校验响应 `href` 与配置同源、拒绝 `..`/反斜杠/控制字符路径并去重；下载地址必须位于同一来源；配置地址必须为合法 `http(s)`。
- **远程缓存 SDK**：排除规则按路径段匹配，修复远程扁平路径下目录排除（如 `cache`）失效；`walk` 在提前关闭/异常退出时也落盘 manifest，并对重复相对路径去重、过滤损坏的 manifest 条目。
- **存储生命周期与扫描**：`Storage.enabled` 现在真正生效——停用的存储不可用于新路径校验、扫描与文件解析，扫描遇到远程后端瞬时失败不会把该路径下的已有文件统一标记为缺失；扫描支持取消回调与刷新文件时保留外挂/在线字幕轨道；内置存储保护按内置记录而不是插件 id 判断，额外本地存储可正常删除；存储配置非法时 API 返回 422 而不是 500。
- **元数据刮削插件**：NFO 跳过空/损坏候选并回退后续 NFO，拒绝 `DOCTYPE/ENTITY` 与超过 2 MiB 的 NFO，支持 `mpaa` 分级、`credits` 编剧与分集 NFO（剧集分集标题/简介/播出日期回填）；TMDB 超过 12 季时仍抓取前 12 季分集并校验 `media_type`，搜索缓存区分 `base_url`；豆瓣按 `kind` 过滤建议类型并修复多行/属性顺序解析与缓存区分镜像；Bangumi 分集分页抓取（此前超过 100 集被截断）、补齐 `premiere_date`/集数信息并缓存搜索、容忍畸形标签；元数据查询补齐 `library_kind` 并修复长缓存键截断不一致。
- **字幕插件**：OpenSubtitles 使用 IMDb/TMDB 外部 ID（剧集用 `parent_*`）与语言别名归一化，返回同一条目的全部字幕文件，下载严格校验 HTTP 200 与 2 MiB 限制；伪射手搜索使用 `cnt=15`/`filelist=1`，兼容 `f`/`f_name`/`filename` 文件名字段并校验下载大小；两个插件均返回原始字幕字节，不再按 UTF-8 强解损坏 GBK/Big5/UTF-16 中文字幕。
- **AI / 弹幕 / 通知 / 推荐 / 解析规则**：AI 翻译按空行分块处理超长 WebVTT（不再截断丢弃后半段），校验模型返回的列表/字符串类型、剥离代码块围栏并缓存自然语言解析结果；弹弹play 支持无 episodeTitle 时按集数提示搜索、按作品标题优先匹配、拒绝 NaN/Inf 时间并裁剪颜色/模式；通知插件支持数组事件、展开 `*` 为具体事件（实际投递保留真实事件名）、校验 Bark/企业微信业务错误码并截断超长内容；相似推荐打分容忍非法年份/评分；`parser.zh` 新增 `[字幕组] 剧名 - 01` 与裸剧名连集数规则，综艺期数支持中文数字；7 种媒体类型补齐常见视频扩展名。
- **插件管理与 UI 插件宿主**：管理后台插件配置 Raw JSON 只接受 JSON 对象、清空数字配置不再提交 `null` 覆盖默认值、保存后热重启失败会明确报错；插件市场内置插件不显示可点击的市场更新按钮，并修正加载/错误状态文案；UI 插件加载器增加登出/重加载竞态隔离、清理插件注入的 `<style>`、强制重载缓存破坏、浅色主题不再被暗色插件令牌覆盖，`PluginSlot` 增加错误边界；插件数据库 KV 长键改用哈希避免截断碰撞；`GuardedHttp` 拒绝非 `http(s)` 协议并在跨主机重定向时剥离 `Api-Key` 等凭据头。
- **内核小修**：ASS 字幕畸形时间轴跳过单条 cue 而不再 500；`run_ffprobe` 容忍 `N/A`/非法时长；在线字幕搜索结果转义异常值并限制展示字段长度；弹幕缓存签名包含 provider 实例，配置热重启后自动失效并拒绝非有限时间。

### 版本与质量

- **版本**：所有 63 个版本标记更新为 `0.1.3`；Android `versionCode` 4 / `versionName 0.1.3`，iOS `CURRENT_PROJECT_VERSION` 4 / `MARKETING_VERSION 0.1.3`。
- **测试**：后端 179 项 pytest（覆盖率 ≥ 85%，当前 87.35%）、前端 541 项 Vitest（Web 389 / Admin 152）、66 项 Playwright E2E 与 42 张视觉基线、5 项 Tauri Rust 单测、5 项 Android JVM 单测、455 项真实服务器系统检查、单包 `solune` sdist/wheel 构建与干净环境冒烟测试（PyPI `solune==0.1.3` 安装验证 21 个入口点且无外部 `solune-plugin-*` 依赖，PyPI 与 GitHub Release wheel SHA-256 一致）；新增 `backend/tests/test_v013_plugin_improvements.py` 17 项回归用例覆盖上述修复。

[0.1.3]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.3

## [0.1.2] - 2026-12-24

内核与官方插件加固版本：聚焦存储与媒体库一致性、元数据与字幕链路、插件生命周期和后台任务稳定性，不改变对外 API 兼容版本（`solune_api` 仍为 `1.0`）。

### 修复

- **媒体库路径与存储**：编辑媒体库移除路径时只标记该媒体库下的 `MediaFile` 缺失，不再误伤共享同一 `(storage, root_path)` 的其它媒体库；`StorageManager.path_for` 对本地路径使用 `safe_join` 拒绝路径穿越。
- **远程存储缓存**：`StorageManager` 按 `(storage_id, plugin_id, config摘要)` 复用并缓存存储后端实例，配置更新/删除或应用退出时关闭旧客户端；`RemoteCacheBackend` 使用唯一 `.part` 临时文件与线程安全 manifest 原子写入，避免并发下载互相覆盖或缓存目录读取到半写文件。
- **云盘存储插件**：阿里云盘支持 401/403 自动刷新令牌后重试并保留轮换后的 refresh token；115 与夸克网盘支持目录分页（此前夸克每目录超过 100 项会被截断）；远程路径存在性检查只解析目标目录，不再为校验路径遍历整个云盘目录树。
- **元数据外部 ID 与字幕搜索**：`imdb_id` / `tvdb_id` / `tmdb_id` 统一归一化为 `imdb` / `tvdb` / `tmdb` 并合并迁移旧记录；在线字幕搜索上下文现在为电影/剧集条目本身以及剧集分集正确填入 `imdbId` / `tmdbId` / `tvdbId`。
- **PostgreSQL 搜索兜底**：`SearchService._like_ids` 对 JSON `aliases` 列显式转换为文本，修复 PostgreSQL（及 SQLite）在 `LIKE` 兜底查询时的类型错误。
- **插件生命周期与更新**：插件启动失败（`setup` / `on_enable` / 路由挂载异常）时补调用 `on_disable` 清理资源，避免进程外插件子进程泄漏；插件市场更新插件时保留已保存的 `PluginConfig`（普通卸载仍清理配置）；`/admin/plugins` 返回与 manifest 默认值合并后的生效配置，修复管理后台打开配置抽屉直接保存会清空默认值的问题；管理后台无 `configSchema` 时始终使用原始 JSON 编辑模式。
- **进程外插件 RPC**：忽略非对象的 JSON 响应行而不使读取循环崩溃，响应超限/进程退出记录失败原因并使后续调用快速失败，避免 30 秒挂起。
- **弹幕、片头探测与字幕**：弹幕缓存改为按 provider 集合区分签名、TTL 清理并限制 128 条的有界 LRU，避免长期运行内存增长；片头片尾自动探测最多分析 6 集并支持直接对季条目调用；在线字幕下载限制 2 MiB、AI 翻译结果限制 5 MiB，字幕与翻译缓存均改为临时文件原子替换。
- **会话、任务与实时通道**：签发刷新令牌时清理已撤销/过期记录；任务成功、终态失败或重试时清理协作取消标记；一起看广播单连接发送增加 2 秒超时，避免慢客户端阻塞广播；全局 `/api/v1/ws` 的 `job.updated` 仅向管理员连接转发，普通用户仅接收与其 `userId` 匹配的播放事件。

### 版本与质量

- **版本**：所有 63 个版本标记更新为 `0.1.2`；Android `versionCode` 3 / `versionName 0.1.2`，iOS `CURRENT_PROJECT_VERSION` 3 / `MARKETING_VERSION 0.1.2`。
- **测试**：后端 162 项 pytest（覆盖率 ≥ 85%，当前 87.23%）、前端 537 项 Vitest（Web 386 / Admin 151）、66 项 Playwright E2E 与 42 张视觉基线、5 项 Tauri Rust 单测、5 项 Android JVM 单测、455–456 项真实服务器系统检查、单包 `solune` sdist/wheel 构建与干净环境冒烟测试；新增 `backend/tests/test_v012_improvements.py` 13 项回归用例覆盖上述修复。

[0.1.2]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.2

## [0.1.1] - 2026-12-24

打包与发布修正版本：将内核、插件 SDK 与 21 个官方插件合并为单个 `solune` 发行包，解决 v0.1.0 拆分 23 个 PyPI 包触发的新项目限流问题。

### 变更

- **单包发布**：`solune` wheel/sdist 内置编译后的用户侧 / 管理侧前端、`solune_plugin_sdk` 与全部 21 个官方插件及其入口点；`pip install solune` 即可获得完整功能，不再需要 `solune[official]` 或单独安装 `solune-plugin-*` 包。
- **打包流程**：`scripts/prepare_python_dist.py` 在构建时把工作区 `packages/sdk-python` 与 `plugins/*/src` 暂存到 `backend/src`，`backend/src/solune_*` 已加入 `.gitignore`；构建结束后自动清理。`verify_python_dist.py` / `smoke_python_dist.py` / `assemble_release_assets.py` 改为校验单个 `solune` 发行包（1 个 wheel + 1 个 sdist）以及 21 个插件入口、模块、清单与前端资源。
- **开发工作区**：`plugins/*` 与 `packages/sdk-python` 继续保留用于开发、测试与自定义源码构建；`PluginRuntime` 对开发环境重复暴露的官方插件入口点自动去重。
- **版本**：所有版本标记更新为 `0.1.1`；Android `versionCode` 2、iOS `CURRENT_PROJECT_VERSION` 2；移除仅供 v0.1.0 拆分包使用的 `pypi-resume.yml` 工作流。
- **发布产物**：PyPI 仅发布 `solune` 0.1.1（已有项目的新版本，不受新项目限额影响）；GitHub Release 仍包含完整桌面 / 移动 / Python 附件与 `SHA256SUMS.txt`。

[0.1.1]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.1

## [0.1.0] - 2026-12-23

Solune（拾光）首个正式版本：面向中文用户、一切皆插件的自托管媒体中心。

### 新增

- **媒体中心内核**：7 种媒体类型（电影、电视剧、综艺、短剧、短视频、音乐、图片）、中文命名解析、扫描与移动追踪、NFO / TMDB / 豆瓣 / Bangumi 元数据、待确认队列、字段锁、家长分级与多用户访问控制。
- **播放与转码**：直链 Range 播放、重封装、HLS 转码、NVENC / QSV / AMF / VA-API / VideoToolbox 硬件编码探测与软件回退、并发转码槽位、外挂与内封字幕、ASS 特效字幕（JASSUB）、在线字幕搜索与 AI 翻译、Canvas 弹幕、DLNA 投屏。
- **搜索与发现**：jieba + FTS5 中文搜索、拼音与繁简互通、AI 自然语言搜索、相似推荐、片单 / 合集 / 分享协作、追更与通知渠道、跳过片头片尾与自动探测。
- **一起看与海报**：WebSocket 放映厅同步与聊天、四套可定制分享海报模板。
- **插件生态**：21 个内置官方插件，支持声明式能力、代码插件、界面插件、进程外 JSON-RPC 与 bubblewrap 沙箱、Ed25519 签名插件市场与镜像回退、WebDAV / SMB / 云盘远程存储。
- **前端**：Vue 3 用户侧与管理后台、墨夜 / 宣纸白主题、English i18n、TV 焦点模式、PWA、子路径部署、全局离线提示条、Media Session 媒体键 / 锁屏控制。
- **原生壳**：Tauri 2 桌面壳（共享设置页、`/healthz` 探测、系统托盘、菜单、关闭隐藏、origin 锁定、外部链接系统浏览器、严格 CSP）与 Capacitor 6 移动壳（Android 动态服务器配置、受限 JS 桥、返回键处理、离线错误页；iOS ATS、后台音频与 `CapacitorBrowser`），共享 `native/shell` 配置与错误页。
- **发布工程**：PyPI 分发包（内置编译后的用户侧 / 管理侧前端与官方插件 extra）、多架构 GHCR 镜像（非 root 运行）、Linux `.deb` / `.rpm` / AppImage、Windows NSIS / MSI、macOS Universal DMG、Android 签名 APK / AAB、iOS 签名 IPA 的 GitHub Release 流水线；Docker Compose 默认拉取 GHCR 镜像。
- **质量保障**：后端 148 项 pytest（覆盖率 ≥ 85%）、前端 537 项 Vitest（Web 386 / Admin 151，覆盖率门槛 ≥ 85%）、66 项 Playwright E2E 与 42 张视觉基线、455–456 项真实服务器系统检查、5 项 Tauri Rust 单测、5 项 Android JVM 单测，以及 Python 分发包构建 / 干净环境 wheel 冒烟测试。

### 安全与稳定性加固

- **访问控制**：媒体图片 / 照片与演职人员头像统一按公开/受限媒体库、匿名分级上限（≤6）与登录用户家长分级校验；播放器容器播放与跨条目预览按家长分级过滤剧集与曲目。
- **会话与分享**：refresh token 以条件更新原子单次消费（并发刷新仅一个成功，Web 端跨标签页串行刷新并在失败时清理会话）；收藏片单每次生成分享链接都会轮换 token，前端新增「重新生成链接」入口。
- **插件安全**：插件数据库守卫拒绝逗号连接外部表、临时视图/触发器等绕过；UI 插件静态资源仅允许清单声明父目录内的安全后缀；字幕插件下载链接改用 `urljoin` 并补齐出站域名白名单。
- **稳定性与数据一致性**：扫描器按媒体库与 `(storage_id, root_path)` 隔离并对齐路径映射；移除媒体库路径只标记对应存储与根路径的文件；元数据坏候选容错、片头时长对齐、海报空白标语容错、播放器/搜索/浏览页面请求竞态与分页重试修复。
- **原生与发布**：Android `ServerUrlPolicy` 仅允许 localhost 的 HTTP(80)/HTTPS(443) 安全上下文并在返回设置页时显式加载；iOS 最低设备能力修正为 arm64；Tauri 修复 Windows 外链参数注入、托盘创建失败回退及远程页面无法经本地 shell 重置 origin 锁；Release 工作流补齐 AAB 签名校验、Android release 缺签名时快速失败、dry-run 聚合 iOS IPA、Release Notes 按版本生成并说明签名状态。

### 说明

- 桌面 / 移动壳是自托管服务端的 WebView 客户端，不内置服务端或转码器；首次启动需填写自己的 Solune 服务器地址（支持 HTTPS 与局域网 HTTP）。
- 公网部署请使用 HTTPS 与反向代理，并在部署前按 `docs/部署指南.md` 配置数据目录备份与访问控制。
- 已知环境依赖项与尚未完成的实体设备复测见 `README.md` 路线图与 `docs/测试报告.md`。

[0.1.0]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.0
