# 更新日志 · Changelog

本项目的所有重要变更都会记录在此文件中，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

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
