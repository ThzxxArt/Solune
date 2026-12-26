# Solune 移动壳（Capacitor）

官方 Capacitor 6 移动壳：用原生 Android / iOS WebView 承载你自托管的 Solune 用户侧 Web，复用 PWA、离线外壳、播放器与 Media Session 锁屏控制能力。初次启动显示与桌面壳共用的 [`native/shell`](../../native/shell) 配置页，探测 `/healthz` 后进入你的服务器。

## 功能

- **设置页 / 错误页**：校验 `localStorage` 或原生桥提供的已保存地址（损坏值自动忽略并回退），连接前以 `cache: 'no-store'` 探测 `/healthz`（8 秒超时），超时/不可达/离线/非 Solune/HTTP 错误分别提示，拒绝含内部空格或控制字符、查询参数（含空 `?`）或片段（含空 `#`）的地址；自动连接进行中可点击「清除地址」中止探测。`?setup=1` 强制重新配置，`?url=` / `?server=` 可直接连接；错误页同样校验本地保存地址并回退原生桥有效地址。
- **Android 原生能力**：`MainActivity` 从私有 `SharedPreferences` 读取当前服务器，用 `CapConfig.Builder` 在启动时设置 `server.url` 与本地 `error.html`。配置页通过受限的 `SoluneNative` JS 桥（仅本地配置 / 错误页可调用 `connect` / `getLastUrl` / `clearLastUrl`，`openSetup` 仅允许当前配置服务或本地页，并显式加载 `index.html?setup=1` 回到设置页并清空历史）保存地址并重建 Activity；`getLastUrl` 切回 UI 线程读取当前 URL；桥还提供 `openExternal`（系统浏览器打开 `http/https/mailto/tel`）与 `saveFile`（系统 `ACTION_CREATE_DOCUMENT` 文档选择器保存海报 / 片单 JSON 等文件，无需存储权限，透传校验后的 MIME 类型，数据先暂存缓存文件以支持配置变更 / Activity 重建后继续保存，并通过 `AtomicBoolean` 限制单次保存）。`openExternal` / `saveFile` 在桥线程同步校验当前页面位于已配置服务器或本地壳，`ServerUrlPolicy` 同时校验 origin 与子路径范围，解析时拒绝内部空白 / NBSP / 控制字符 / 反斜杠，校验时拒绝 `?` / `#`（含空查询 / 片段）、`.` / `..` 路径段、非法端口与凭据；错误页返回键直接最小化，避免回退失败地址循环；`windowSoftInputMode="adjustResize"` 改善软键盘遮挡。
- **iOS 原生能力**：内置配置页通过严格 CSP 与 `/healthz` 探测连接自托管服务；`server.allowNavigation: ['*']` 允许动态服务器 origin 在 WebView 内加载，Web 端会把外部 `http/https` 链接交给 `@capacitor/browser`（`SFSafariViewController`），`mailto:` / `tel:` 与 Browser 失败回退交给 `SoluneLinkPlugin` 调用系统打开；同源 `target="_blank"` 留在应用内；`SoluneFilePlugin`（`MainViewController` 在 `capacitorDidLoad` 注册）通过系统文件导出面板保存下载文件，保存状态与弹窗生命周期收敛主线程、拒绝重复弹窗 / 窗口未就绪呈现，并处理交互式下拉取消（回调只完成一次并清理临时目录），取消时返回 `{saved:false}` 供 Web 端显示「已取消保存」且不重复下载；`MainViewController` 开启 WKWebView 返回 / 前进滑动手势；`openServerSettings` 仅信任 `capacitor://` 本地壳地址并通过 `location.replace` 避免旧服务器留在历史中；`AppDelegate` 设置 `.playback` 音频会话以配合后台音频声明。
- **离线错误恢复**：`server.errorPath: 'error.html'` 在服务器不可达或 HTTP 错误时显示本地错误页，展示当前服务器、一键重试或返回配置页切换服务器；Android 的本地 `localhost` 始终在白名单内。
- **原生体验**：Android 处理系统返回键（错误页最小化；普通页面 WebView 后退 → 否则最小化任务）、状态栏 / 导航栏墨夜配色、启动页与品牌图标（由 `assets/branding/icon-512.png` 生成）、屏幕安全区域适配；iOS 开启后台音频能力（`UIBackgroundModes: audio`）、深色状态栏与启动图 / 图标；Web 端提供 Media Session 锁屏 / 媒体键控制与离线提示，并修复移动端播放器顶栏布局、安全区与触控手势冲突。
- **安全设置**：Android `allowBackup=false`；Android 默认仅白名单本地 `localhost`（外部链接走系统浏览器）；为支持用户填写的局域网 HTTP 自托管地址，Android `usesCleartextTraffic=true` 与 iOS `NSAllowsArbitraryLoads=true` 均为全局生效，公网部署强烈建议使用 HTTPS。应用版本 `0.1.19`（`versionCode 20` / iOS `CURRENT_PROJECT_VERSION 20`），包名 `com.thzxxart.solune`，minSdk 22（Android 5.1）、targetSdk 34、iOS 部署目标 13.0。
- **前台日志**：`loggingBehavior: 'debug'`（仅 debug 构建输出 Capacitor 日志）。

## 目录

```
mobile/capacitor/
├── package.json / package-lock.json
├── capacitor.config.ts          # webDir 指向 ../../native/shell
├── android/                     # 已提交的 Android 工程（含动态配置 MainActivity）
└── ios/                         # 已提交的 iOS 工程（需要 macOS + Xcode 构建）
```

生成的 Web 资源（`android/app/src/main/assets/public`、`ios/App/App/public`）与 `capacitor.config.json` 不提交，不会随源码更新自动刷新；每次构建或发布前必须运行 `npx cap sync android` / `npx cap sync ios` 重新生成，避免打入旧版本资源。

## Android 构建

前置：Node 22+、JDK 17、Android SDK Platform 34 / Build-Tools 34.0.0。

```bash
cd mobile/capacitor
npm ci
npx cap sync android
cd android
./gradlew assembleDebug          # 调试 APK：app/build/outputs/apk/debug/app-debug.apk
# 发布请先配置签名 keystore，再执行 ./gradlew assembleRelease 或 bundleRelease
```

CI 在 Ubuntu runner 上安装 JDK 17 与 Android SDK 34 后执行 `testDebugUnitTest assembleDebug` 校验 Java / 资源 / Manifest 编译并上传 debug APK（含 `ServerUrlPolicyTest` 7 项 URL 策略单测，覆盖空白 / 控制字符 / 反斜杠 / 路径穿越边界，`DownloadPolicyTest` 3 项文件保存 / MIME 策略单测及 1 项 Capacitor 模板单元测试，共 11 项）；`release.yml` 在正式 tag 发布时解码 `ANDROID_KEYSTORE_BASE64` Secret 为 `ANDROID_KEYSTORE_FILE` 并配合 `ANDROID_KEYSTORE_PASSWORD` / `ANDROID_KEY_ALIAS` / `ANDROID_KEY_PASSWORD` 构建并签名发布 APK + AAB（`assembleRelease bundleRelease`），并用 `apksigner` 校验 APK、`jarsigner -verify`（校验输出 `jar verified.`）校验 AAB 签名；`app/build.gradle` 在缺少任一签名环境变量时于 `preReleaseBuild` 直接失败，不会静默产出未签名 release 包。正式 tag 缺失必需签名 Secrets 会失败；dry-run 未配置 `ANDROID_KEYSTORE_BASE64` 时会生成临时 keystore 验证整条签名构建链路（配置了正式凭据时则直接用正式 keystore）；若只配置了部分 Android 签名 Secrets（1–3 个），工作流会明确失败提示缺失项。

## iOS 构建（需 macOS）

前置：Xcode、CocoaPods、Node 22+。

```bash
cd mobile/capacitor
npm ci
npx cap sync ios
npx cap open ios
```

在 Xcode 中配置签名团队后构建 / 归档。`ios/App/Podfile` 已包含 `CapacitorBrowser` 插件，图标与启动图已替换为 Solune 品牌资源；`AppDelegate.swift` 中 `MainViewController` 注册 `SoluneFilePlugin` 与 `SoluneLinkPlugin` 插件并配置返回 / 前进滑动手势，`AppDelegate` 设置 `.playback` 音频会话。Linux 开发环境无法本地编译 iOS；CI 新增 macOS runner 的模拟器编译 Job（含 `Info.plist` 与会后台音频声明校验），`release.yml` 在配置 `IOS_CERTIFICATE_BASE64` / `IOS_CERTIFICATE_PASSWORD` / `IOS_PROVISIONING_PROFILE_BASE64` / `IOS_TEAM_ID` 后执行 `xcodebuild archive` + `-exportArchive` 产出签名 IPA，所需 Secrets 见 [`docs/发布指南.md`](../../docs/发布指南.md)。

## 说明

- 移动壳只负责原生容器、安全区域、导航与品牌资源，所有业务功能由 Solune 服务端与 Web 端提供。
- HLS 转码播放依赖系统 WebView 的 MSE 能力；Android 5.1+（minSdk 22）/ iOS 13+ 的现代 WebView 均可播放（建议使用较新的系统 WebView）。
- 真机请填写电脑的局域网 IP 或 HTTPS 域名；Android 模拟器访问宿主机使用 `http://10.0.2.2:8000`，iOS 模拟器使用 `http://127.0.0.1:8000`。
- 该目录的 Web 资源与后端资产回归、Playwright 原生壳测试、Rust/Android CI Job 共同校验。
