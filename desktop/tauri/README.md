# Solune 桌面壳（Tauri 2）

这是 Solune 的官方 Tauri 2 桌面壳：它不打包服务端，而是以桌面窗口加载你自托管的 Solune 用户侧 Web。启动页与移动壳共用仓库根目录的 [`native/shell`](../../native/shell)，首次启动会先探测服务器 `/healthz` 再进入，避免填错地址后卡在错误页。

## 功能

- **服务器地址配置与探测**：校验 `http(s)`、拒绝含账号密码 / 内部空格或控制字符 / 查询参数（含空 `?`）/ 片段（含空 `#`）的地址、支持子路径部署（如 `https://example.com/solune`）；连接前以 `cache: 'no-store'` 请求 `/healthz?probe=…`（8 秒超时），确认是 Solune 服务后才进入；设备离线时显示明确的离线提示；不可达时停留在设置页显示原因，可重试、改地址或清除已保存地址；错误页使用同一地址校验并在损坏地址时回退原生桥有效地址。
- **持久化与启动参数**：地址保存在本地 `localStorage`（键 `solune.serverUrl`），设置页与错误页会校验已保存地址并优先回退原生桥提供的有效地址；支持 `?url=https://media.example.com` 直接连接，`?setup=1` 强制重新配置。
- **菜单、下载与窗口状态**：应用菜单提供「刷新页面 / 切换全屏（F11，macOS `Ctrl+Cmd+F`）/ 窗口置顶（勾选切换）/ 放大页面 / 缩小页面 / 重置缩放（`Cmd/Ctrl+=` / `-` / `0`）/ 切换服务器… / 退出 Solune」（支持 `Cmd/Ctrl+R` / `Cmd/Ctrl+Q`）与「编辑」菜单（撤销 / 重做 / 剪切 / 复制 / 粘贴 / 全选，修复 macOS 剪贴板快捷键）；窗口尺寸、最大化与页面缩放保存在应用配置目录的 `window-state.txt`（兼容旧三字段格式）并在下次启动恢复，非最大化 / 非全屏时持续记录正常窗口尺寸，最大化后仍能还原到可用大小，缩放调整立即落盘；注册 `on_download` 下载处理器，海报下载与片单 JSON 导出可靠保存到系统下载目录，文件名过滤控制 / 非法字符与 Windows 保留设备名并截断 120 字符，目标已存在时自动编号 `name (1).ext` 避免覆盖；系统托盘菜单提供「打开主窗口 / 切换服务器… / 退出 Solune」，在 Windows / macOS 上左键点击托盘可恢复窗口（Linux 使用托盘右键/菜单）；关闭窗口在托盘可用时隐藏到托盘，托盘创建失败时允许正常关闭，使用「退出 Solune」才真正退出；macOS 点击 Dock 图标会恢复隐藏的窗口。
- **导航边界**：进入设置页后，第一次访问的远程 origin 被锁定为当前 Solune 服务；同源路由留在应用内，外部 `http(s)` 链接交给系统默认浏览器，`mailto:` / `tel:` 同样外部打开，`file:` / `javascript:` 等协议被阻止；同源 `target="_blank"` / `window.open` 仍在主窗口内导航；`window.open` 不会创建新的特权 WebView。返回设置页（菜单、托盘或设置页内注入桥）会解除 origin 锁定以便切换服务器。
- **安全配置**：设置页不包含内联脚本（严格 CSP），远程 Web 页面默认不能调用 Tauri IPC（capability 未授予远程 origin）；初始化脚本只注入平台标识与受控的重配置动作 `window.__SOLUNE_SHELL__`，并保持远程页面无法直接导航到本地 shell。
- **品牌图标**：`src-tauri/icons/` 由 `npx tauri icon ../../assets/branding/icon-512.png` 生成，含 Windows `.ico`、macOS `.icns`、Linux PNG 与 Android/iOS 图标源。

## 目录

```
desktop/tauri/
├── package.json                    # @tauri-apps/cli 脚本
└── src-tauri/
    ├── Cargo.toml / Cargo.lock
    ├── tauri.conf.json             # frontendDist 指向 ../../../native/shell
    ├── capabilities/default.json
    ├── icons/                      # 全平台图标（已生成并提交）
    └── src/main.rs                 # 窗口状态 / 菜单/托盘、下载、导航边界与 12 项单元测试
```

## 本地开发

前置：Rust 1.92+（锁定 Tauri 2.13 与 edition 2024）、Node 22+，以及各平台的 [Tauri 2 系统依赖](https://v2.tauri.app/start/prerequisites/)（Debian/Ubuntu 需要 `libwebkit2gtk-4.1-dev libgtk-3-dev librsvg2-dev libayatana-appindicator3-dev patchelf`）。

```bash
cd desktop/tauri
npm install
npm run dev          # 开发模式打开窗口
cargo test --manifest-path src-tauri/Cargo.toml   # 导航边界 / 设置页 URL / 窗口状态与缩放 / 下载命名单元测试
cargo clippy --manifest-path src-tauri/Cargo.toml --all-targets -- -D warnings
npm run build        # 产出当前平台的安装包（Windows/macOS 需在对应平台并配置签名证书）
```

CI 会在 Ubuntu runner 上安装系统依赖并执行 Rust 格式检查、Clippy、单元测试与 `tauri build --bundles deb`（随后校验 `.deb` 包版本），并上传 `Solune_0.1.19_amd64.deb` 构建产物。正式发布（tag `v0.1.19`）由 `.github/workflows/release.yml` 在 Ubuntu 22.04 / Windows / macOS 上分别构建 `.deb` / `.rpm` / `.AppImage`、NSIS `.exe` / MSI `.msi` 与 Universal `.dmg`；配置 `APPLE_*` / `WINDOWS_CERTIFICATE*` Secrets 后自动签名与公证，未配置则产出未签名安装包。所需 Secrets 与发布步骤见 [`docs/发布指南.md`](../../docs/发布指南.md)。

## 说明

- 桌面壳本身不携带服务端、ffmpeg 或媒体文件；它复用系统 WebView 与 Solune 的 PWA 能力，登录态保存在 WebView 本地存储中。
- 远程元数据、转码、插件市场等全部能力由服务端提供，桌面壳不需要额外配置。
- 配置页与 Tauri 配置中的 CSP 均为 `script-src 'self'`；`connect-src` 仅放行 `http:` / `https:` 探测与 Tauri IPC。
- 媒体键 / 锁屏控制由 Solune Web 端的 Media Session 集成提供（Tauri WebView 会转发系统媒体键到页面）。
