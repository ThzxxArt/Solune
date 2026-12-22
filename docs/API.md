# API 参考（v1）

- Base URL：`/api/v1`
- 交互式文档（OpenAPI）：`/api/docs`　｜　OpenAPI JSON：`/api/openapi.json`
- 请求与响应均为 JSON（字幕接口返回 `text/vtt`，媒体流接口返回字节流）
- 字段命名：camelCase；时间：ISO 8601 UTC；时长：毫秒；排序键白名单由 `media.kind` 插件声明

## 1. 认证

支持两种凭据：

| 方式 | 用法 | 适用场景 |
|---|---|---|
| Bearer access token（JWT，默认 12 小时） | `Authorization: Bearer <token>` | Web / 原生客户端 / 第三方客户端 |
| 个人 API Key（`sl_...`） | `Authorization: Bearer sl_xxx` | 脚本、第三方播放器 |
| 媒体查询参数 | `?token=<access token 或 API key>` | `<img>`、`<video>`、字幕等无法带请求头的场景 |

刷新令牌：`POST /auth/refresh` 接受 body `{refreshToken}` 或浏览器 `HttpOnly` Cookie `solune_refresh`（单次使用、轮换）。`/auth/login`、`/auth/setup` 会在响应体返回 `{ accessToken, refreshToken, tokenType, expiresIn, user }` 并同时设置 Cookie。

### 错误格式

```json
{ "error": { "code": "not_playable", "message": "该条目暂无可播放的文件", "request_id": "…" } }
```

| HTTP | 常见 `code` |
|---|---|
| 400 | `invalid_password` |
| 401 | `unauthorized`、`invalid_credentials`、`invalid_refresh_token` |
| 403 | `forbidden`、`account_disabled` |
| 404 | `not_found`、`library_not_found`、`collection_not_found`、`file_missing`、`room_not_found`、`session_not_found` |
| 409 | `already_initialized`、`username_taken`、`not_cancellable` |
| 422 | `validation_error`、`unknown_kind`、`invalid_path`、`invalid_kind`、`invalid_mark`、`invalid_name`、`not_playable`、`last_admin`、`cannot_disable_self` |

## 2. 认证与个人

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/auth/status` | 公开 | `{ setupRequired, allowRegistration, siteName, version }` |
| POST | `/auth/setup` | 公开（仅首次） | 创建管理员并登录：`{ username, password, displayName? }` |
| POST | `/auth/login` | 公开 | `{ username, password, deviceName? }` |
| POST | `/auth/refresh` | 刷新令牌 | 轮换刷新令牌并返回新令牌对 |
| POST | `/auth/logout` | 任意 | 撤销刷新令牌并清除 Cookie |
| GET | `/auth/me` | 登录 | `{ user, permissions: { isAdmin }, server }` |
| PATCH | `/auth/me` | 登录 | 修改 `displayName`、合并 `preferences`（如 `theme: "dark" \| "light"`、`autoplayNext: true \| false`） |
| POST | `/auth/me/password` | 登录 | `{ currentPassword, newPassword }` → 撤销旧会话并返回新令牌 |
| GET / POST | `/auth/me/api-keys` | 登录 | 列出 / 创建个人 API Key（密钥仅创建时返回一次） |
| DELETE | `/auth/me/api-keys/{id}` | 登录 | 删除 API Key |

## 3. 浏览与条目

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/libraries` | 用户可见媒体库列表与全部 `kinds`（由 `media.kind` 插件提供） |
| GET | `/libraries/{id}` | 媒体库详情 + 筛选项 `filters: { genres, yearMin, yearMax }` |
| GET | `/libraries/{id}/items` | 列表：`sort=recent\|title\|rating\|year\|updated`、`genre`、`year_from`、`year_to`、`q`、`page`、`page_size`（≤100） |
| GET | `/items/{id}` | 条目详情（包含 `files`、`cast`、`children`、`progress`、`favorite`、`series`/`season` 上下文） |
| GET | `/items/{id}/children` | 子项分页（相册图片、长剧集列表） |
| GET | `/items/{id}/similar` | 相似推荐；由 `recommend.similar` 扩展点打分 |
| POST / DELETE | `/items/{id}/favorite` | 收藏 / 取消收藏 |
| GET | `/me/home` | 首页聚合：`{ hero, continueWatching, recentlyAdded, libraries, favorites }` |
| GET | `/me/history` | 播放历史（分页） |
| GET | `/me/favorites` | 我的收藏（分页） |

`Item` 关键字段：`id, kind, title, originalTitle, year, poster, backdrop, rating, ratings, genres, tags, overview, durationMs, libraryId, seriesId, parentId, seasonNumber, episodeNumber, airDate, extra, status, progress, favorite, playable, files, cast, children, childrenTotal, library, series, season`。

`poster` / `backdrop` 是内容哈希，拼接 `/api/v1/media/images/{hash}?size=sm|md|lg|orig&token=…` 获取；图片条目的 `poster` 形如 `file:<fileId>`，对应 `/api/v1/media/photos/{fileId}?size=…&token=…`。

### 3.1 片单 / 合集（`/me/collections`，登录用户）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/me/collections?itemId=` | 我的片单列表（含条目摘要、封面、`itemCount`；传 `itemId` 时每个片单带 `contains` 布尔值） |
| POST | `/me/collections` | 新建片单 `{ name, description?, isPublic? }` → `{ collection }` |
| GET | `/me/collections/{id}` | 片单详情（只能访问自己的片单） |
| PATCH | `/me/collections/{id}` | 修改 `name` / `description` / `isPublic` |
| DELETE | `/me/collections/{id}` | 删除片单（不会删除作品本身） |
| POST | `/me/collections/{id}/items` | 加入条目 `{ itemId }`（重复加入幂等，按位置排序） |
| DELETE | `/me/collections/{id}/items/{itemId}` | 从片单移除条目 |

### 3.2 跳过片头片尾（`/items/{id}/skip-marks`，按用户存储）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/items/{id}/skip-marks` | `{ targetId, intro: { startMs, endMs } \| null, outro: … \| null }` |
| PUT | `/items/{id}/skip-marks/{intro\|outro}` | `{ startMs, endMs }`（`endMs > startMs`；upsert） |
| DELETE | `/items/{id}/skip-marks/{intro\|outro}` | 清除该标记 |

剧集（`*.episode`）的标记统一归属到所属剧集（`targetId` 为剧集 ID），因此同剧所有剧集自动继承；电影、短视频、综艺等条目按自身存储。

## 4. 搜索

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/search?q=&kind=&limit=&offset=` | 统一搜索（标题、别名、简介、类型、标签、演员/导演；支持拼音全拼/首字母与繁体） |
| GET | `/search/suggest?q=&limit=` | 搜索联想（仅顶层条目） |

检索实现：SQLite FTS5（`media_fts` 存 jieba 搜索模式分词，`media_fts_py` 以 trigram 存全拼与首字母）+ `LIKE` 子串兜底 + OpenCC `t2s` 繁简归一。

## 5. 播放

### 5.1 决策 `POST /playback/decide`

请求：

```json
{
  "itemId": "…",
  "capabilities": {
    "containers": ["mp4", "webm"],
    "videoCodecs": ["h264", "vp9", "av1"],
    "audioCodecs": ["aac", "mp3", "opus", "vorbis", "flac", "wav"],
    "hls": true,
    "maxWidth": 3840,
    "maxHeight": 1080,
    "bandwidthKbps": 25000
  },
  "preferences": { "quality": "auto" }
}
```

- `itemId` 可以是电影、单集、整季、整部剧、专辑：服务端会解析到「下一个该播的条目」（剧集按观看进度选择下一集或继续当前集）。
- `fileId` 可直接指定某个版本文件（优先级高于 `itemId`）。

响应（节选）：

```json
{
  "itemId": "…", "fileId": "…",
  "mode": "transcode",
  "reasons": [
    { "code": "video_codec_unsupported", "detail": "源视频编码 h265 不在客户端支持列表内" },
    { "code": "quality_profile", "detail": "转码档位 720p 流畅（2800 kbps）" }
  ],
  "container": "mkv", "videoCodec": "hevc", "audioCodec": "aac", "hasVideo": true,
  "profile": { "id": "720p", "label": "720p 流畅", "maxHeight": 720, "maxrateKbps": 2800 },
  "url": "/api/v1/media/hls/{playbackId}/{token}/index.m3u8",
  "playbackId": "…", "token": "…",
  "subtitles": [
    { "id": "…", "language": "zh-Hans", "title": "…", "format": "vtt", "default": true, "external": true, "url": "/api/v1/media/subtitles/{streamId}?token=…" }
  ],
  "progress": { "positionMs": 0, "durationMs": 0, "percent": 0, "finished": false },
  "next": { "id": "…", "title": "第 2 集", "kind": "series.episode" },
  "source": { "width": 1920, "height": 1080, "durationMs": 0, "container": "mkv", "videoCodec": "hevc", "audioCodec": "aac" }
}
```

决策顺序：

| 条件 | `mode` | 实际行为 |
|---|---|---|
| 容器、视频编码、音频编码均被客户端支持且分辨率不超限 | `direct` | 直链 `GET /media/files/{id}/stream?token=…`（HTTP Range） |
| 视频编码兼容但容器或音频不兼容 | `remux` | ffmpeg `-c:v copy`（音频不兼容时 `-c:a aac`）输出 fMP4 HLS |
| 视频编码不兼容或分辨率超限 | `transcode` | 优先使用探测到的硬件编码器（NVENC / QSV / AMF / VideoToolbox），失败或不可用时自动回退 `libx264` + AAC，输出 fMP4 HLS 并按档位限高限码率 |

- 转码档位：内置 `auto` / `1080p` / `720p` / `480p`，插件可通过 `transcode.profile` 覆盖或新增；`preferences.quality` 指定档位（`auto` 会结合带宽估算与源分辨率选择）。
- 硬件加速：启动时执行 `detect_hardware` 探测可用编码器；`GET /admin/system` 与 `/admin/overview` 的 `hardware` 字段返回 `{ encoder, name, acceleration, hardware, availableEncoders }`。
- 转码/重封装会话在空闲 `transcode_idle_seconds`（默认 60 秒）后自动回收，目录为 `<data_dir>/transcodes/{playbackId}`。
- 直链 URL 中的 `token` 是当前登录凭据；HLS 清单内的分片 URI 为相对路径，自动继承路径中的会话 token。

### 5.2 进度与其它

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/playback/progress` | `{ itemId, fileId?, positionMs, durationMs?, finished? }` → `{ progress }`；`finished` 首次置真时 `playCount + 1`；同时刷新该用户活跃转码会话的心跳 |
| POST | `/playback/sessions/{id}/stop` | 停止转码/重封装会话并清理临时文件（本人或管理员） |
| GET | `/playback/profiles` | 可用转码档位列表 |

## 6. 媒体流

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/media/files/{fileId}/stream?token=` | 原始文件直链，支持单区间 `Range`（206 / 416） |
| GET | `/media/hls/{sessionId}/{token}/index.m3u8` | HLS 主清单（`application/vnd.apple.mpegurl`） |
| GET | `/media/hls/{sessionId}/{token}/{init.mp4\|seg_00001.m4s…}` | fMP4 初始化段与媒体分片（只允许白名单文件名） |
| GET | `/media/subtitles/{streamId}?token=` | 字幕转 WebVTT（外挂 SRT/ASS/VTT 直接转换；内封字幕通过 ffmpeg 提取并缓存） |
| GET | `/media/images/{hash}?size=sm\|md\|lg\|orig&token=` | 内容寻址图片（不可变缓存） |
| GET | `/media/photos/{fileId}?size=sm\|md\|lg\|orig&token=` | 图片库原图 / 按需生成的缩略图 |

所有媒体接口都支持 `Authorization` 头或 `?token=` 查询参数（HLS 路径内 token 例外，仅校验会话）。

## 7. 实时通道（WebSocket）

1. `POST /ws/ticket` → `{ ticket, expiresIn: 60 }`（一次性，60 秒有效）；
2. 连接 `/api/v1/ws?ticket=<ticket>`（支持 `ws://` / `wss://`，同源）；
3. 服务端推送：`{ "type": "event", "event": "job.updated", "payload": {…} }`。

转发的事件：`job.updated`、`library.scanned`、`item.imported`、`item.metadata.updated`、`playback.started`、`playback.stopped`、`playback.sync`。客户端可发送 `ping` 收到 `{"type":"pong"}`。

### 7.1 一起看 Watch Party

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/party` | 创建放映厅 `{ itemId }` → `{ room }`（含 `roomId`、`hostId`、`itemId`、`members`、`chats`） |
| GET | `/party/{roomId}` | 查询房间快照（房间不存在 → 404 `room_not_found`） |
| WS | `/party/{roomId}/ws?ticket=<ticket>` | 加入房间；ticket 通过 `POST /ws/ticket` 获取，一次性 60 秒有效 |

WebSocket 消息（JSON 文本帧）：

| 方向 | 消息 | 说明 |
|---|---|---|
| 客户端 → 服务端 | `{ "type": "control", "action": "play"\|"pause"\|"seek", "positionMs": 12345 }` | 仅房主有效；其他成员发送会收到 `error`（`code: "not_host"`） |
| 客户端 → 服务端 | `{ "type": "chat", "text": "…" }` | 发送聊天消息（最长 300 字） |
| 客户端 → 服务端 | `{ "type": "sync_request" }` / `{ "type": "ping" }` | 请求当前同步状态 / 心跳 |
| 服务端 → 客户端 | `{ "type": "state", roomId, itemId, hostId, members, chats, positionMs, paused, at }` | 加入房间后的完整快照 |
| 服务端 → 客户端 | `{ "type": "sync", roomId, itemId, hostId, positionMs, paused, at, by? }` | 房主播放 / 暂停 / 跳转时广播（`at` 为毫秒时间戳，客户端据此外推进度）；`sync_request` 的响应 |
| 服务端 → 客户端 | `{ "type": "members", hostId, members }` | 成员加入 / 离开 |
| 服务端 → 客户端 | `{ "type": "chat", userId, name, text, at? }` | 聊天消息广播 |
| 服务端 → 客户端 | `{ "type": "error", code, message }` | 错误（如 `invalid_action` / `not_host`） |

房主断开或离开后放映厅结束；前端在 `?party=<roomId>` 参数下自动调用 `sync_request` 并跟随房主同步播放、暂停与进度。

## 8. 插件与前端扩展

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/plugins/ui` | 登录 | 已启用 UI 插件的远程模块入口、样式、插槽，以及主题令牌 `{ plugins: [...], themes: [...] }` |
| GET | `/plugins/{pluginId}/ui/{path}` | 公开 | 插件前端静态资源（ES module 无法附加 Authorization 头，故公开且只读托管） |
| * | `/plugins/{pluginId}/{prefix}/…` | 由插件路由决定 | 插件通过 `ctx.include_router` 注册的 API |

## 9. 管理接口（`/api/v1/admin/*`，需要管理员）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/admin/overview` | 仪表盘聚合数据：统计、媒体库分布、最近入库、活跃会话、任务、插件概况、系统健康 |
| GET / POST | `/admin/libraries` | 列表（含 `paths`、`scanJob`） / 新建 `{ name, kind, paths: [{ rootPath, exclude? }], options? }` |
| PATCH / DELETE | `/admin/libraries/{id}` | 更新名称/路径（移除的路径下文件会被标记缺失） / 删除媒体库（不删磁盘文件） |
| POST | `/admin/libraries/{id}/scan` | `{ full?: false }` → `{ jobId, job }`（按 libraryId 去重） |
| GET | `/admin/storages` | 存储后端实例（当前为内置本地存储） |
| GET | `/admin/review` | 待确认队列：条目 + 文件 + 候选（含外部海报 URL） |
| POST | `/admin/items/{id}/match` | `{ candidateId }` → 手动应用候选（`force=True`） |
| POST | `/admin/items/{id}/ignore` | 忽略待确认（条目按文件名信息就绪） |
| POST | `/admin/items/{id}/enrich` | 强制重新搜索并应用最佳候选 |
| PATCH | `/admin/items/{id}` | 手动编辑 `title/originalTitle/year/overview/genres/tags/locked` |
| GET | `/admin/items` | 条目查询（`q`、`status`、分页） |
| GET / POST | `/admin/users` | 用户列表 / 新建 `{ username, password, displayName?, role }` |
| PATCH / DELETE | `/admin/users/{id}` | 修改昵称/角色/禁用/重置密码、删除（含最后一名管理员与自身保护） |
| GET | `/admin/plugins` | 插件清单、状态、权限、能力、配置 Schema、扩展点注册表 |
| POST | `/admin/plugins/reload` | 重新扫描插件源（新落盘插件默认停用） |
| POST | `/admin/plugins/{id}/enable\|disable\|restart` | 热启停 / 重启，返回最新插件条目 |
| PUT | `/admin/plugins/{id}/config` | 保存配置并热重启插件：`{ config: {…} }` |
| GET | `/admin/jobs` | 任务列表：`status`、`type`、分页 |
| GET | `/admin/jobs/{id}` | 单个任务 |
| POST | `/admin/jobs/{id}/cancel` / `retry` | 取消 / 重新排队（`failed`、`cancelled` 可重试） |
| GET | `/admin/system` | 版本、Python、ffmpeg 可用性、硬件编码器 `hardware`、数据目录、缓存大小、扩展点列表、任务类型 |
| GET | `/admin/audit-logs` | 审计日志（分页） |

管理写操作会记录到 `audit_logs`（`auth.login`、`library.create/update/delete/scan`、`item.match/ignore/enrich/update`、`user.*`、`plugin.*`、`job.cancel/retry`）。

## 10. 快速上手（curl）

```bash
# 1. 初始化管理员并保存令牌
TOKEN=$(curl -s -X POST http://127.0.0.1:8000/api/v1/auth/setup \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"solune-admin-123","displayName":"站长"}' | jq -r .accessToken)

# 2. 创建电影库并扫描
LIB=$(curl -s -X POST http://127.0.0.1:8000/api/v1/admin/libraries \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"电影","kind":"movie","paths":[{"rootPath":"/media/movies"}]}' | jq -r .library.id)
curl -s -X POST http://127.0.0.1:8000/api/v1/admin/libraries/$LIB/scan \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{}' | jq .

# 3. 查询首页与搜索（拼音首字母）
curl -s "http://127.0.0.1:8000/api/v1/search?q=rzdf" -H "Authorization: Bearer $TOKEN" | jq '.items[].title'
```
