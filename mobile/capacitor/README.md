# Solune 移动壳（Capacitor）

官方 Capacitor 移动壳：用原生 Android / iOS WebView 承载你自托管的 Solune 用户侧 Web，复用 PWA、离线外壳与播放器能力。

## 目录

```
mobile/capacitor/
├── package.json
├── capacitor.config.ts
└── www/index.html        # 启动页，跳转到你的 Solune 地址（默认 http://10.0.2.2:8000，即 Android 模拟器访问宿主机）
```

## 使用

前置：Node 22+，以及 Android Studio / Xcode 对应平台工具链。

```bash
cd mobile/capacitor
npm install
npx cap add android      # 或 npx cap add ios（需要 macOS）
npm run sync
npm run open:android     # 在 Android Studio 中运行
```

修改 `capacitor.config.ts` 的 `server.url`（或设置环境变量 `SOLUNE_MOBILE_URL` 后重新 `npx cap sync`）指向你的服务端地址（真机请使用局域网 IP 或 HTTPS 域名）。如果移除 `server.url` 让 WebView 加载内置 `www/`，会显示服务器地址配置页并持久化到 WebView `localStorage`（`solune.serverUrl`），也可以带 `?url=` / `?setup=1` 参数。

## 说明

- 移动壳只负责原生容器与安全区域适配，所有功能由 Solune 服务端与 Web 端提供。
- HLS 转码播放依赖系统 WebView 的 MSE 能力；Android 7+ / iOS 14+ 的现代 WebView 均可正常播放。
- 该目录不参与前端/后端单元测试；CI 默认不构建原生 APK / IPA。
