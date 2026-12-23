# Solune 桌面壳（Tauri 2）

这是 Solune 的官方 Tauri 2 桌面壳：它不打包服务端，而是以桌面窗口加载你自托管的 Solune 用户侧 Web（默认 `http://127.0.0.1:8000`）。首次启动会显示服务器地址配置页，填写 `http(s)` 地址后保存在本机并自动进入；也支持启动参数 `?url=https://media.example.com`，或追加 `?setup=1` 重新配置。

## 目录

```
desktop/tauri/
├── package.json                 # @tauri-apps/cli 脚本
├── src-tauri/
│   ├── Cargo.toml
│   ├── tauri.conf.json
│   ├── capabilities/default.json
│   └── src/main.rs
└── web-shell/index.html         # 桌面窗口启动页（跳转到你的 Solune 地址）
```

## 本地开发

前置：Rust 1.77+、Node 22+，以及各平台的 [Tauri 2 系统依赖](https://v2.tauri.app/start/prerequisites/)（Linux 需要 webkit2gtk-4.1 等）。

```bash
cd desktop/tauri
npm install
npm run dev          # 开发模式打开窗口
npm run build        # 产出当前平台的安装包（需配置签名证书后发布）
```

## 说明

- 默认显示服务器地址配置页（预填 `http://127.0.0.1:8000`）；也可以修改 `web-shell/index.html` 里的 `DEFAULT_URL` 或通过 `?url=` 指定默认地址（建议公网使用 HTTPS）。配置保存在 WebView 的 `localStorage`（键 `solune.serverUrl`），可在控制台清除或使用 `?setup=1` 重新打开配置页。
- 桌面壳本身不携带服务端、ffmpeg 或媒体文件；它复用浏览器内核（WebView）与 Solune 的 PWA 能力，登录态保存在 WebView 本地存储中。
- 远程元数据、转码、插件市场等全部能力由服务端提供，桌面壳不需要额外配置。
- 该目录不参与后端/前端单元测试；CI 默认不构建 Tauri 安装包（需要各平台原生工具链与签名材料）。
