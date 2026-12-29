# 安全策略 · Security Policy

## 支持的版本

| 版本 | 是否接收安全更新 |
|---|---|
| 0.1.x | ✅（当前 0.1.25） |

## 报告漏洞

请**不要**通过公开 Issue 报告安全问题。请使用 GitHub 的私密漏洞报告功能（仓库 **Security → Report a vulnerability**），并尽量包含：

- 受影响的版本与部署方式；
- 复现步骤或概念验证；
- 可能的影响范围；
- 建议的修复方向（可选）。

我会在 72 小时内确认收到，并在修复发布后致谢（如你愿意）。

## 安全模型速览

- **进程内插件是受信任代码**：官方插件随仓库维护；第三方进程内插件能够执行任意 Python 代码，请在启用前审阅来源与权限声明。落盘插件可声明 `runtime = "process"` 在独立子进程 + JSON-RPC 中运行，支持 bubblewrap 命名空间沙箱（不可用时回退 POSIX rlimits + `no_new_privs` + 最小环境）。
- **权限声明**用于审阅与运行时兜底：插件出站 HTTP 受 `[permissions].net.outbound` 域名白名单限制（重定向逐跳校验，跨主机剥离凭据；`net.outbound_config` 仅放行管理员显式配置的 `http(s)` 主机）；插件数据库访问被限制在 `px_<plugin>_<hash>__` 前缀的命名空间内（哈希避免插件 ID 中 `.`/`-`/`_` 映射碰撞），词法校验会忽略字符串/注释并拒绝 `PRAGMA` / `ATTACH` / 多语句 / 括号表引用（含 `FROM ({p}notes, users)` 这类括号内逗号表列表）/ 跨命名空间 `RENAME` / 未使用 `{p}` 前缀的 `CREATE INDEX` / `DROP INDEX` 等绕过，并拒绝使用单引号字符串充当表名（SQLite DQS 兼容语法）。
- **令牌**：access token 为短时效 JWT（默认 12 小时）；refresh token 仅存哈希、单次使用并轮换，签发新令牌时清理已撤销 / 过期记录，浏览器通过 `HttpOnly` Cookie 保存；个人 API Key 仅存 SHA-256 哈希并记录最近使用时间。修改密码、管理员重置密码、禁用账号、删除用户与 CLI `create-admin` 重置均会删除该用户的全部 API Key 并撤销刷新令牌；WebSocket 连接时重新校验账号启用状态与当前角色，禁用 / 删除 / 角色变更 / 重置密码会立即关闭该用户的实时连接并失效未用票据。HLS 分片请求会再次校验会话与条目访问权限（含家长分级与受限媒体库）。可选自助注册 `POST /api/v1/auth/register` 仅在 `SOLUNE_ALLOW_REGISTRATION=true` 且已完成初始化后开放，只创建普通用户。
- **请求校验与错误响应**：`422 validation_error` 的 `details` 仅保留字段 `type` / `loc` / `msg`，不回显原始 `input` 或 `ctx`，避免登录 / 密码校验失败时把密码写入响应；未捕获异常返回通用 `internal_error` 并附带 `X-Request-Id`、`X-Content-Type-Options: nosniff`、`X-Frame-Options: SAMEORIGIN`、`Permissions-Policy` 与 `Referrer-Policy` 响应头。
- **元数据图片与代理 IP**：元数据 / 刮削图片下载默认拒绝内网、环回与 link-local 地址（`SOLUNE_ALLOW_PRIVATE_METADATA_IMAGES=false`），手动逐跳校验重定向目标并将 DNS 解析结果纳入校验；登录限流与审计日志只对 `SOLUNE_TRUSTED_PROXIES`（默认回环地址）来源读取 `X-Real-IP` / 最右不可信 `X-Forwarded-For`，防止客户端伪造来源绕过限流。
- **字幕与媒体路径**：外挂字幕读取统一解析到媒体根目录、在线字幕缓存目录或远程存储缓存根内，拒绝 `..` 与符号链接逃逸；字幕响应使用 `Cache-Control: private, no-cache`，翻译缓存指纹包含源字幕大小与纳秒级 mtime。
- **一键安装器隔离**：安装器只覆盖 / 卸载带有受管标记的配置文件（兼容旧版标记），拒绝符号链接、目录与未受管配置；所有配置通过 `mktemp` 原子写入（`.env` / `app.env` 600、compose / unit 644）；目录路径拒绝 `.` / `..` / `//`、受保护系统目录与数据 / 媒体重叠，systemd 路径使用字符白名单；管理员密码通过 stdin 传递（`create-admin --password-stdin`）不进入命令行参数或日志；`compose.override.yaml` 以 `-f` 显式合并且安装器永不修改。
- **密码**：Argon2id 哈希；登录端点内置按账号 + 对端地址的失败限流（5 次/5 分钟，失败跟踪表最多保留 512 个 key 并按最近失败时间清理过期项），登录/改密请求限制字段长度，初始化接口串行执行；公网部署仍建议在反向代理层启用额外限流并强制 HTTPS。
- **安全响应头**：全局响应携带 `X-Content-Type-Options: nosniff`、`X-Frame-Options: SAMEORIGIN`、`Permissions-Policy`（禁用摄像头 / 麦克风 / 定位）与 `Referrer-Policy`；生产环境仍建议在反向代理层启用 HTTPS / HSTS 与额外限流。
- **媒体文件**永远只读；管理侧删除媒体库不会触碰磁盘上的原始文件；公开分享页仅匿名展示公开媒体库中且年龄分级不高于 6 或未分级（`ageRating <= 6`）的片单条目，受限与超龄内容始终要求登录与访问权限。
- **原生壳**：Tauri 桌面壳进入设置页后仅锁定首次连接的服务器 origin，外部链接交给系统浏览器、同源新窗口留在应用内，远程页面不授予 Tauri IPC capability，设置页 CSP 为 `script-src 'self'`；初始化脚本只注入平台标识与受控的重配置动作 `window.__SOLUNE_SHELL__`，远程页面仍无法直接导航到本地 shell；Android 壳配置的服务 origin 与本地 `localhost` 可留在 WebView（`allowBackup=false`），其他外部链接交给系统浏览器，`SoluneNative` 桥的 `connect` / `clearLastUrl` / `getLastUrl` 仅接受本地设置或错误页调用，`openSetup` / `openExternal` / `saveFile` 仅接受当前服务器或本地页调用，服务器地址拒绝查询串 / 片段 / 非法端口与凭据并归一化，`saveFile` 限制文件名与 32 MiB 大小；iOS 壳因允许用户填写自托管局域网地址而放开 ATS，公网部署强烈建议 HTTPS，外部链接通过系统浏览器 / `SFSafariViewController` 打开，`SoluneFilePlugin` 仅通过系统文件导出面板保存数据。原生壳探测使用的 `/healthz` 仅返回 `status` 与 `version`，带 `Access-Control-Allow-Origin: *` 与 `Cache-Control: no-store`。
