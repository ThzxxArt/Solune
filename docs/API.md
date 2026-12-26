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

- `422 validation_error` 的 `details` 仅包含每个错误的 `type` / `loc` / `msg`，**不回显原始 `input` 或 `ctx`**，避免登录 / 密码校验失败时把凭据写回响应。
- 未捕获异常返回 `500 internal_error`（含 `request_id`），并附带 `X-Request-Id`、`X-Content-Type-Options: nosniff`、`X-Frame-Options: SAMEORIGIN`、`Permissions-Policy: camera=(), microphone=(), geolocation=()` 与 `Referrer-Policy: strict-origin-when-cross-origin`。
- 条目访问校验在所属媒体库记录缺失时按拒绝处理（fail-closed），不会把孤立条目暴露给无权限用户。

| HTTP | 常见 `code` |
|---|---|
| 400 | `invalid_password` |
| 401 | `unauthorized`、`invalid_credentials`、`invalid_refresh_token` |
| 403 | `forbidden`、`account_disabled`、`registration_disabled` |
| 404 | `not_found`、`library_not_found`、`collection_not_found`、`file_missing`、`room_not_found`、`session_not_found`、`subtitle_not_found` |
| 409 | `already_initialized`、`username_taken`、`setup_required`、`not_cancellable`、`not_retryable` |
| 422 | `validation_error`、`unknown_kind`、`invalid_path`、`duplicate_path`、`storage_in_use`、`invalid_kind`、`invalid_mark`、`invalid_name`、`not_playable`、`not_a_series`、`last_admin`、`cannot_disable_self`、`cannot_demote_self`、`subtitle_unsupported`、`translate_unavailable`、`invalid_action`、`invalid_year_range`、`invalid_preferences`、`invalid_locked`、`invalid_user`、`api_key_limit`、`market_error` |
| 429 | `too_many_attempts` |
| 502 | `subtitle_download_failed`、`translate_failed`、`cast_failed`、`market_unavailable` |

## 2. 认证与个人

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/auth/status` | 公开 | `{ setupRequired, allowRegistration, siteName, version }` |
| POST | `/auth/setup` | 公开（仅首次） | 创建管理员并登录：`{ username, password, displayName? }` |
| POST | `/auth/register` | 公开（需 `allowRegistration`） | 自助注册普通用户：`{ username, password, displayName? }` → 返回令牌对与用户；未开放 403 `registration_disabled`，未初始化 409 `setup_required`，用户名冲突 409 `username_taken`；初始化前不会绕过 `/auth/setup` |
| POST | `/auth/login` | 公开 | `{ username, password, deviceName? }`；同账号 / 同来源 5 次失败 / 5 分钟返回 429 `too_many_attempts` |
| POST | `/auth/refresh` | 刷新令牌 | 轮换刷新令牌并返回新令牌对 |
| POST | `/auth/logout` | 任意 | 撤销刷新令牌并清除 Cookie |
| GET | `/auth/me` | 登录 | `{ user, permissions: { isAdmin }, server }` |
| PATCH | `/auth/me` | 登录 | 修改 `displayName`、合并 `preferences`（仅接受 `theme: "dark" \| "light"`、`autoplayNext`、`tvMode`、`onboardingDone` 布尔值、`language: "zh-CN" \| "en"`、`parentalMaxAge: 0–21` 整数；未知键/类型错误/越界返回 422 `invalid_preferences`） |
| POST | `/auth/me/password` | 登录 | `{ currentPassword, newPassword }` → 撤销该用户全部旧刷新令牌、删除其全部个人 API Key、断开该用户全部 WebSocket 与一起看连接并返回新令牌对（无状态 JWT access token 在有效期届满前仍可用） |
| GET / POST | `/auth/me/api-keys` | 登录 | 列出 / 创建个人 API Key（密钥仅创建时返回一次；名称去除首尾空白后不能为空，否则 422 `invalid_name`；每个账号最多 50 个，超出返回 422 `api_key_limit`） |
| DELETE | `/auth/me/api-keys/{id}` | 登录 | 删除 API Key |

请求字段限制：登录 `username` ≤ 64、`password` ≤ 128、`deviceName` ≤ 120；修改密码 `currentPassword` ≤ 128、`newPassword` 8–128；初始化/管理员创建用户沿用用户名 3–32、密码 8–128。超限返回 `422 validation_error`。

## 3. 浏览与条目

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/libraries` | 用户可见媒体库列表与全部 `kinds`（由 `media.kind` 插件提供） |
| GET | `/libraries/{id}` | 媒体库详情 + 筛选项 `filters: { genres, yearMin, yearMax }` |
| GET | `/libraries/{id}/items` | 列表：`sort=recent\|title\|rating\|year\|updated`、`genre`、`year_from`、`year_to`、`q`、`page`、`page_size`（≤100）；`year_from=0` 合法，`year_from < 0` 或大于 `year_to` 返回 422 `invalid_year_range` |
| GET | `/items/{id}` | 条目详情（包含 `files`、`cast`、`children`、`progress`、`favorite`、`series`/`season` 上下文） |
| GET | `/items/{id}/children` | 子项分页（`page` / `page_size` / 可选 `offset` 覆盖偏移；相册图片、长剧集列表等；返回 `items,total,page,pageSize,offset`） |
| GET | `/items/{id}/similar` | 相似推荐；由 `recommend.similar` 扩展点打分 |
| POST / DELETE | `/items/{id}/favorite` | 收藏 / 取消收藏 |
| GET | `/me/home` | 首页聚合：`{ hero, continueWatching, recentlyAdded, libraries, favorites }` |
| GET | `/me/history` | 播放历史（分页；按媒体库可见性与家长分级过滤） |
| GET | `/me/favorites` | 我的收藏（分页） |
| GET | `/items/{id}/share-poster?template=classic\|cinema\|minimal\|aurora&accent=%23RRGGBB` | 生成 1080×1440 分享海报（JPEG，支持 `?token=` 以便 `<img>` / `<a download>`；`template` 与 `accent` 可自定义模板与强调色） |
| GET | `/posters/templates` | 海报模板列表 `{ items: [{ id, label, description }] }` |
| GET | `/items/{id}/danmaku?refresh=` | 聚合弹幕提供方返回 `{ itemId, comments: [{ time, mode, color, text }], count, providers, cached }`（按条目与提供方集合缓存 10 分钟；全部提供方故障时不缓存空结果，若已有可用快照则继续返回快照） |

`Item` 关键字段：`id, kind, title, originalTitle, year, poster, backdrop, rating, ratings, genres, tags, overview, durationMs, libraryId, seriesId, parentId, seasonNumber, episodeNumber, airDate, extra, externalIds, status, progress, favorite, playable, files, cast, children, childrenTotal, library, series, season`。`externalIds` 为归一化后的外部 ID 映射（`imdb` / `tvdb` / `tmdb` / `nfo` 等 provider 键）；音乐专辑 `extra.trackCount` 与相册 `extra.photoCount` 为扫描同步的子项数量（兼容旧 `photo_count` / `track_count` 输出）。

`poster` / `backdrop` 是内容哈希，拼接 `/api/v1/media/images/{hash}?size=sm|md|lg|orig&token=…` 获取；图片条目的 `poster` 形如 `file:<fileId>`，对应 `/api/v1/media/photos/{fileId}?size=…&token=…`。

元数据结果清洗：`overview` 最多保留 50,000 字符；`extra` 丢弃以 `_` 开头的键、将 NaN/Inf 转为 null、字符串截断至 2,000 字符、列表 / 对象最多保留 100 项（嵌套深度 4）；`ratings` 只保留有限且限定在 0–10 的数值；`age_rating` 在 `force=True` 时可覆盖已有分级（仍受字段锁保护）。刮削候选写入时若本轮无新候选，会保留已有待确认候选不被清空。

### 3.1 片单 / 合集（`/me/collections`，登录用户）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/me/collections?itemId=` | 我的片单列表（含条目摘要、封面、`itemCount`；传 `itemId` 时每个片单带 `contains` 布尔值） |
| POST | `/me/collections` | 新建片单 `{ name, description?, isPublic? }` → `{ collection }` |
| GET | `/me/collections/{id}` | 片单详情（返回全部可见条目，导出/分享页同样不再截断） |
| PATCH | `/me/collections/{id}` | 修改 `name` / `description` / `isPublic`（`isPublic` 仅创建者可修改，协作者修改返回 403） |
| DELETE | `/me/collections/{id}` | 删除片单（不会删除作品本身） |
| POST | `/me/collections/{id}/items` | 加入条目 `{ itemId }`（重复加入幂等，按 `position` 排序；新条目位置取当前最大值 + 1，从 0 递增） |
| DELETE | `/me/collections/{id}/items/{itemId}` | 从片单移除条目 |
| POST | `/me/collections/{id}/share` | 开启公开分享（返回 `shareToken` 与 `sharePath: /shared/collections/{token}`；重复调用会轮换 token） |
| DELETE | `/me/collections/{id}/share` | 关闭分享（旧链接立即失效） |
| GET | `/me/collections/{id}/export` | 导出 JSON：`{ format: "solune.collection", version: 1, name, description, items: [{ itemId, title, kind, year }] }` |
| POST | `/me/collections/import` | 导入 JSON 创建新片单：`{ name, description?, items: [{ itemId?, title, kind?, year? }] }`；优先按 `itemId` 匹配，否则按标题/类型/年份匹配；返回 `{ collection, matched, itemsTotal }` |
| GET / POST | `/me/collections/{id}/collaborators` | 列出 / 邀请协作者（`{ username }`；仅创建者） |
| DELETE | `/me/collections/{id}/collaborators/{userId}` | 移除协作者（仅创建者） |

协作与权限：协作者（`role: "editor"`）可在「我的片单」看到该片单、修改名称/描述、加入或移除条目，但不能修改 `isPublic`；只有创建者（`role: "owner"`）可以删除片单、管理协作者、切换公开/分享状态与分享链接。公开分享页面通过无鉴权接口 `GET /shared/collections/{token}` 读取，仅返回公开媒体库中且年龄分级不高于 6 或未分级（`ageRating <= 6`）的条目。

### 3.2 跳过片头片尾（`/items/{id}/skip-marks`，按用户存储）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/items/{id}/skip-marks` | `{ targetId, intro: { startMs, endMs } \| null, outro: …, suggested: { intro, outro }, auto: { intro, outro } }` |
| POST | `/items/{id}/skip-marks/auto?refresh=` | 自动探测片头片尾：解析 ffprobe 章节（`Opening` / `片头` / `Ending` / `片尾` 等）或对多集音频指纹对齐（Goertzel 频带能量），返回缓存结果与 `detection: { intro, outro, episodes, notes }` |
| PUT | `/items/{id}/skip-marks/{intro\|outro}` | `{ startMs, endMs }`（`endMs > startMs`；upsert） |
| DELETE | `/items/{id}/skip-marks/{intro\|outro}` | 清除该标记 |

- 剧集（`*.episode`）的标记统一归属到所属剧集（`targetId` 为剧集 ID），因此同剧所有剧集自动继承；电影、短视频、综艺等条目按自身存储。
- `suggested` 为**推荐建议**：当自己没有某类标记时，优先使用其他用户在同一剧集/条目上保存的标记（中位数，`source: "community"`，带 `count` 人数）；否则使用已缓存的自动探测结果（`source: "chapters"` 或 `"fingerprint"`，`count` 为分析集数）。`auto` 始终单独返回自动探测缓存。

### 3.3 追更订阅（`/me/subscriptions`，登录用户）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/me/subscriptions` | 我追更的剧集列表：`{ items: [{ id, seriesId, series, createdAt }], total }` |
| GET | `/me/subscriptions/{seriesId}` | 查询是否已追更：`{ seriesId, subscribed }` |
| POST | `/me/subscriptions` | 追更 `{ seriesId }`（幂等；仅允许剧集类顶层条目，非剧集返回 422 `not_a_series`） |
| DELETE | `/me/subscriptions/{seriesId}` | 取消追更 |

扫描入库时若发现已追更剧集的新剧集（`*.episode`），内核会发布 `episode.imported` 与 `watchlist.new_episode` 事件（payload 含 `seriesId / episodeId / seriesTitle / episodeTitle / seasonNumber / episodeNumber / userIds / libraryId`），`notify.webhook`、`notify.bark`、`notify.wecom` 等通知渠道可订阅。

### 3.4 访问控制与家长分级

- 媒体库 `visibility`: `public`（默认）或 `restricted`；`restricted` 媒体库仅管理员与 `allowedUserIds` 中的用户可见（在 `/libraries`、浏览、条目详情、搜索、播放决策、一起看、片单条目、首页与历史中统一过滤）。
- 条目 `ageRating`: `0`（未分级）或 6 / 12 / 16 / 18 等；用户在 `PATCH /auth/me` 的 `preferences.parentalMaxAge` 设置家长分级上限（`0` 表示不限制，管理员不受限制）。分集、季、曲目、相册图片继承所属剧集/父级条目的最高分级；超过上限的条目在列表、详情、搜索、首页、播放、收藏、片单与历史中不可见。
- 管理侧通过 `PATCH /admin/libraries/{id}` 设置 `visibility` / `allowedUserIds`，通过 `PATCH /admin/items/{id}` 设置 `ageRating`。

### 3.5 子路径部署（`SOLUNE_BASE_PATH`）

设置 `SOLUNE_BASE_PATH=/solune` 后，用户侧、管理侧、API、Cookie `Path`、PWA `manifest`、静态资源与 WebSocket 都可在子路径下访问；反向代理既可以保留前缀转发 `/solune/api/v1/...`，也可以剥离前缀转发 `/api/v1/...`。访问根路径 `/` 会 307 重定向到配置的前缀，`/healthz` 在前缀内外都可用。后端注入到 HTML 的 `window.__SOLUNE_CONFIG__ = { basePath, adminPath, version }` 驱动前端 `withBase()`、路由 `base`、API 基地址与运行时版本显示。前缀只允许字母、数字、点、下划线、短横线、`~` 与 `/`，拒绝 `..` 与 `//` 等异常段；非法配置会在启动时直接报错。

## 4. 搜索

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/search?q=&kind=&limit=&offset=` | 统一搜索（标题、别名、简介、类型、标签、演员/导演；支持拼音全拼/首字母与繁体）→ `{ query, items, total, limit, offset, hasMore }`；先按访问权限过滤再填充结果配额，候选窗口按需扩大 |
| GET | `/search/suggest?q=&limit=` | 搜索联想（仅顶层条目，同样在过滤后补足可见结果） |
| POST | `/search/assistant` | 自然语言搜索 `{ q, limit? }` → `{ query, interpretation: { provider, keywords, kinds, genres, yearFrom, yearTo, explanation }, items, total, hasMore }`；`total` 为合并去重后的真实候选总数、`hasMore` 表示是否超过 `limit`；已启用 AI 插件（`search.assistant`）时由模型解析，否则使用内置本地关键词/类型/年份启发式；插件返回值只要包含 `keywords` / `kinds` / `genres` / `yearFrom` / `yearTo` 任一字段即被接受并统一归一化（关键词 / 类型 / 标签列表、年份区间排序与解释长度上限）；解析出的类型/类型标签/年份与访问权限在检索阶段共同应用 |

检索实现：SQLite 下使用 FTS5（`media_fts` 存 jieba 搜索模式分词，`media_fts_py` 以 trigram 存全拼与首字母）；PostgreSQL 下自动启用适配层（普通表 + `to_tsvector('simple', text)` GIN 索引 + `to_tsquery` 排序，拼音列前缀索引），`ensure_fts` 按方言选择 DDL；统一再以 `LIKE` 子串兜底（同时匹配 JSON `aliases` 列中 Unicode 转义形式）与 OpenCC `t2s` 繁简归一。受限媒体库与家长分级隐藏的条目不会占用可见结果名额，`hasMore` 表示扫描窗口内是否仍有更多已索引匹配。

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
    { "id": "…", "language": "zh-Hans", "title": "…", "format": "ass", "ass": true, "default": true, "external": true, "url": "/api/v1/media/subtitles/{streamId}?token=…", "assUrl": "/api/v1/media/subtitles/{streamId}?format=ass&token=…" }
  ],
  "progress": { "positionMs": 0, "durationMs": 0, "percent": 0, "finished": false },
  "next": { "id": "…", "title": "第 2 集", "kind": "series.episode" },
  "source": { "width": 1920, "height": 1080, "durationMs": 0, "container": "mkv", "videoCodec": "hevc", "audioCodec": "aac" }
}
```

决策顺序：

| 条件 | `mode` | 实际行为 |
|---|---|---|
| 容器、视频编码、音频编码均被客户端支持且分辨率不超限（同时校验客户端 `maxWidth` 与 `maxHeight`） | `direct` | 直链 `GET /media/files/{id}/stream?token=…`（HTTP Range） |
| 视频编码兼容但容器或音频不兼容（且分辨率未超限） | `remux` | ffmpeg `-c:v copy`（音频不兼容时 `-c:a aac`）输出 fMP4 HLS |
| 视频编码不兼容或分辨率超限（分辨率限制优先于 remux） | `transcode` | 优先使用探测到的硬件编码器（NVENC / QSV / AMF / VAAPI / VideoToolbox），失败或不可用时自动回退 `libx264` + AAC，输出 fMP4 HLS 并按档位限高限码率 |

- 转码档位：内置 `auto` / `1080p` / `720p` / `480p`，插件可通过 `transcode.profile` 覆盖或新增；`preferences.quality` 指定档位（`auto` 会结合带宽估算、源宽高与客户端 `maxWidth` / `maxHeight` 选择）。
- 缩放：源分辨率超过档位高度或客户端 `maxWidth` / `maxHeight` 上限时按源宽高比计算偶数输出尺寸（`scale=W:H`，同时满足高度与宽度上限）；非正 `maxWidth` / `maxHeight` 会被归一化，避免生成非法缩放参数。
- 硬件加速：启动时执行 `detect_hardware` 探测可用编码器并逐个实测，VA-API 使用 `SOLUNE_HWACCEL_DEVICE`（默认 `/dev/dri/renderD128`）；`GET /admin/system` 与 `/admin/overview` 的 `hardware` 字段返回 `{ encoder, name, acceleration, hardware, availableEncoders }`。
- 转码/重封装会话受 `SOLUNE_TRANSCODE_MAX_CONCURRENT` 并发槽位限制（超出会排队等待），在空闲 `transcode_idle_seconds`（默认 60 秒）后自动回收，目录为 `<data_dir>/transcodes/{playbackId}`。`GET /admin/system` 的 `transcode` 返回 `{ maxConcurrent, active, queued, sessions: [{ sessionId, state, mode, encoder, profileId, pid, elapsedSeconds, cpuSeconds, segments, bytes }] }`，按会话统计编码器负载与分片输出。
- 直链 URL 中的 `token` 是当前登录凭据；HLS 清单内的分片 URI 为相对路径，自动继承路径中的会话 token。

### 5.2 进度与其它

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/playback/progress` | `{ itemId, fileId?, positionMs, durationMs?, finished? }` → `{ progress }`；并发首次写入与重复写入使用方言原子 upsert；`finished` 首次由 false 置真时 `playCount + 1`（已为 true 时重复上报不重复计数）；同时刷新该用户活跃转码会话的心跳 |
| POST | `/playback/sessions/{id}/stop` | 停止转码/重封装会话并清理临时文件（本人或管理员） |
| GET | `/playback/profiles` | 可用转码档位列表 |

## 6. 媒体流

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/media/files/{fileId}/stream?token=` | 原始文件直链，支持单区间 `Range`（206 / 416；空后缀 `bytes=-` 亦返回 416） |
| GET | `/media/hls/{sessionId}/{token}/index.m3u8` | HLS 主清单（`application/vnd.apple.mpegurl`）；校验会话活跃、token 匹配且会话所属用户仍存在且未禁用，并在每次请求重新校验条目访问权限（含受限库 / 家长分级），否则 404 `session_not_found` |
| GET | `/media/hls/{sessionId}/{token}/{init.mp4\|seg_00001.m4s…}` | fMP4 初始化段与媒体分片（只允许白名单文件名；与主清单相同逐请求重验会话 / 条目访问权限） |
| GET | `/media/subtitles/{streamId}?token=&format=vtt\|ass` | 默认转 WebVTT；`format=ass` 返回原始 ASS/SSA（SRT 会转换为基础 ASS）供 JASSUB 渲染特效字幕；内封字幕通过 ffmpeg 提取并按文件大小 + 微秒级 mtime 缓存；接口先校验条目访问权限，位图字幕（PGS / VobSub）对有权访问者返回 422 `subtitle_unsupported`；外挂字幕只允许位于媒体根目录、在线字幕缓存目录或远程存储缓存根内（拒绝 `..` 与符号链接逃逸），响应带 `Cache-Control: private, no-cache` |
| GET | `/items/{id}/subtitles/search?query=&language=` | 通过 `subtitle.provider` 插件（OpenSubtitles / 伪射手）搜索在线字幕：`{ itemId, items: [{ provider, id, title, language, release, format, downloads, payload }], providers, query }` |
| POST | `/items/{id}/subtitles/download` | 下载并挂载字幕：`{ provider, resultId, payload? }` → `{ subtitle: { streamId, title, language, format, provider, url } }`；字幕文件写入缓存并创建外挂 `MediaStream` |
| POST | `/media/subtitles/{streamId}/translate` | 通过 AI 插件翻译字幕：`{ targetLanguage, force? }` → `{ vtt, language, provider, cached }`；无可用模型返回 422 `translate_unavailable`；缓存指纹包含源字幕文件大小与纳秒级 mtime，源字幕更新后自动重译 |
| GET | `/media/images/{hash}?size=sm\|md\|lg\|orig&token=` | 内容寻址图片（不可变缓存） |
| GET | `/media/photos/{fileId}?size=sm\|md\|lg\|orig&token=` | 图片库原图 / 按需生成的缩略图 |

所有媒体接口都支持 `Authorization` 头或 `?token=` 查询参数（HLS 路径内 token 例外，仅校验会话）。

## 7. 实时通道（WebSocket）

1. `POST /ws/ticket` → `{ ticket, expiresIn: 60 }`（一次性，60 秒有效；每个进程最多保留 1024 张未使用票据，过期自动清理）；
2. 连接 `/api/v1/ws?ticket=<ticket>`（支持 `ws://` / `wss://`，同源；连接时重新校验账号仍启用并读取当前角色，账号被禁用或角色变化后以新角色重建连接）；
3. 服务端推送：`{ "type": "event", "event": "job.updated", "payload": {…} }`。

转发的事件：`job.updated`、`library.scanned`、`item.imported`、`item.metadata.updated`、`playback.started`、`playback.stopped`、`playback.sync`（其中 `job.updated`、`library.scanned`、`item.imported` 仅向管理员连接转发；`item.metadata.updated` 在扫描刮削、管理员 enrich / match 等元数据更新后发布；含 `userId` 的播放事件仅发给对应用户连接，匿名连接不会收到管理事件或定向事件）。客户端可发送 `ping` 收到 `{"type":"pong"}`。管理侧禁用 / 删除用户、修改角色、重置密码或用户自行修改密码会立即关闭该用户全部实时连接及一起看连接，并使其未使用票据失效。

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
| 客户端 → 服务端 | `{ "type": "chat", "text": "…" }` | 发送聊天消息（最长 400 字） |
| 客户端 → 服务端 | `{ "type": "sync_request" }` / `{ "type": "ping" }` | 请求当前同步状态 / 心跳 |
| 服务端 → 客户端 | `{ "type": "state", roomId, itemId, hostId, members, chats, positionMs, paused, at }` | 加入房间后的完整快照 |
| 服务端 → 客户端 | `{ "type": "sync", roomId, itemId, hostId, positionMs, paused, at, by? }` | 房主播放 / 暂停 / 跳转时广播（`at` 为毫秒时间戳，客户端据此外推进度）；`sync_request` 的响应（v0.1.10 起包含 `itemId`） |
| 服务端 → 客户端 | `{ "type": "members", hostId, members }` | 成员加入 / 离开 |
| 服务端 → 客户端 | `{ "type": "chat", userId, name, text, at? }` | 聊天消息广播 |
| 服务端 → 客户端 | `{ "type": "error", code, message }` | 错误（如 `invalid_action` / `not_host`） |

同一账号可同时保持多个标签页 / 设备连接，成员与房主身份仅在该账号全部连接关闭后移除；房主离开后由最早加入的在线成员自动晋升，最后一名成员离开或房间空闲后放映厅结束。前端在 `?party=<roomId>` 参数下自动调用 `sync_request` 并跟随房主同步播放、暂停与进度。

### 7.2 DLNA 投屏

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/cast/devices?refresh=` | SSDP 发现局域网 MediaRenderer 设备：`{ items: [{ id, name, location, controlUrl, type }], total }`（结果缓存 15 秒；可通过 `SOLUNE_CAST_ENABLED=false` 关闭） |
| POST | `/cast/play` | `{ itemId, deviceId, url, title?, mime? }` → 向设备发送 `SetAVTransportURI` + `Play`；`url` 必须是完整 http(s) 地址（由前端拼接 `location.origin + decision.url`） |
| POST | `/cast/control` | `{ deviceId, action: "play"\|"pause"\|"stop" }` → 向已发现设备发送 AVTransport 控制指令 |

## 8. 插件与前端扩展

> 健康检查：`GET /healthz`（无需认证）返回 `{ "status": "ok", "version": "0.1.18" }`，带 CORS 与 `Cache-Control: no-store`（原生壳探测与部署探活使用）。

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/plugins/ui` | 登录 | 已启用 UI 插件的远程模块入口、样式、插槽，以及主题令牌 `{ plugins: [...], themes: [...] }` |
| GET | `/plugins/{pluginId}/ui/{path}` | 公开 | 插件前端静态资源（ES module 无法附加 Authorization 头，故公开且只读托管） |
| * | `/plugins/{pluginId}/{prefix}/…` | 由插件路由决定 | 插件通过 `ctx.include_router` 注册的 API |

## 9. 管理接口（`/api/v1/admin/*`，需要管理员）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/admin/overview` | 仪表盘聚合数据：`stats`（含 `activeJobs` 待处理/运行中任务数）、`activeSessionsTotal`（活跃播放会话总数）、媒体库分布、最近入库、活跃会话列表、任务、插件概况、系统健康 |
| GET / POST | `/admin/libraries` | 列表（含 `paths`、`scanJob`、`storages`） / 新建 `{ name, kind, paths: [{ rootPath, exclude?, storageId? }], options?, visibility?, allowedUserIds? }`（`allowedUserIds` 必须引用现有用户，否则 422 `invalid_user`；名称空白 422 `invalid_name`；单库最多 64 条路径、每条路径最多 200 个排除模式且单个模式截断至 256 字符；非法本地路径字符返回 422 `invalid_path` 而非 500） |
| PATCH / DELETE | `/admin/libraries/{id}` | 更新名称/路径（路径不可为空、最多 64 条、不可重复或相互包含；排除模式清理空白 / 去重 / 限长；名称空白 422 `invalid_name`；已有路径在存储停用后仍可保留/移除，新增或替换路径继续校验存储启用与远程存在性；移除的路径下文件会被标记缺失；`fileCount` 不统计软删除条目） / 删除媒体库（不删磁盘文件） |
| POST | `/admin/libraries/{id}/scan` | `{ full?: false }` → `{ jobId, job }`（按 libraryId 去重；`full=true` 强制重新探测全部文件） |
| GET / POST | `/admin/storages` | 存储后端实例与可用插件（内置 `local`、`storage.webdav`、`storage.smb`、`storage.cloud`） / 新建 `{ pluginId, name, config, enabled? }`（名称空白 422 `invalid_name`；`enabled=false` 的存储不可用于新增媒体库路径、扫描或文件解析；仅内置 `id="local"` 的本地存储受删除保护） |
| PATCH / DELETE | `/admin/storages/{id}` | 修改名称/配置/启停 / 删除（内置 `local` 不可停用，422 `local_storage_protected`，且仍受路径引用保护） |
| GET | `/posters/templates` | 分享海报模板列表（`classic` / `cinema` / `minimal` / `aurora`） |
| GET | `/admin/review` | 待确认队列：条目 + 文件 + 候选（含外部海报 URL）；查询参数 `limit` / `offset` |
| POST | `/admin/items/{id}/match` | `{ candidateId }` → 手动应用候选（`force=True`）；提交后发布 `item.metadata.updated` |
| POST | `/admin/items/{id}/ignore` | 忽略待确认（条目按文件名信息就绪） |
| POST | `/admin/items/{id}/enrich` | 强制重新搜索并应用最佳候选；提交后发布 `item.metadata.updated` |
| PATCH | `/admin/items/{id}` | 手动编辑 `title/originalTitle/year/overview/genres/tags/locked/ageRating`（`locked` 仅允许受支持的字段名，否则 422 `invalid_locked`；`overview` ≤ 50000、列表 ≤ 64 项） |
| GET | `/admin/items` | 条目查询（`q`、`status`、`kind`、分页） |
| GET / POST | `/admin/users` | 用户列表 / 新建 `{ username, password, displayName?, role }`（与初始化/注册串行防用户名竞态） |
| PATCH / DELETE | `/admin/users/{id}` | 修改昵称/角色/禁用/重置密码/偏好（偏好校验同 `/auth/me`）、删除（含最后一名管理员与自身保护，且仅统计未禁用管理员；更新 / 删除在 `admin_lock` 下串行避免并发降级最后一个管理员；禁用、重置密码或改密同步删除该用户全部 API Key；禁用/重置密码/角色变更/删除会关闭该用户实时连接与一起看连接并停止活跃播放会话；禁用时同步撤销该用户刷新令牌，重新启用后旧会话不可恢复） |
| GET | `/admin/plugins` | 插件清单、状态、权限、能力、配置 Schema、扩展点注册表 |
| POST | `/admin/plugins/reload` | 重新扫描插件源（新落盘插件默认停用） |
| POST | `/admin/plugins/{id}/enable\|disable\|restart` | 热启停 / 重启，返回最新插件条目（插件生命周期操作全局串行；启用 / 重启统一校验 `solune_api` 兼容性；禁用会清理陈旧错误） |
| PUT | `/admin/plugins/{id}/config` | 保存配置并热重启插件：`{ config: {…} }`；若热重启失败仍返回保存后的插件条目并带 `item.status: "error"` 与 `item.error`，管理后台会明确提示重启失败 |
| GET | `/admin/jobs` | 任务列表：`status`、`type`、分页；响应含 `items,total,page,pageSize,types`（已注册任务类型用于筛选） |
| GET | `/admin/jobs/{id}` | 单个任务 |
| POST | `/admin/jobs/{id}/cancel` / `retry` | 取消 / 重新排队（`failed`、`cancelled` 可重试） |
| GET | `/admin/system` | 版本、Python、ffmpeg 可用性、硬件编码器 `hardware`、转码队列与每会话负载 `transcode`、插件进程沙箱 `pluginSandbox`、数据目录、缓存大小、扩展点列表、任务类型 |
| GET | `/admin/market?refresh=` | 插件市场索引（签名校验状态、已安装版本、可更新状态）；未配置索引或读取异常返回 502 `market_unavailable` |
| POST | `/admin/market/install` | 校验 Ed25519 签名与 sha256 后安装并启用落盘插件：`{ pluginId, version? }` → `{ ok, pluginId, version, status, error }`；校验 / 文件系统错误返回 422 `market_error` |
| POST | `/admin/market/update` | 更新已安装的数据目录插件到最新版本 `{ pluginId }`（内置插件不可更新/覆盖；失败回滚到旧版本并重载） |
| POST | `/admin/market/uninstall` | 停用并卸载数据目录插件（内置插件受保护）`{ pluginId }` |
| GET | `/admin/audit-logs` | 审计日志（分页；支持 `action` 与 `actor_id` 过滤，批量加载操作者名称） |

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
