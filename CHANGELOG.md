# 更新日志 · Changelog

本项目的所有重要变更都会记录在此文件中，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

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
- **质量保障**：后端 131 项 pytest（覆盖率 ≥ 85%）、前端 535 项 Vitest（Web 384 / Admin 151，覆盖率门槛 ≥ 85%）、66 项 Playwright E2E 与 42 张视觉基线、456 项真实服务器系统检查、5 项 Tauri Rust 单测、4 项 Android JVM 单测，以及 Python 分发包构建 / 干净环境 wheel 冒烟测试。

### 说明

- 桌面 / 移动壳是自托管服务端的 WebView 客户端，不内置服务端或转码器；首次启动需填写自己的 Solune 服务器地址（支持 HTTPS 与局域网 HTTP）。
- 公网部署请使用 HTTPS 与反向代理，并在部署前按 `docs/部署指南.md` 配置数据目录备份与访问控制。
- 已知环境依赖项与尚未完成的实体设备复测见 `README.md` 路线图与 `docs/测试报告.md`。

[0.1.0]: https://github.com/ThzxxArt/Solune/releases/tag/v0.1.0
