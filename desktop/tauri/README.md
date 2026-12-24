# Solune 桌面壳（Tauri 2）

这是 Solune 的官方 Tauri 2 桌面壳：它不打包服务端，而是以桌面窗口加载你自托管的 Solune 用户侧 Web。启动页与移动壳共用仓库根目录的 [`native/shell`](../../native/shell)，首次启动会先探测服务器 `/healthz` 再进入，避免填错地址后卡在错误页。

## 功能

- **服务器地址配置与探测**：校验 `http(s)`、拒绝含账号密码的地址、支持子路径部署（如 `https://example.com/solune`）；连接前请求 `/healthz?probe=…`（8 秒超时），确认是 Solune 服务后才进入；不可达时停留在设置页显示原因，可重试、改地址或清除已保存地址。
- **持久化与启动参数**：地址保存在本地 `localStorage`（键 `solune.serverUrl`）；支持 `?url=https://media.example.com` 直接连接，`?setup=1` 强制重新配置。
- **菜单与托盘**：应用菜单提供「刷新页面 / 切换服务器… / 退出 Solune」（支持 `Cmd/Ctrl+R` / `Cmd/Ctrl+Q`）；系统托盘菜单提供「打开主窗口 / 切换服务器… / 退出 Solune」，在 Windows / macOS 上左键点击托盘可恢复窗口（Linux 使用托盘右键菜单）；关闭窗口默认隐藏到托盘，使用「退出 Solune」才真正退出。
- **导航边界**：进入设置页后，第一次访问的远程 origin 被锁定为当前 Solune 服务；同源路由留在应用内，外部 `http(s)` 链接交给系统默认浏览器，`mailto:` / `tel:` 同样外部打开，`file:` / `javascript:` 等协议被阻止；`window.open` 不会创建新的特权 WebView。返回设置页会解除 origin 锁定以便切换服务器。
- **安全配置**：设置页不包含内联脚本（严格 CSP），远程 Web 页面默认不能调用 Tauri IPC（capability 未授予远程 origin）。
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
    └── src/main.rs                 # 窗口、菜单/托盘、导航边界与单元测试
```

## 本地开发

前置：Rust 1.77+、Node 22+，以及各平台的 [Tauri 2 系统依赖](https://v2.tauri.app/start/prerequisites/)（Debian/Ubuntu 需要 `libwebkit2gtk-4.1-dev libgtk-3-dev librsvg2-dev libayatana-appindicator3-dev patchelf`）。

```bash
cd desktop/tauri
npm install
npm run dev          # 开发模式打开窗口
cargo test --manifest-path src-tauri/Cargo.toml   # 导航边界 / 设置页 URL 单元测试
cargo clippy --manifest-path src-tauri/Cargo.toml --all-targets -- -D warnings
npm run build        # 产出当前平台的安装包（Windows/macOS 需在对应平台并配置签名证书）
```

CI 会在 Ubuntu runner 上安装系统依赖并执行 Rust 格式检查、Clippy、单元测试与 `tauri build --bundles deb`，并上传 `Solune_0.1.3_amd64.deb` 构建产物。正式发布（tag `v0.1.3`）由 `.github/workflows/release.yml` 在 Ubuntu 22.04 / Windows / macOS 上分别构建 `.deb` / `.rpm` / `.AppImage`、NSIS `.exe` / MSI `.msi` 与 Universal `.dmg`；配置 `APPLE_*` / `WINDOWS_CERTIFICATE*` Secrets 后自动签名与公证，未配置则产出未签名安装包。所需 Secrets 与发布步骤见 [`docs/发布指南.md`](../../docs/发布指南.md)。

## 说明

- 桌面壳本身不携带服务端、ffmpeg 或媒体文件；它复用系统 WebView 与 Solune 的 PWA 能力，登录态保存在 WebView 本地存储中。
- 远程元数据、转码、插件市场等全部能力由服务端提供，桌面壳不需要额外配置。
- 配置页与 Tauri 配置中的 CSP 均为 `script-src 'self'`；`connect-src` 仅放行 `http:` / `https:` 探测与 Tauri IPC。
- 媒体键 / 锁屏控制由 Solune Web 端的 Media Session 集成提供（Tauri WebView 会转发系统媒体键到页面）。
