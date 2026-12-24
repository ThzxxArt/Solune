# 更新日志 · Changelog

本项目的所有重要变更都会记录在此文件中，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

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
