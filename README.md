<div align="center">
  <img src="assets/branding/banner.svg" alt="Solune 拾光 — 把光影与旋律，收进一个家" width="100%" />

  <h1>
    <img src="assets/branding/logo-mark.svg" width="44" height="44" alt="Solune 标志" />
    Solune · 拾光
  </h1>

  <p><strong>把光影与旋律，收进一个家。</strong><br />
  面向中文用户、以「一切皆插件」为内核的现代化自托管媒体中心。<br />
  电影 · 电视剧 · 综艺 · 短剧 · 短视频 · 音乐 · 图片 —— 一个应用，全部收好。</p>

  <p>
    <img src="https://img.shields.io/badge/License-MIT-f6b64b?style=for-the-badge" alt="License: MIT" />
    <img src="https://img.shields.io/badge/Version-0.1.12-5b8cff?style=for-the-badge" alt="Version 0.1.12" />
    <img src="https://img.shields.io/badge/Python-3.13%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.13+" />
    <img src="https://img.shields.io/badge/Vue-3-4FC08D?style=for-the-badge&logo=vuedotjs&logoColor=white" alt="Vue 3" />
  </p>
  <p>
    <img src="https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI" />
    <img src="https://img.shields.io/badge/Built--in%20Plugins-21-8b6cff?style=for-the-badge" alt="21 built-in plugins" />
    <img src="https://img.shields.io/badge/Status-M4%20%C2%B7%20Active-3ecf8e?style=for-the-badge" alt="Status: M4 active" />
    <img src="https://img.shields.io/badge/PRs-Welcome-f08a4b?style=for-the-badge" alt="PRs welcome" />
  </p>
  <p>
    <img src="https://img.shields.io/badge/Tests-305%20backend%20%C2%B7%20634%20frontend%20%C2%B7%2071%20E2E-f6b64b?style=for-the-badge" alt="Tests: 305 backend, 634 frontend, 71 E2E" />
    <img src="https://img.shields.io/badge/Coverage-Backend%2087.2%25%20%C2%B7%20Web%2098.1%25%20%C2%B7%20Admin%2099.0%25-3ecf8e?style=for-the-badge" alt="Coverage" />
    <img src="https://img.shields.io/badge/E2E-Playwright%20%C2%B7%20Visual%20Baselines-2EAD33?style=for-the-badge&logo=playwright&logoColor=white" alt="Playwright E2E & visual baselines" />
  </p>

  <p>
    <a href="#-界面预览">界面预览</a> ·
    <a href="#-快速开始">快速开始</a> ·
    <a href="#-特性">特性</a> ·
    <a href="#-插件系统">插件系统</a> ·
    <a href="#-架构">架构</a> ·
    <a href="#-测试与质量">测试与质量</a> ·
    <a href="#-路线图">路线图</a> ·
    <a href="docs/设计方案.md">设计方案</a> ·
    <a href="docs/插件开发指南.md">插件开发指南</a> ·
    <a href="docs/部署指南.md">部署指南</a> ·
    <a href="docs/API.md">API 参考</a> ·
    <a href="docs/测试报告.md">测试报告</a>
  </p>
</div>

---

## 💡 为什么是拾光

> 命名：**Solune = Sol（太阳）+ Lune（月亮）**；中文名「拾光」取"拾取时光"之意。日金与月蓝，也成了整个产品的视觉底色。

Jellyfin 是优秀的前辈，但它诞生于欧美剧集语境与"功能优先"的设计观。拾光在它的基础上重新思考了中文用户每天都会遇到的细节：

| 你会遇到的痛点 | 拾光的做法 |
|---|---|
| 国产剧、综艺、短剧、字幕组资源命名混乱 | **中文文件名解析规则包**：`S02E01`、`第12集`、`[字幕组][剧名][01][1080p]`、`奔跑吧.20240512`、`《短剧名》1-80集全` 等，纯声明式、可自己加规则 |
| 元数据全是英文 / 没有豆瓣评分 | 多源刮削按优先级聚合：**本地 NFO > TMDB 中文 > Bangumi（默认关闭） > 豆瓣（实验性）**，评分按来源分别展示，别名/译名并存 |
| 短剧、短视频、综艺、图片没有合适的位置 | **媒体类型即插件**：7 种媒体类型由 3 个声明式插件定义，内核不知道"什么是短剧"却能完整支持它 |
| 海报墙好看但难用，手机上手势别扭 | 移动端底部 5 Tab、桌面侧边栏；首页 Hero 大幕 + 继续观看 + 分类墙；剧集一键续播、短剧竖屏连播、音乐常驻播放条、双击收藏短视频 |
| 为什么卡？为什么转码？黑盒一样 | **可解释的播放决策**：直链 → 重封装 → 转码，每一步原因（`video_codec_unsupported` / `container_unsupported` …）都在「播放信息」面板里写清楚 |
| 插件用 C# 写、前端几乎没法扩展 | 四类插件（能力声明 / 代码 / 界面 / 服务）+ **远程 ESM 前端插槽**：写一个 `entry.js` 就能在首页加一张卡片，禁用插件卡片立刻消失 |
| 搜不到、繁体搜不到、拼音打不出来 | jieba 分词 + FTS5、拼音全拼 `rangzidanfei` 与首字母 `rzdf`、OpenCC 繁简互通；`⌘K` 全局搜索联想 |
| 部署要装一堆中间件 | **Python 3.13 单进程 + SQLite + 零外部依赖**：`docker compose up -d` 或 `uv run solune serve` 即可，不需要 Redis / 消息队列 / 对象存储 |

---

## 📸 界面预览

> 以下截图均由真实运行中的拾光 + 演示媒体（`scripts/seed_demo.py` 生成）在浏览器中自动截取（`e2e/tests/docs.screenshots.spec.ts`），位于 [`docs/screenshots`](docs/screenshots)；`e2e/tests/visual.spec.ts` 另维护 42 张 Playwright 视觉回归基线。

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/02-home.jpg" alt="首页" /><br /><sub><b>用户侧首页</b> · 动态 Hero 大幕、继续观看、7 类媒体分类墙、最近入库、首页插件「每日拾光」</sub></td>
    <td width="50%"><img src="docs/screenshots/04-detail.jpg" alt="详情页" /><br /><sub><b>电影详情</b> · 氛围背景、多来源评分、类型标签、继续观看、收藏 / 加入片单、演职员与相似推荐</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/26-share-poster.jpg" alt="分享海报" /><br /><sub><b>分享海报</b> · 服务端用 Pillow 实时合成 1080×1440 海报，支持四套模板与强调色、可预览与下载</sub></td>
    <td width="50%"><img src="docs/screenshots/28-shared-collection.jpg" alt="公开分享片单" /><br /><sub><b>公开分享片单</b> · 无需登录的只读分享页，一键复制链接 / 导出 JSON / 邀请协作者</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/27-search-ai.jpg" alt="AI 自然语言搜索" /><br /><sub><b>AI 自然语言搜索</b> · 「2019 年之后的科幻电视剧」→ 关键词 / 类型 / 年份条件与结果（可选 AI 插件，未配置时本地理解）</sub></td>
    <td width="50%"><img src="docs/screenshots/24-player-party.jpg" alt="一起看放映厅" /><br /><sub><b>一起看 · 放映厅</b> · 房间号与邀请链接、成员列表、实时聊天、房主播放 / 暂停 / 拖动进度同步</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/06-player-info.jpg" alt="播放器与播放信息" /><br /><sub><b>播放器 · 可解释播放与弹幕 / 字幕 / 投屏</b> · 自动出现「跳过片头」，弹幕设置、在线字幕搜索与 AI 翻译、投屏与播放信息面板</sub></td>
    <td width="50%"><img src="docs/screenshots/15-collections.jpg" alt="我的片单" /><br /><sub><b>片单 / 合集</b> · 按主题整理电影、剧集与音乐，支持分享、协作、导入导出与公开链接</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/18-settings-light.jpg" alt="设置 · 宣纸白" /><br /><sub><b>设置 · 宣纸白浅色主题</b> · 墨夜 / 宣纸白一键切换并同步账号，自动连播、昵称、改密与 API 密钥管理</sub></td>
    <td width="50%"><img src="docs/screenshots/19-home-light.jpg" alt="首页 · 浅色主题" /><br /><sub><b>首页 · 宣纸白</b> · 全站设计令牌切换，暖纸底色与墨色文字同样通透</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/25-player-skip-menu.jpg" alt="跳过片头片尾设置" /><br /><sub><b>跳过片头片尾</b> · 记录起点 / 终点并保存为全剧共享标记，清除与跨集继承</sub></td>
    <td width="50%"><img src="docs/screenshots/09-now-playing.jpg" alt="正在播放" /><br /><sub><b>音乐 · 正在播放</b> · 底部常驻播放条可展开为沉浸式播放页，带黑胶唱片、队列与进度同步</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/12-shorts.jpg" alt="短视频" /><br /><sub><b>短视频</b> · 竖屏沉浸 Feed，滚轮 / 滑动切换、双击收藏、静音切换、自动预取决策</sub></td>
    <td width="50%"><img src="docs/screenshots/30-admin-dashboard.jpg" alt="管理后台总览" /><br /><sub><b>管理后台 · 总览</b> · 条目统计、媒体库分布、系统健康、活跃播放会话、任务与待确认提醒</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/36-admin-items.jpg" alt="管理后台内容管理" /><br /><sub><b>管理后台 · 内容管理</b> · 全库检索、状态筛选、手动编辑元数据、重新刮削与条目直达</sub></td>
    <td width="50%"><img src="docs/screenshots/37-admin-item-edit.jpg" alt="编辑条目" /><br /><sub><b>编辑条目 · 字段锁</b> · 修改标题 / 简介 / 类型 / 标签，锁定字段避免被自动刮削覆盖</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/10b-photo-album.jpg" alt="相册" /><br /><sub><b>图片 · 相册</b> · 按文件夹成册、按需生成多尺寸缩略图，点击进入自定义灯箱</sub></td>
    <td width="50%"><img src="docs/screenshots/32-admin-plugins.jpg" alt="插件中心" /><br /><sub><b>管理后台 · 插件中心</b> · 21 个内置插件热启停、权限审阅、Schema 自动生成配置表单、扩展点注册表</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/01-login.jpg" alt="登录页" /><br /><sub><b>登录 / 初始化</b> · 日月光晕、双栏品牌展示</sub></td>
    <td width="50%"><img src="docs/screenshots/20-mobile-home.jpg" alt="移动端首页" /><br /><sub><b>移动端</b> · 390×844 响应式布局与底部 5 Tab 导航；播放器支持亮度 / 音量 / 快进手势与长按 2× 倍速</sub></td>
  </tr>
</table>

更多截图：[媒体库列表](docs/screenshots/03-browse.jpg) · [音乐专辑](docs/screenshots/08-album.jpg) · [音乐库](docs/screenshots/07-music.jpg) · [图片库](docs/screenshots/10-photos.jpg) · [图片灯箱](docs/screenshots/11-lightbox.jpg) · [全局搜索](docs/screenshots/13-search.jpg) · [播放记录与收藏](docs/screenshots/14-my.jpg) · [加入片单弹窗](docs/screenshots/23-add-to-collection.jpg) · [影院银幕海报模板](docs/screenshots/29-share-poster-cinema.jpg) · [English 界面首页](docs/screenshots/38-home-english.jpg) · [设置（墨夜）](docs/screenshots/17-settings.jpg) · [移动端短视频](docs/screenshots/21-mobile-shorts.jpg) · [移动端音乐](docs/screenshots/22-mobile-music.jpg) · [管理后台 · 媒体库](docs/screenshots/31-admin-libraries.jpg) · [管理后台 · 存储](docs/screenshots/39-admin-storages.jpg) · [插件配置抽屉](docs/screenshots/32b-admin-plugin-config.jpg) · [管理后台 · 任务中心](docs/screenshots/33-admin-jobs.jpg) · [管理后台 · 用户](docs/screenshots/34-admin-users.jpg) · [管理后台 · 系统与转码编码器](docs/screenshots/35-admin-system.jpg)

---

## ✨ 特性

### 🎬 七种媒体，一个家

- **电影**：海报墙 + 横版卡片、多来源评分（豆瓣 / TMDB / NFO）、演职员、相似推荐、多版本文件、续播与收藏。
- **电视剧**：季 → 集层级自动归组，分集缩略图、已看标记、进度条、自动连播（可在设置页关闭）、**按观看进度选择下一集**；识别 `SxxExx`、`第 N 集`、字幕组发布格式、`Season N` 目录；支持按剧集记录片头片尾并自动出现「跳过片头 / 片尾」。
- **综艺**：按期归属，支持 `奔跑吧.20240512` 日期命名自动归集与编号，分集标题可被 TMDB 回填。
- **短剧**：竖屏 9:16 海报与播放，`《剧名》1-80集全`、`第 N 集` 等命名识别。
- **短视频**：竖屏沉浸 Feed、滚轮/触摸切换、双击收藏、静音切换、键盘操作。
- **音乐**：自动读取 ID3 / Vorbis / MP4 标签整理歌手 → 专辑 → 曲目；底部常驻播放条、队列、随机/循环、进度同步。
- **图片**：按文件夹成册，JPG / PNG / WebP / GIF 以及 HEIC（`pillow-heif`），按需生成 `sm/md/lg/orig` 缩略图，全屏灯箱支持键盘与滑动切换。

### 🧩 一切皆插件（而且官方功能也真的是插件）

- **微内核**：内核只包含 HTTP 网关、认证/权限、插件运行时、事件总线、任务队列、存储抽象、通用媒体服务与 UI 外壳。
- **官方功能插件化**：7 种媒体类型、中文字幕/文件名解析规则、NFO/TMDB/Bangumi/豆瓣刮削、在线字幕搜索、弹幕、AI 搜索与翻译、通知渠道、相似推荐打分、主题、首页卡片 —— 全部是 `plugins/` 下的独立包，可以像第三方插件一样被禁用与替换。
- **四类插件**：能力声明型（TOML）、代码型（Python 包）、界面型（远程 ESM 模块）、服务型（独立子进程 + JSON-RPC + OS 沙箱）。
- **热启停**：管理侧启用/禁用/重启插件无需重启进程；扩展点、事件订阅、任务、API 路由即时挂载/卸载。
- **落盘插件**：把带 `solune-plugin.toml` 的文件夹丢进 `<data_dir>/plugins/`，在管理侧点一下「重新扫描插件源」即可使用。
- **UI 插槽**：`example.hello-ui` 用一份手写 ES Module 在首页 `home.sections` 注册「每日拾光」卡片 —— 不构建前端、不改内核；管理侧禁用它，卡片即消失。
- 当前内置 **21 个插件**、**26 个扩展实现**，详见下方[插件系统](#-插件系统)与 [`docs/插件开发指南.md`](docs/插件开发指南.md)。

### 🀄 为中文而生

- 中文文件名解析规则包：字幕组方括号格式、`【组】剧名 - 01`、国产剧 `S02E01`、`第12集`、综艺日期 / 期数、短剧合集、电影年份。
- 中文数字自动转整数（`十二` → 12、`一百零五` → 105）；季目录识别（`第二季` / `Season 2` / `S02`）。
- 中文排序：`sort_title` 使用无声调拼音，名称排序按读音排列。
- 搜索：jieba 搜索模式分词 → FTS5；全拼（`rangzidanfei`）与首字母（`rzdf`）trigram 索引；OpenCC 繁简归一，输入《讓子彈飛》也能找到《让子弹飞》。
- 元数据：NFO / TMDB 中文 / 豆瓣多源，评分按来源分别展示。

### ▶️ 可解释的播放与转码

| 场景 | 决策 | 实际行为 |
|---|---|---|
| 容器与音视频编码都被客户端支持 | `direct` 直链 | HTTP Range 分块，零转码，秒开 |
| 视频编码兼容、容器或音频不兼容（如 MKV + H264） | `remux` 重封装 | `-c:v copy`，输出 fMP4 HLS，几乎不占 CPU |
| 视频编码不兼容或超出分辨率上限 | `transcode` 转码 | libx264 + AAC，输出 fMP4 HLS，按档位限高限码率 |

- 客户端能力探测（容器、视频/音频编码、最大分辨率、估算带宽）由 Web 端上报，服务端给出**带原因码**的决策，并在播放器「播放信息」面板中展示。
- 内置 `auto / 1080p / 720p / 480p` 档位，低带宽自动降档；播放器「播放信息」面板的「转码画质」下拉读取 `/playback/profiles` 并即时以所选档位重新决策（直链播放不受影响）；插件可通过 `transcode.profile` 覆盖或新增。
- 转码会话有独立 token 与心跳，空闲 60 秒自动回收并清理分片；每个会话的 HLS 清单只在 `transcodes/{sessionId}/` 下白名单托管。
- 字幕：外挂 SRT / ASS / VTT 与内封文本字幕统一转 WebVTT；**ASS / SSA 特效字幕由 JASSUB（libass WASM + Worker/WebGL）原生渲染**，保留字体、定位与特效，加载失败自动回退 WebVTT。
- 续播：进度每 5 秒（以及暂停、结束、离开时）上报；「继续观看」按剧集聚合，只显示每部作品最近的一集。
- 外挂字幕既支持 `影片名.zh-Hans.srt` 同前缀，也支持 `剧名.S01E02.zh-Hans.srt` 与 `剧名.S01E02.1080p.mkv` 这种常见命名，并按语言显示轨道名（如「简体中文」）。
- 硬件加速：启动时逐个自检 NVENC / QSV / AMF / VAAPI / VideoToolbox，转码优先使用可用硬件编码器并支持 VA-API 设备节点，失败时自动回退 `libx264`；超出 `SOLUNE_TRANSCODE_MAX_CONCURRENT` 的会话排队等待；管理侧「系统」页展示当前编码器、并发槽位与每会话 CPU / 分片负载。

### 👥 一起看 · 片单 · 个性化（M2）

- **片单 / 合集**：用户侧「我的片单」列表与详情页；任意详情页点击「加入片单」可勾选多个片单或当场新建；支持编辑片单名称 / 描述、从片单移除条目、删除片单；「播放全部」按片单顺序建立真实播放队列并自动续播下一项。
- **一起看 Watch Party**：从播放器一键创建放映厅并生成邀请链接/房间号；好友通过链接加入后自动跟随房主播放、暂停与拖动进度；房间成员列表、连接状态与实时聊天；房主结束或离开即解散。
- **跳过片头片尾**：播放器「跳过」菜单记录起点/终点并保存（按用户存储、剧集内各集继承），播放到区间自动出现「跳过片头 / 跳过片尾」按钮，可随时清除。
- **设置页**：墨夜 / 宣纸白（浅色主题）一键切换并持久化到账号偏好，全站组件与插件面板的浅色令牌覆盖；界面语言、昵称、自动连播、TV 焦点模式、家长控制（不限制 / 6+ / 12+ / 16+ / 18+）等偏好跟随账号同步到新设备；修改密码（立即撤销其他设备的刷新令牌，旧 access token 在有效期届满前仍可用，可配合较短有效期或重新登录）、个人 API 密钥创建/复制/删除。
- **新手引导与空状态**：首次登录自动展示 4 步交互式导览（搜索、媒体分类、片单与设置、账号偏好），可跳过 / 上一步 / 下一步 / 完成，完成状态保存到账号偏好；设置页可随时重新查看。
- **播放器手势与 HUD**：触屏设备左半屏上下滑调亮度、右半屏上下滑调音量、横滑快进/快退、长按 2× 倍速；顶部 HUD 实时反馈百分比/秒数，播放器控制条与状态栏细节优化。
- **内容管理页**：管理侧新增 `/admin/items`，支持按标题/原始标题检索、状态筛选、手动编辑标题/原始标题/年份/简介/类型/标签、字段锁（防止自动刮削覆盖）、重新刮削与跳转用户侧条目页。
- **Webhook 通知插件 `notify.webhook`**：通过 `notification.channel` 扩展点订阅事件（入库、元数据更新、扫描结束、追更更新），向指定 URL 推送 JSON；在插件中心填写目标 URL 与逗号分隔或数组形式的事件列表即可。

### 🌌 M3 生态（本次增量）

- **弹幕**：`danmaku.provider` 扩展点 + 弹弹play 插件（`danmaku.dandanplay`，支持 AppId/AppSecret 签名头与剧集匹配）；内核聚合去重并按条目缓存，播放器新增 Canvas 弹幕层与不透明度 / 速度 / 字号 / 屏蔽词设置。
- **在线字幕**：`subtitle.provider` 扩展点 + `subtitle.opensubtitles`（OpenSubtitles REST）与 `subtitle.assrt`（伪射手）插件；播放器字幕菜单内置搜索 / 下载 / 一键启用，下载后自动转为外挂字幕轨道并可在播放决策中看到。
- **AI 插件 `ai.openai`**：兼容任何 OpenAI 格式 `/chat/completions` 接口；`search.assistant` 把自然语言变成关键词 / 类型 / 年份等检索条件（未配置模型时自动回退本地启发式），搜索页提供「AI 自然语言搜索」开关；`subtitle.processor` 支持翻译当前字幕（WebVTT 缓存）。
- **插件市场**：签名索引（Ed25519 + SHA-256 校验 `id:version:sha256`）、镜像回退、zip / tar.gz 安全解压与防路径穿越、安装 / 更新 / 卸载管理 API 与管理侧「插件市场」页面。
- **进程外插件运行时**：`runtime = "process"` 的落盘插件通过 stdin/stdout JSON-RPC 在独立子进程运行，最小化环境变量、无内核对象访问、超时与崩溃隔离，支持代理 metadata / notification / danmaku / subtitle 能力与事件转发。
- **追更与通知渠道**：剧集「追更」（铃铛按钮与「我的追更」页），扫描发现新剧集时发布 `watchlist.new_episode` 事件；新增官方 `notify.bark`（iOS 推送）与 `notify.wecom`（企业微信群机器人）插件，`notify.webhook` 同样支持追更事件。
- **片单分享与协作**：片单公开只读链接（token 可关闭 / 重置）、导出 / 导入 JSON、协作者（owner / editor 权限）、独立公开分享页 `/shared/collections/:token`。
- **分享海报**：服务端用 Pillow 实时合成 1080×1440 海报（封面、模糊背景、标题、年份 / 类型、评分、标语与品牌），详情页弹窗预览并下载。
- **多用户访问控制与家长分级**：受限媒体库（管理员 + 白名单用户可见，管理后台从用户列表直接勾选白名单，用户表可一键复制用户 ID）与条目年龄分级（6 / 12 / 16 / 18）；用户侧「设置 → 家长控制」可直接选择 `parentalMaxAge`；在媒体库、详情、搜索、首页、历史、收藏、播放、一起看、投屏与片单中统一生效。
- **DLNA 投屏**：SSDP 发现局域网 MediaRenderer、解析 AVTransport 控制地址并发送 SetAVTransportURI / Play / Pause / Stop；播放器「投屏」面板列出设备并一键投屏，投屏后可暂停、继续与停止投屏（同时暂停本地播放避免双声）。
- **TV 焦点模式**：设置页开关或 `?tv=1` 启用，方向键在可聚焦元素间空间导航、焦点高亮与更大字号；支持标准电视 / HID 遥控器按键映射（确认、返回 / `GoBack` / `BrowserBack`、`MediaPlayPause`、`MediaPlay` / `MediaPause` / `MediaStop`、上一首 / 下一首），播放器与音乐播放器均可响应媒体键。
- **原生壳**：官方 Tauri 2 桌面壳（`desktop/tauri`）与 Capacitor 6 移动壳（`mobile/capacitor`）共用 [`native/shell`](native/shell) 设置页：连接前探测 `/healthz`（超时 / 不可达 / 非 Solune / 离线提示，支持取消进行中的自动连接），校验并归一化 `http(s)` 与子路径地址（拒绝凭据、空格、查询串与片段），支持 `?url=` / `?setup=1`、清除已保存地址与离线错误恢复；桌面壳提供应用菜单（含编辑菜单剪贴板快捷键、切换全屏、页面缩放）+ 系统托盘（打开主窗口 / 切换服务器 / 退出）、关闭隐藏到托盘（托盘不可用时正常关闭）、点击 Dock 恢复窗口、同源导航锁定、外部链接交给系统浏览器、同源新窗口留在应用内、下载委托与窗口尺寸 / 最大化持久化，并通过注入桥支持设置页内切换服务器；Android 工程动态设置服务器地址并通过受限 `SoluneNative` 桥（连接 / 切换服务器 / 外链 / 缓存暂存式文件保存 / 清除）与离线错误页恢复，桥接按 origin + 子路径校验当前页面；iOS 工程含 `@capacitor/browser` 外部链接、后台音频声明、系统文件导出保存插件与品牌图标 / 启动图；Web 端提供 Media Session 锁屏 / 媒体键控制（音乐 / 视频 / 短视频）、原生设置入口与离线提示条、`%BASE_URL%` 子路径 PWA 资源与 Service Worker 更新提醒。
- **Media Session 集成**：音乐播放器与视频播放器同步系统媒体元数据（标题 / 演员 / 专辑 / 海报）、播放状态与进度，响应 `play` / `pause` / `stop` / 上一首 / 下一首 / 快进退 / 拖动进度等媒体键动作，提升锁屏、蓝牙耳机与桌面系统媒体键体验。
- **内容源扩展**：新增 `metadata.bangumi`（Bangumi v0 API，搜索 / 条目 / 分集，默认关闭）与 `danmaku.dandanplay`、`subtitle.opensubtitles`、`subtitle.assrt`、`ai.openai` 等 7 个官方插件。

### 🌐 M4 剩余项收尾（本次增量）

- **远程存储插件**：`storage.backend` 扩展点 + 官方 `storage.webdav`（PROPFIND 递归 + GET）、`storage.smb`（smbprotocol）、`storage.cloud`（阿里云盘 / 115 / 夸克，使用自有凭据）；内核按需下载到本地缓存后探测/刮削/播放；管理侧新增「存储」页并支持媒体库路径存储下拉；`RemoteCacheBackend` SDK（manifest + 路径防穿越 + 失败跳过）。**注意：WebDAV/SMB/云盘的真实服务器连通性取决于部署环境，单元测试使用假 HTTP / 假 SMB / 假云盘响应验证。**
- **PostgreSQL 全文检索适配**：`ensure_fts` 按方言建表；PostgreSQL 使用 `to_tsvector('simple', text)` GIN 索引 + `to_tsquery` 相关度排序与拼音列前缀索引；`SearchService` 自动切换索引 upsert 与查询 SQL。**当前 CI 环境没有真实 PostgreSQL 实例，已通过方言 DDL/查询构建与假 session 单测验证，真实 PG 端到端仍建议部署前复测。**
- **English i18n**：用户侧与管理侧全部界面文案接入轻量响应式 `t()` 词典（约 1,100+ 条），设置页「界面语言」与管理侧顶栏 `EN / 中文` 实时切换并持久化，日期格式与 Naive UI locale 同步，默认中文输出保持完全一致；新增 English 首页视觉基线。
- **ASS 特效字幕**：后端 `format=ass` 返回原始 ASS / SRT 转 ASS / 内封 ASS 提取缓存；前端 `ass.ts` 集成 JASSUB 2（随构建打包 Worker/WASM 资源），播放器字幕菜单显示 `ASS` 标记并自动回退 WebVTT。
- **跳过片头自动探测**：`intro_detect.py` 解析 ffprobe 章节，或对每集首尾 PCM 做 Goertzel 频带能量指纹、跨集对齐取重复段中位数；`POST /items/{id}/skip-marks/auto` 结果缓存 7 天并进入推荐/自动建议，播放器跳过菜单一键「自动探测」。
- **硬件加速进阶**：新增 VA-API（`h264_vaapi` + `SOLUNE_HWACCEL_DEVICE`），编码器逐个自检并继续尝试下一候选；并发转码槽位真正生效；系统页新增实时转码会话负载面板。**实际 GPU/VAAPI 设备在本环境不可用，硬件编码路径通过参数/探测/回退单测验证，软件编码完整实测。**
- **分享海报自定义模板**：`classic / cinema / minimal / aurora` 四套模板 + 强调色色板，`GET /posters/templates`；详情页弹窗实时切换预览与下载。
- **TMDB / 豆瓣字段补全**：TMDB 演职员头像、多语言 Logo、季海报/简介、keywords / networks / companies / languages、tagline / homepage / status / 预算票房、content rating 映射年龄分级；豆瓣 IMDb ID / 语言 / 集数 / 季数 / 投票数；元数据管线支持季回填、头像下载与 `extra.external_ids`，详情页展示标语与演员头像。
- **子路径部署 `SOLUNE_BASE_PATH`**：ASGI 中间件兼容保留/剥离前缀的反向代理与 WebSocket，注入 `<base>` 与运行时配置，Cookie `Path`、PWA manifest、Service Worker、Vite 相对资源路径、前端 Router/API/分享/插件 URL 全链路贯通，后端流媒体与字幕 URL 自动带前缀。
- **就绪检查与全链路验收**：`e2e/tests/web-acceptance.spec.ts` 覆盖新用户首次引导 / 重看引导、账号偏好跨设备同步（用户侧与管理侧语言、主题、TV 模式）、片单编辑 / 队列播放 / 导出下载 / 导入 / 海报模板切换、播放器画质切换与 TV 遥控器媒体键、管理后台媒体库 / 存储 / 用户 / 插件配置真实 CRUD。
- **进程外插件 OS 沙箱**：有 `bubblewrap` 时使用独立 namespace、只读挂载、清空环境与按 `net.outbound` 权限的网络隔离；否则回退 POSIX rlimits（AS/CPU/FSIZE/NOFILE/NPROC）+ `PR_SET_NO_NEW_PRIVS` + 最小环境；`auto` 模式下 bwrap 启动握手失败也会自动回退 rlimits；manifest 可配置沙箱模式与资源上限，系统页展示可用后端。**bwrap 路径通过命令构造单测与 CI runner 实测，rlimits 回退路径已实际运行。**
- **Granian 运行时**：`solune serve --server granian`（或 `SOLUNE_SERVER=granian`）以 Granian 2 ASGI 运行时启动，`solune.cli:granian_app` 工厂复用全部配置；默认仍为 uvicorn；真实系统测试脚本会额外启动一个 Granian 实例验证健康检查、认证与 API。
- **插件可配置 API 地址与出站权限**：`ai.openai`、`metadata.tmdb`、`metadata.douban`、`metadata.bangumi`、`danmaku.dandanplay`、`subtitle.opensubtitles`、`subtitle.assrt` 支持自定义 `base_url`（TMDB 另支持 `image_base_url`）；插件可通过 `[permissions].net.outbound_config` 显式声明允许按配置值放行的主机，管理员在插件中心填写的镜像 / 自建端点不会被白名单误拦。

### 🧩 v0.1.12 桌面与移动客户端体验优化及缺陷修复

- **Tauri 桌面壳**：新增 `on_download` 下载处理器，修复 macOS / Linux WebView 下载海报与导出片单无法可靠落盘的问题（缺失或非绝对目标回退到系统下载目录并创建父目录）；窗口尺寸与最大化状态持久化到 `window-state.txt`，关闭到托盘与退出时保存并在启动时恢复（非有限值 / 过小 / 过大尺寸安全限制）；应用菜单新增「切换全屏」（F11 / macOS `Ctrl+Cmd+F`）与页面放大 / 缩小 / 重置缩放（`Cmd/Ctrl+=` / `-` / `0`）；Rust 单测增至 11 项。
- **Android 移动壳**：文件保存改用 `ACTION_CREATE_DOCUMENT` + `StartActivityForResult` 并透传校验后的 MIME 类型，待保存数据先暂存到缓存文件以支持配置变更 / Activity 重建后完成保存，`AtomicBoolean saveBusy` 防止并发保存；`openExternal` / `saveFile` 在桥线程同步校验当前页面归属并拒绝越界调用；`ServerUrlPolicy.isConfiguredServerPage` 同时校验 origin 与子路径（`/solune` 不再信任 `/` 或 `/other`）；JVM 单测增至 11 项。
- **iOS 与原生设置页**：`SoluneFilePlugin` 的取消结果（`saved: false`）在 `saveBlob` 中识别为 `cancelled`，海报下载与片单导出显示「已取消保存」而不误报成功或重复下载；`openServerSettings` 仅信任 `capacitor://` 本地壳地址；共用 `native/shell` 拒绝含空格、查询参数（`?`）或片段（`#`）的服务器地址，与 Android / iOS 策略一致，离线探测显示明确离线提示。
- **PWA 子路径与更新提醒**：用户侧 `index.html` 的 favicon、Apple Touch Icon 与 manifest 改用 `%BASE_URL%` 相对注入，修复 `SOLUNE_BASE_PATH` 子路径部署下资源请求落到根路径 404；新增 Service Worker 更新监听，已受控页面在新版本安装完成后提示「发现新版本，刷新页面即可更新」。
- **移动端 Web 体验**：短视频接入 Media Session（元数据、播放状态 / 进度与播放 / 暂停 / 停止 / 上一首 / 下一首 / 跳转 / 快进快退动作）并在切条 / 卸载时清理；短视频舞台启用 `touch-action: none`；侧边栏 / 顶栏、登录页与短视频页补齐顶部 / 底部安全区；图片灯箱关闭时恢复原有 `body` 溢出状态。
- **客户端信息与下载安全**：`native.ts` 新增客户端版本 / 独立显示模式 / 客户端信息探测，设置页原生卡片展示运行平台、客户端版本与连接地址；下载文件名清洗补充 Windows 保留设备名（`CON` / `PRN` / `AUX` / `NUL` / `COM1-9` / `LPT1-9`）保护。
- **发布校验与测试**：`verify_release.py` 新增 `%BASE_URL%` PWA 资源引用、Tauri 默认 capability 仅 `core:default` 且不向远程 origin 授权、CSP 限制、iOS 后台音频 / 加密合规声明与 Web manifest 有效性校验（不改变 73 个版本标记计数）；新增 `backend/tests/test_v0112_client_improvements.py` 与前端 `pwa` / 原生桥 / 设置页 / 短视频 / 保存取消回归用例，并更新原生壳 E2E。

### 🧩 v0.1.11 管理侧与用户侧体验优化及缺陷修复

- **认证、会话与权限校验**：`PATCH /auth/me` 与管理侧用户偏好更新统一校验白名单字段（`theme` / `language` / `parentalMaxAge` / `autoplayNext` / `tvMode` / `onboardingDone`）；修改密码、禁用、重置密码、角色变更与删除用户同步断开该用户全部 WebSocket 与一起看连接并停止活跃播放会话；`WsHub` 仅向管理员连接转发管理事件、定向事件不再泄漏给匿名连接；管理员创建用户与初始化/注册通过 `setup_lock` 串行防重名；一起看按用户断开并提升房主。
- **管理侧 API 与并发一致性**：媒体库/存储名称空白与内置 `local` 存储停用返回 422；媒体库白名单校验用户存在；既有路径在存储停用后仍可保留/移除而新路径继续校验；`fileCount` 排除软删除条目；`/admin/items` 支持 `kind` 过滤与 `locked` 字段白名单；`/admin/overview` 新增 `stats.activeJobs` 与 `activeSessionsTotal`；`/admin/audit-logs` 支持 `action` / `actor_id` 过滤；插件管理异常统一 404；片单条目与协作者使用方言原子 upsert 且禁用用户不能成为协作者；社区跳过标记过滤无效中位数区间；转码启动失败返回 503 `transcode_failed`；HLS 校验会话所属用户未被禁用；`/search/assistant` 返回真实 `total` / `hasMore` 并接受仅含类型/年份字段的插件解析；元数据年份/时长/评分清洗与弹幕 `#RGB` 短色值。
- **管理侧前端**：登录状态检查失败提供重试；API 刷新瞬时失败保留会话、401 重试仍失败与 403 `forbidden` 清理会话、非 JSON 200 返回 `invalid_response`；任务中心卸载后停止轮询；总览与侧栏使用新统计字段并暂停隐藏页轮询；插件中心初始失败不渲染空内容/刷新失败保留卡片；插件市场刷新防乱序并明确内置更新文案；待确认操作后保留已加载分页并防并发；存储编辑保留未知配置字段与新增默认值并隐藏内置停用按钮；剪贴板异常路径清理临时节点。
- **用户侧前端与音乐播放器**：登录页在 `allowRegistration=true` 时提供自助注册；播放器隔离 Artplayer 层级使自定义浮层可点击，暂停时停止周期进度上报，结束/重播/拖动正确维护 `finished` 并取消自动下一集定时器；切换条目先销毁旧播放器并保留片单索引；弹幕过期响应丢弃、加载失败清空渲染器；一起看连接失败/超时关闭残留 socket 并清理半加入状态；音乐播放器支持 HLS 转码/重封装音轨；媒体会话卸载仅清理自身安装的处理器；短视频错误/按键重复防护；英文类型与“期”词条、音乐收藏方形海报。
- **存储 SDK 与内置插件**：远程缓存下载校验非空/字节数并跳过越界缓存路径；SMB 正确透传 `port`；TMDB 支持剧集 `keywords.results` 与电影 `release_dates` 分级；NFO 大小写不敏感查找并容错裸 `&`/控制字符；弹弹play 修复短色值、丢弃畸形行并保留 last-known-good 快照；OpenSubtitles 支持用户名/密码登录 JWT 缓存与 401 重登重试；`verify_release.py` 加强同文件多 UA、`deploy/compose.yaml` 与 Capacitor 双平台 UA 校验；系统测试 / E2E 清理继承的 `SOLUNE_*` 环境变量。

### 🧩 v0.1.10 内核与内置插件核心功能增强与缺陷修复

- **插件运行时与内核安全**：`PluginDB` 拒绝 SQLite 单引号字符串表名（阻断 FROM/JOIN/INTO/UPDATE/REFERENCES/INDEX/逗号连接等 DQS 绕过）；`ProcessRpc.call` 在 stdin 写入 / drain 取消时清理 pending future；`JobQueue` worker 捕获最终状态持久化异常继续工作、`retry` 与领取 / 取消串行、`recover` 清理取消标记；`EventBus` 溢出丢弃关闭哨兵安全记录；`StorageManager.path_for` 捕获后端异常返回不可用占位并拒绝声明式字典后端；`ImageService` 校验图片哈希键并原子写源标记；`WsHub` 票据上限与按用户断开连接、WebSocket 连接重读账号状态 / 当前角色，管理侧禁用 / 删除 / 角色变更 / 重置密码同步断开实时连接；`create-admin` 校验输入并撤销旧刷新令牌。
- **认证与并发 API**：新增 `POST /api/v1/auth/register` 可选自助注册（需 `SOLUNE_ALLOW_REGISTRATION=true`，初始化前不可用、普通用户角色、审计与令牌签发）；追更仅接受剧集类顶层条目；收藏 / 追更 / 跳过标记 / 播放进度使用方言原生原子 upsert（`DO NOTHING` / `DO UPDATE`），并发首次进度不冲突、`finished` 仅 false→true 时 `playCount` 递增一次；社区跳过标记排除禁用账号。
- **扫描、音乐与字幕**：`read_audio_tags` 支持 MP4/M4A 原子标签与 tuple 曲目 / 碟号及 Vorbis 大写键；合辑扫描在无 `album_artist` 标签时按 `Artist/Album` 目录歌手归组；专辑 / 相册同步 `extra.trackCount` / `extra.photoCount` 并兼容旧蛇形键；同名剧集匹配优先精确年份；外挂字幕大小写不敏感匹配并刷新语言 / 格式；Big5 / GB18030 解码按文本合理性择优；日期校验真实日历与数字解析加固。
- **播放、元数据与插件**：片头章节识别 `OP1` / `ED2` / `NCOP` / `NCED`，未知时长跳过尾段抽帧；本地自然语言助手清理年份区间与英文类型 / 填充词；元数据字符串截断 / 类型白名单 / 畸形演职员与非有限评分清洗；海报评分有限归一化；投屏 MIME 属性转义；`probe` 容忍畸形 ffprobe 字段；`storage.cloud` 阿里云盘重复游标报错、115 重复页安全终止与缺失目录 ID 跳过；弹弹play `#RGB` 短色值；TMDB 嵌套畸形数据全面容错；Bangumi / 豆瓣 / NFO 年份范围校验与豆瓣协议相对海报；`party.sync` 补齐 `itemId`。

### 🧩 v0.1.9 内核与内置插件核心功能增强与缺陷修复

- **插件运行时与生命周期**：插件启停 / 重启 / 配置更新 / 重载 / 卸载统一加生命周期锁，并发管理请求按顺序执行；`enable`、`restart`、`reload` 统一执行 `solune_api` 兼容性校验；`reload` 按依赖拓扑顺序重试已启用错误插件并清理陈旧错误；禁用插件清除过期错误；插件重启 / 卸载时关闭并失效其远程存储后端缓存；`PluginContext` 清理残留引用；`TaskRegistry` 阻止插件劫持其他插件 / 内核任务类型。
- **安全与并发**：`GuardedHttp` 重定向丢弃原查询参数并在跨主机跳转时剥离凭据头；`JobQueue.cancel` 与任务领取串行避免取消竞态；`ProcessRpc.call` 取消清理 pending future；`PluginKV` / 元数据缓存改为方言原生原子 upsert，并发读写不再唯一约束冲突。
- **扫描、音乐与播放**：音乐扫描从 `Disc N` / `CD N` / `第 N 碟` 目录推断碟号并按标题 + 碟号 + 曲目号匹配，避免多碟同名曲目误合并；字幕语言按词边界识别；本地遍历 / stat 失败保护既有文件不被误标缺失；播放决策分辨率限制优先于 remux，档位与 ffmpeg 缩放同时适配客户端 `maxWidth` / `maxHeight`；图片与内封字幕缓存使用纳秒级文件指纹；在线字幕缓存文件名加哈希防碰撞；ASS 时间解析拒绝 NaN/Inf，SRT→ASS 标题清洗换行。
- **元数据 / 字幕 / 助手 / 一起看**：元数据数值解析过滤 NaN/Inf/溢出，尊重年份字段锁并限制远端图片；助手规范化插件返回结果并对齐年份区间；一起看支持同账号多标签页连接，逐个关闭不误移除成员 / 房主；禁用账号同步撤销刷新令牌。
- **内置插件**：NFO / WebDAV / 投屏 XML 全文拒绝 `DOCTYPE` / `ENTITY`，NFO 选择首个有效评分；Bangumi 后续分页失败保留已取分集并缓存主题详情；弹弹play 弹幕解析容忍 inf/nan；伪射手下载携带语言 / 发布名；AI 插件 JSON 提取与字段清洗加固；TMDB logo 评分容错；阿里云盘持久化轮换后的 refresh_token 并串行刷新。

### 🧩 v0.1.8 管理侧与用户侧体验优化及缺陷修复

- **搜索、首页与访问控制一致性**：搜索与联想按候选窗口自适应扩展，受限媒体库/家长分级隐藏条目不再挤占可见结果；搜索接口返回 `hasMore` 支持跨隐藏前缀分页；AI 自然语言搜索在检索阶段应用类型/标签/年份过滤；首页继续观看与收藏在过滤前不再截断候选；全局搜索面板清空旧联想并拒绝过期响应。
- **播放器、弹幕与一起看**：视频播放暂停背景音乐并恢复媒体会话处理器栈；详情请求失败回收转码会话；画质切换续播位置绑定条目；一起看加入异常不再覆盖正常播放；视频/HLS 错误展示可重试界面；弹幕全部提供方故障时不缓存空结果、保留最近快照并支持手动重新加载；短视频媒体错误可重试。
- **管理后台与会话稳定性**：管理侧 401 刷新使用 Web Locks 跨标签复用轮换令牌；断网/5xx 瞬时失败保留 token 并在恢复在线后自动重试；插件中心、存储、媒体库与任务中心刷新/轮询失败保留旧数据并显示可重试提示；过期响应竞态防护与插件市场/插件操作并发保护；登录防重复提交与会话恢复跳转。
- **播放判定与认证边界**：播放决策同时校验 `maxWidth`/`maxHeight`；HLS 启动在 ffmpeg 提前退出且未产出有效分片时不再误判就绪；登录/改密请求限制字段长度、登录失败跟踪表有界清理；删除用户同步清理媒体库白名单；插件市场写操作串行化；设置页 API 密钥加载失败显示重试。

### 🧩 v0.1.7 内核与内置插件核心功能增强与缺陷修复

- **访问控制与播放**：家长分级继承遍历完整祖先链（季、父级与剧集），修复仅设置季分级时分集绕过限制；播放决策、继续/下一集与曲目选择过滤不可见子项，整季受限时自动选择可见分集；片单协作者不可修改公开/分享状态（仅创建者）；字幕接口先鉴权再返回位图字幕 422；Secure Cookie 识别多值 `X-Forwarded-Proto`；API Key 拒绝空白名称；`SOLUNE_BASE_PATH` 限制安全字符并拒绝 `..`/`//`。
- **扫描、音乐与并发**：变更文件刷新同步图片宽高与无元数据覆盖时的条目时长；音乐读取 `album_artist`/`disc` 标签，多碟专辑按碟号排序、剥离 Disc/CD 目录并支持无标签时的歌手/专辑目录推断；同名不同年份剧集区分翻拍；事件总线并发分发订阅者；一起看并发广播并清理失败连接；运行中取消即使处理器正常返回也判定 `cancelled`；重试清空旧结果；片头探测锁异常清理；SSDP 异常返回空设备列表；`GuardedHttp` 跨主机重定向移除 `auth`/`cookies`。
- **搜索、元数据与字幕缓存**：ASCII 多词查询 LIKE 兜底使用规范化原句；元数据高优先级来源 `fetch` 失败时继续尝试其余候选与备用来源，评分优先级纳入 NFO，空演职员保护、已有剧集剧照不重复下载；TMDB 详情/季缓存 7 天并去空白；Bangumi 损坏分页容错；NFO `<thumb>` 支持海报回退与分集剧照；在线字幕翻译缓存按源字幕指纹失效并清理旧缓存。
- **插件运行时与内置插件**：`PluginDB` 拒绝跨命名空间 `REFERENCES` 并支持 `UPDATE OR REPLACE/IGNORE`；`PluginKV` 清理过期行；启动阶段导入/清单失败直接标记 `error` 并展示原因；进程外插件超长 stderr 行容错；伪射手缺少 payload 时按 `id:index` 选择多文件字幕包对应文件（仍优先按文件名匹配）；AI 解析结果去重并限制解释长度；官方插件配置地址/凭据去除首尾空白。

### 🧩 v0.1.6 内核与内置插件核心功能优化与缺陷修复

- **访问控制与一致性**：家长分级从剧集/父级条目继承到分集、季、曲目与相册图片，修复通过子条目或公开片单绕过年龄限制；片单关闭公开时同步撤销分享链接；管理侧拒绝停用存储的新路径、相互包含/重复路径与空路径列表；关闭公开立即失效。
- **扫描、任务与元数据**：`full=true` 全量扫描强制重探全部文件；探测失败不提前写入新指纹；新增/删除/移动时同步外挂字幕；支持嵌套分类目录与裸集数文件名；远程枚举失败标记不完整以避免误标缺失；任务队列 SQL 领取、类型级并发上限、并发去重与取消优先重试；迁移 URL 转义百分号密码；演员头像下载移出写事务；登录限流串行化并将 Argon2 移入线程池；片头探测 CPU 计算移出事件循环并单飞。
- **播放、转码与字幕**：音频直放严格校验音频编码支持；ffprobe 失败保守按视频处理；转码创建取消/异常完整回收进程、槽位与目录；所有 ffmpeg/ffprobe 调用在取消或超时时回收子进程；字幕按 BOM 识别 UTF-16/UTF-32；在线字幕重复下载复用已有轨道；外挂与在线字幕生命周期分离。
- **插件运行时与安全**：`PluginDB` 改用词法 SQL 校验，阻止括号表引用与跨命名空间 RENAME，插件表前缀哈希防碰撞；`GuardedHttp` 对任意头部映射跨主机重定向剥离凭据；进程 RPC 容忍畸形候选/结果并校验请求 ID；加载失败插件不误标 running；修复插件配置热重载状态记录；片单隐私、LIKE 通配符转义与投屏/WebDAV 输入校验加固。
- **内置插件**：弹弹play 适配开放平台秒级时间戳 + 路径签名与真实 `p/m` 弹幕结构（需 AppId/AppSecret），修复集数查询与无关剧集误匹配；NFO 支持 UTF-16/UTF-32、嵌套评分、合集与大小写不敏感海报；TMDB 年份无结果自动放宽重试；豆瓣错误页不再缓存 7 天；Bangumi 同时检索动画/三次元并记录错误；AI 支持无 Key 自建 OpenAI 兼容端点与年份范围归一化；`parser.zh` 修正日期/字幕组/裸集数规则；云盘分页与错误页校验；Assrt 多文件包展开选择；推荐打分与 Bark Key 编码；PWA Service Worker 不再缓存错误页为离线壳。

### 📱 v0.1.5 桌面与移动客户端体验增强与缺陷修复

- **Tauri 桌面壳**：通过初始化脚本注入 `window.__SOLUNE_SHELL__` 与重配置动作，用户侧设置页在桌面壳中正确显示「客户端服务器 → 切换服务器」并回到本地设置页；新增编辑菜单（撤销 / 重做 / 剪切 / 复制 / 粘贴 / 全选）修复 macOS 剪贴板快捷键；点击 Dock 图标恢复隐藏到托盘的窗口；同源 `target="_blank"` / `window.open` 留在应用内导航，外部链接仍交系统浏览器；origin 锁定与远程页面不可直接返回本地 shell 的安全边界保持有效。
- **移动端文件保存与剪贴板**：Android 新增 `SoluneNative.saveFile`（系统文档选择器，无需存储权限），iOS 新增 `SoluneFilePlugin`（系统文件导出面板）；海报下载与片单 JSON 导出在原生壳走原生保存，浏览器 / Tauri 走标准下载；复制链接 / API Key / 用户 ID 增加 `execCommand` 降级，修复局域网 HTTP 自助部署下剪贴板不可用。
- **移动端播放器交互**：触摸手势在按钮、菜单、信息面板、一起看聊天等交互区域不再误触发亮度 / 音量 / 快进，面板滚动恢复正常；`touchcancel` 与多指触摸安全取消手势（不提交快进、不残留 2× 倍速）；移动端顶栏改为两行自适应布局并为刘海 / 状态栏 / 横屏安全区域留白，修复窄屏按钮裁切与标题不可见；顶栏菜单、信息面板与聊天滚动容器补齐 `touch-action` / 安全区。
- **用户侧稳定性**：音乐切歌先暂停旧音频并按旧曲目归属上报进度（修复切歌瞬间进度写到新歌），单曲/重复随机播放避免抽到当前索引导致死循环；认证 bootstrap 在断网 / 服务端瞬时错误时保留令牌并在恢复在线时自动重试，未授权事件同时停止音乐播放；短视频按钮触控不再触发双击收藏或误切条，触摸双击与 `dblclick` 不重复收藏。
- **设置页与移动壳安全**：设置 / 错误页读取已保存地址时校验并回退原生桥有效地址，避免损坏值阻塞启动；Android 桥读取 URL 切回主线程安全执行，服务器 URL 拒绝查询串 / 片段 / 非法端口并归一化，新增外链 `ACTION_VIEW` 桥；切换服务器清空 WebView 历史，错误页返回键直接最小化避免失败地址回退循环；API Key / 片单 / 追更时间统一输出带 `Z` 的 UTC ISO 8601；内封 PGS / VobSub 图形字幕从播放决策过滤并返回 422 `subtitle_unsupported`，避免默认字幕 500。
- **管理后台与发布校验**：管理侧 401 刷新后重试仍失败时清理会话并回到登录；修复自定义 `adminPath` 下总览创建媒体库链接；登录 / 初始化密码框补齐 `autocomplete`；版本标记扩展为 73 个并校验 Android `versionCode` 与 iOS `CURRENT_PROJECT_VERSION` 一致，CI 动态读取版本并校验 Docker OCI 标签与 `.deb` 版本。

### 🧭 v0.1.4 管理侧与用户侧体验增强与缺陷修复

- **管理后台**：总览与媒体库自动轮询失败改为保留旧数据并显示可重试的刷新警告；待确认队列加载失败不再误报“全部确认”，并补齐无刮削源结果提示；系统页系统信息与审计日志、内容管理、用户管理、任务中心均提供加载失败重试，刷新失败保留旧数据；任务中心活跃任务 2 秒 / 空闲 10 秒轮询并防重复操作；用户管理新增搜索、角色 / 状态筛选并禁止修改当前登录管理员角色；媒体库路径可编辑 / 清空排除目录，停用存储在下拉中禁用标记；插件中心新增搜索与状态筛选、仅放行 `http(s)` 主页链接；插件市场刷新失败保留旧列表，卸载增加二次确认；总览最近入库可点击进入内容检索，卡片支持键盘操作；会话失效统一清理并跳转登录页。
- **用户侧与播放器**：搜索页丢弃过期分页结果、AI 切换重置类型筛选；短视频播放失败显示带重试遮罩、收藏防连点；设置页主题保存失败真正回退本地主题，API 密钥删除增加确认并区分创建时间 / 从未使用；详情页片单创建后加入失败仍刷新列表、追更查询忽略过期响应、Escape 关闭片单与海报弹窗；片单导入严格校验 JSON 对象与字段类型；各分页在空页 / 重复页时正确停止加载；音乐播放器切换曲目前暂停旧音频并提示加载错误；认证 bootstrap 并发去重。
- **播放器与字幕竞态**：切换条目立即清理旧跳过标记，在线字幕搜索 / 下载 / 翻译与片尾探测忽略过期响应；AI 已翻译字幕不重复请求；重复下载同一字幕复用轨道；片单队列下一项在条目不属于片单时从首项开始；一起看房间条目晚到自动跳转、断线禁用聊天、离开清理 `?party=`；离场与切条目先上报进度再立即销毁播放器。
- **登录与国际化**：管理侧登录页读取服务端真实版本号；两侧登录页支持登录前语言切换；运行时配置注入版本并传给 `window.Solune.version`；补齐缺失的英文词条与控件可访问名称。

### 🔧 v0.1.3 官方内置插件优化与缺陷修复

- **远程存储插件**：115 网盘下载改用官方 `GET /files/download?pickcode=…` 并兼容 JSON 下载地址与直链流；云盘根路径存在性校验执行真实鉴权请求；115 兼容 `data.list` 分页，夸克校验业务 `code`；WebDAV 校验响应 `href` 与配置同源并拒绝 `..`/反斜杠/控制字符路径；目录遍历上限提高至 2000 并补齐配置校验。
- **远程缓存与存储生命周期**：`RemoteCacheBackend` 排除规则按路径段匹配，修复远程目录排除失效；提前关闭/异常退出也会落盘 manifest；`Storage.enabled` 真正生效，停用存储不可用于路径校验、扫描与文件解析，远程后端瞬时失败不再误标整路径文件缺失；内置存储保护按记录判断，额外本地存储可删除；存储配置非法返回 422。
- **元数据插件**：NFO 跳过空/损坏候选并拒绝 `DOCTYPE/ENTITY` 与超大文件，支持分集 NFO、`mpaa` 分级与 `credits` 编剧；TMDB 正确处理超过 12 季的剧集并校验 `media_type`；豆瓣按媒体类型过滤建议结果并修复多行/属性顺序解析；Bangumi 分集分页抓取、补齐首播日期与集数并缓存搜索；刮削查询补齐 `library_kind`，长缓存键改用哈希。
- **字幕插件**：OpenSubtitles 使用 IMDb/TMDB 外部 ID（剧集用 `parent_*`）并归一化语言别名，返回同一条目的全部字幕文件；伪射手搜索修正 `cnt=15`/`filelist=1` 并兼容 `f`/`f_name` 字段；两者返回原始字节避免破坏 GBK/Big5/UTF-16 字幕，并严格校验 HTTP 200 与 2 MiB 大小限制。
- **AI / 弹幕 / 通知 / 推荐 / 解析规则**：AI 字幕翻译按空行分块（超长 WebVTT 不再截断丢句）、自然语言解析缓存与返回类型校验；弹弹play 支持按集数提示搜索、按作品名优先匹配与非法弹幕清洗；通知插件支持数组事件、通配符展开为具名事件、校验 Bark/企业微信业务错误码并截断超长内容；相似推荐容忍非法年份/评分；`parser.zh` 新增 `[字幕组] 剧名 - 01` 与裸剧名连集数规则，综艺期数支持中文数字；7 种媒体类型补齐常见视频扩展名。
- **插件管理与 UI 插件宿主**：配置抽屉校验 Raw JSON 必须为对象、清空数字不再写入 `null`、热重启失败明确报错；内置插件不再显示可点击的市场更新按钮；UI 插件加载器增加竞态隔离、清理插件注入的 `<style>`、强制重载破坏缓存、浅色主题不再被暗色插件令牌覆盖，`PluginSlot` 增加错误边界；`GuardedHttp` 拒绝非 `http(s)` 协议并在跨主机重定向剥离 `Api-Key` 等凭据；修正 ASS 畸形时间轴、`N/A` 时长探测与在线字幕搜索结果字段长度边界。

### 🛡️ v0.1.2 内核与插件加固

- **存储与媒体库一致性**：移除媒体库路径时只标记该媒体库下的文件缺失，不再误伤共享同一存储与根路径的其它媒体库；`StorageManager` 缓存并复用远程存储后端，在配置更新 / 删除或退出时关闭旧客户端，本地路径解析使用 `safe_join` 防越界；远程缓存改用唯一临时文件与线程安全 manifest 原子写入。
- **官方云盘插件**：阿里云盘 401/403 自动刷新令牌并重试（保留轮换后的 refresh token）；115 与夸克网盘目录支持分页，修复大目录静默截断；远程路径存在性校验只解析目标目录，不再遍历整个云盘目录树。
- **元数据与字幕链路**：`imdb_id` / `tvdb_id` / `tmdb_id` 等外部 ID 统一归一化为 `imdb` / `tvdb` / `tmdb` 并合并迁移旧记录，在线字幕搜索的电影 / 剧集 / 分集上下文都能正确获得 IMDb / TMDB / TVDB ID；PostgreSQL 搜索 `LIKE` 兜底显式转换 JSON `aliases` 列。
- **插件生态**：插件启动失败自动执行 `on_disable` 清理；插件市场更新保留已保存配置；插件列表返回与 manifest 默认值合并后的生效配置，修复配置抽屉直接保存清空默认值；无配置 Schema 的插件在管理侧始终使用原始 JSON 编辑；进程外插件 RPC 容忍非对象 JSON 行并在响应超限 / 进程退出后快速失败。
- **稳定性**：弹幕缓存改为按 provider 组合区分、带 TTL 与 128 条上限的有界 LRU；片头片尾自动探测限制最多 6 集并支持季条目；在线字幕下载（2 MiB）与 AI 翻译结果（5 MiB）增加大小限制并原子写入缓存；签发刷新令牌时清理已撤销 / 过期记录；一起看广播发送增加超时；全局 WebSocket 的 `job.updated` 仅转发给管理员连接。

### 🎨 「日月拾光」设计语言

- 墨夜基底 `#070810`，日金 `#F6B64B` × 月蓝 `#5B8CFF` × 星紫 `#8B6CFF` 的流光渐变；全部设计令牌集中在 [`frontend/tokens/tokens.css`](frontend/tokens/tokens.css)。
- 两套主题：默认「墨夜」深色与「宣纸白」浅色（`html[data-theme="light"]` 令牌覆盖），跟随账号同步到每一台设备。
- 极光流动背景、玻璃拟态面板、Hero 大图缓推、卡片悬浮上浮 + 播放指示、路由过渡、骨架屏、Toast 反馈；尊重 `prefers-reduced-motion`。
- 移动端：底部 5 Tab（首页 · 影视 · 短视频 · 音乐 · 我的），播放条悬停于其上方；桌面：侧边栏 + 顶栏 + 全局搜索。
- PWA：提供 `manifest.webmanifest` 与离线外壳 Service Worker，可添加到主屏幕。
- 管理侧采用 Naive UI 深色主题 + 同一套令牌，桌面优先，窄屏自动折叠侧边栏。

### 🛠️ 现代化的管理侧

- **总览**：条目/文件/容量/用户/待确认统计、媒体库分布条、系统健康自检（ffmpeg、磁盘、插件状态）、可点击搜索的最近入库、活跃播放会话、后台任务；轮询失败保留旧数据并提示重试。
- **媒体库**：向导式创建、多路径与排除目录、扫描进度实时刷新、编辑（变更路径自动标记缺失文件、停用存储标记）、删除（不触碰原始文件）。
- **内容管理**：全库检索与状态筛选、编辑元数据、字段锁、重新刮削、直达用户侧条目页；支持从链接 `?q=` 带入检索词，失败保留旧列表并重试。
- **待确认队列**：并列候选卡片（评分/年份/简介/海报）、一键应用、手动编辑、重新刮削、忽略；加载失败与重试、无刮削源提示。
- **用户管理**：角色、禁用、重置密码、最后一名管理员与自身角色保护、用户名 / 昵称 / ID 搜索与角色 / 状态筛选。
- **插件中心**：运行状态、名称 / ID / 描述搜索与状态筛选、能力与权限标签、配置 Schema 自动表单、热启停/重启、重新扫描插件源、扩展点注册表。
- **插件市场**：签名状态、可见版本、安装 / 更新 / 需确认的卸载，刷新失败保留旧列表。
- **任务中心**：活跃任务 2 秒、空闲 10 秒自动刷新、进度条、取消与重试、失败重试入口。
- **系统**：版本、ffmpeg、数据目录、硬件转码编码器与探测结果、扩展点、任务类型与带重试的审计日志。

### 🚀 开箱即用 · 安全 · 可控

- 默认 SQLite（WAL + 外键 + busy_timeout），零外部服务；`/api/docs` 提供交互式 OpenAPI 文档。
- 认证：Argon2id 密码、短时效 JWT + 单次使用轮换刷新令牌（HttpOnly Cookie）、个人 API Key、按设备撤销会话（公网部署请在反向代理上启用 HTTPS 与登录限流）。
- 首次启动自动生成签名密钥（`secrets.key`，600 权限）；插件出站域名白名单与数据库表前缀强校验；插件前端资源路径穿越防护；图片变量只允许白名单文件名。
- **只读对待你的媒体**：扫描、移动追踪（大小 + 头尾指纹）、缺失标记都不会改动原始文件。

---

## 🚀 快速开始

### 方式一：Docker Compose（推荐，镜像内置 ffmpeg 与前端）

**不需要拉取源码**，直接使用 GHCR 官方镜像。生产环境请按下方「生产部署 → 生产安装 → Docker Compose」创建 `/opt/solune/compose.yaml` 后启动；临时体验也可以直接：

```bash
docker run -d --name solune --restart unless-stopped \
  -p 8000:8000 -v solune-data:/data \
  ghcr.io/thzxxart/solune:0.1.12
```

打开 <http://服务器IP:8000> → 创建管理员 → 进入管理侧 `/admin/` → 新建媒体库 → 自动扫描。

镜像以非 root 用户（UID 10001）运行，`/data` 为数据卷；如改用宿主机目录挂载 `/data`，请确保该目录可被 UID 10001 写入。

### 方式二：PyPI 安装（无需 Node.js）

前置：**Python 3.13+**、`ffmpeg / ffprobe`（用于探测、抽帧与转码）。内核 wheel 已内置构建好的用户侧 Web 与管理后台前端。

```bash
pip install solune                     # 单个包：内核 + 插件 SDK + 21 个官方插件 + 双前端
solune serve --host 0.0.0.0 --port 8000 --data-dir ~/.solune
# 忘记管理员密码：
solune create-admin --username admin --data-dir ~/.solune
```

> v0.1.1 起官方插件与插件 SDK 已全部内置在单个 `solune` 发行包中，不再需要 `solune[official]` extra 或单独安装 `solune-plugin-*` 包（v0.1.0 的拆分包方案因 PyPI 新项目限流已废弃）。

### 方式三：源码运行

前置：**Python 3.13+**、[uv](https://docs.astral.sh/uv/)、**Node.js 22+**、pnpm（`corepack enable`）、**ffmpeg / ffprobe**。

```bash
git clone https://github.com/ThzxxArt/Solune.git
cd Solune

uv sync --all-packages                  # 内核 + 插件 SDK + 21 个官方插件
pnpm --dir frontend install
pnpm --dir frontend build               # 产出 frontend/web/dist 与 frontend/admin/dist

uv run solune serve --host 0.0.0.0 --port 8000 --data-dir ./.solune-data
# 可选：使用 Granian 2 ASGI 运行时
# uv run solune serve --server granian --host 0.0.0.0 --port 8000 --data-dir ./.solune-data
```

| 入口 | 地址 |
|---|---|
| 用户侧 | <http://127.0.0.1:8000> |
| 管理侧 | <http://127.0.0.1:8000/admin/> |
| API 文档（Swagger UI） | <http://127.0.0.1:8000/api/docs> |
| 健康检查 | <http://127.0.0.1:8000/healthz> |

> 默认数据目录 `~/.solune`；忘记管理员密码时：`uv run solune create-admin --username admin --data-dir ./.solune-data`。

### 想先看看它长什么样？生成一套演示媒体

需要 Pillow 与 ffmpeg（Python 依赖里已包含 Pillow）。约 20 秒即可生成 4 部电影、3 部剧集（11 集）、综艺、短剧、6 条短视频、2 张专辑、2 个相册，全部带本地 NFO 与原创渐变海报：

```bash
uv run python scripts/seed_demo.py --out demo-media
```

> 若 `demo-media` 已存在，请加 `--force` 明确覆盖（脚本默认不会删除已有的非空目录）。

然后在管理侧把 `demo-media/movies`、`series`、`variety`、`short-dramas`、`short-videos`、`music`、`photos` 分别建成对应类型的媒体库，点击扫描即可得到与上方截图一致的体验。

更多部署方式（Windows、反向代理 HTTPS、备份、升级、PostgreSQL）见 [`docs/部署指南.md`](docs/部署指南.md)，环境变量见 [`.env.example`](.env.example)。

### 桌面端与移动端

GitHub Releases 提供桌面与移动安装包（正式版由 `release.yml` 构建）：

- **桌面端（Tauri 2）**：Linux `.deb` / `.rpm` / `.AppImage`、Windows NSIS `.exe` / MSI `.msi`、macOS Universal `.dmg`
- **移动端（Capacitor 6）**：Android 签名 APK / AAB；iOS 仅配置 Apple 签名凭据时提供签名 IPA（无 Apple 账号时跳过 IPA，保留 CI 模拟器编译验证）
- **桌面端签名**：配置 Apple / Windows 证书时自动签名与公证；未配置时 Windows / macOS 安装包为未签名构建（SmartScreen / Gatekeeper 会提示）
- 原生壳是自托管服务端的 WebView 客户端，首次启动填写自己的服务器地址（支持 HTTPS 与局域网 HTTP）

版本发布流程与所需 GitHub Secrets 见 [`docs/发布指南.md`](docs/发布指南.md)。企业内网或自建分发可执行 `scripts/verify_release.py --tag v0.1.12` 与 `.github/workflows/release.yml` 进行 dry-run。

---

## 🏭 生产部署：安装、升级、使用与卸载

本节给出一套可直接用于生产环境的完整操作教程。Docker Compose 是推荐部署方式（内置 ffmpeg 与前端）；裸机部署推荐 PyPI + systemd；更多参数与反向代理细节见 [`docs/部署指南.md`](docs/部署指南.md)。

### 一、生产安装

#### 1. Docker Compose（推荐，无需拉取源码）

前置：Docker 24+ 与 Docker Compose v2。镜像 `ghcr.io/thzxxart/solune:0.1.12` 内置 ffmpeg、用户侧 Web 与管理后台，以非 root 用户 UID `10001` 运行。**不需要 `git clone` 仓库**，把下面的 `compose.yaml` 保存到服务器即可。

```bash
# 1. 创建部署目录，并写入可直接使用的 compose.yaml
sudo mkdir -p /opt/solune && sudo chown "$USER":"$USER" /opt/solune
cd /opt/solune
cat > compose.yaml <<'YAML'
services:
  solune:
    image: ${SOLUNE_IMAGE:-ghcr.io/thzxxart/solune:0.1.12}
    container_name: solune
    restart: unless-stopped
    init: true
    security_opt:
      - no-new-privileges:true
    ports:
      - "8000:8000"
    volumes:
      - solune-data:/data
      # 按需挂载自己的媒体目录（建议只读）：
      # - /srv/media/movies:/media/movies:ro
      # - /srv/media/series:/media/series:ro
      # - /srv/media/music:/media/music:ro
      # - /srv/media/photos:/media/photos:ro
    environment:
      SOLUNE_SITE_NAME: 拾光
      # 可选：显式指定密钥（可写在同目录 .env 文件并 chmod 600，不要提交到 Git）
      # SOLUNE_SECRET_KEY: change-me-please
      # 可选：子路径部署
      # SOLUNE_BASE_PATH: /solune
      # 可选：PostgreSQL
      # SOLUNE_DB_URL: postgresql+asyncpg://solune:password@host:5432/solune

volumes:
  solune-data:
YAML

# 2. 按需编辑 compose.yaml（端口、媒体挂载、环境变量）
$EDITOR compose.yaml

# 3. 拉取并启动
docker compose pull
docker compose up -d

# 4. 检查运行状态与健康检查
docker compose ps
docker compose logs -f --tail=100 solune     # Ctrl+C 退出日志跟踪
curl -fsS http://127.0.0.1:8000/healthz
```

浏览器打开 `http://服务器IP:8000`，按向导创建第一个管理员；管理后台位于 `http://服务器IP:8000/admin/`。

生产要点：

- **持久化数据**：命名的 `solune-data` 卷挂载到容器 `/data`，保存数据库、缓存、转码临时文件、`secrets.key` 与插件配置。若改用宿主机目录挂载 `/data`，先执行 `sudo chown -R 10001:10001 /srv/solune/data`。
- **修改端口**：编辑 `compose.yaml` 的 `ports`，如 `"8096:8000"`。
- **反向代理 HTTPS**：公网访问务必在 Caddy / Nginx 终止 TLS；只暴露 80/443，后端仅监听 `127.0.0.1` 或容器内网。Caddy 最小示例（保存为 `/etc/caddy/Caddyfile` 后 `sudo systemctl reload caddy`，Caddy 会自动申请证书并透传 WebSocket）：
  ```caddy
  solune.example.com {
      encode zstd gzip
      reverse_proxy 127.0.0.1:8000
  }
  ```
  Nginx 示例与子路径（`SOLUNE_BASE_PATH=/solune`）细节见 [`docs/部署指南.md`](docs/部署指南.md)；WebSocket（`/api/v1/ws`、`/api/v1/party/*/ws`）与流媒体/HLS 需要透传 Upgrade 并关闭代理缓冲。
- **从源码构建镜像（可选，仅开发者需要）**：先 `git clone` 仓库，再在 `deploy/` 目录执行 `docker compose -f compose.yaml -f compose.build.yaml up -d --build`；生产使用 GHCR 镜像无需此步骤。
- **开机自启**：compose 服务已设置 `restart: unless-stopped`，同时确保宿主机 Docker 服务开机启动（`sudo systemctl enable docker`）。
- **首次备份**（建议上线前先做一次）：见下方「备份与恢复」。

#### 2. PyPI + systemd（裸机生产推荐）

前置：Linux 服务器、Python 3.13+（含 venv；若无可用 `uv` 安装 Python 3.13）、系统 `ffmpeg` / `ffprobe`（用于媒体探测、抽帧与转码）。PyPI 内核 wheel 已内置构建好的双前端，无需 Node.js。

```bash
# 1. 安装系统依赖（以 Debian / Ubuntu 为例；无 ffmpeg 将无法转码与抽帧）
sudo apt-get update
sudo apt-get install -y ffmpeg ca-certificates

# 2. 创建专用系统用户与目录
sudo useradd --system --home-dir /var/lib/solune --create-home --shell /usr/sbin/nologin solune
sudo mkdir -p /opt/solune
sudo chown solune:solune /opt/solune /var/lib/solune

# 3. 创建虚拟环境并安装 Solune（内核 + 21 个官方插件）
sudo -u solune python3.13 -m venv /opt/solune/venv
sudo -u solune /opt/solune/venv/bin/pip install --upgrade pip
sudo -u solune /opt/solune/venv/bin/pip install solune

# 若系统没有现成的 Python 3.13，可改用 uv：
# sudo -u solune uv venv /opt/solune/venv --python 3.13
# sudo -u solune uv pip install --python /opt/solune/venv/bin/python solune

# 4. 验证版本
sudo -u solune /opt/solune/venv/bin/solune version
```

创建 systemd 服务 `/etc/systemd/system/solune.service`：

```ini
[Unit]
Description=Solune media center
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=solune
Group=solune
WorkingDirectory=/var/lib/solune
Environment=SOLUNE_DATA_DIR=/var/lib/solune
Environment=SOLUNE_SITE_NAME=拾光
# 可选：SOLUNE_SECRET_KEY、SOLUNE_DB_URL、SOLUNE_BASE_PATH 等
ExecStart=/opt/solune/venv/bin/solune serve --host 127.0.0.1 --port 8000 --data-dir /var/lib/solune
Restart=on-failure
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now solune
sudo systemctl status solune --no-pager
sudo journalctl -u solune -f                 # 查看日志，Ctrl+C 退出
curl -fsS http://127.0.0.1:8000/healthz
```

- 需要局域网直接访问时，把 `--host 127.0.0.1` 改为 `0.0.0.0` 并放行防火墙 8000 端口；公网环境建议保持 `127.0.0.1` 并由反向代理提供 HTTPS。
- 忘记管理员密码：`sudo -u solune /opt/solune/venv/bin/solune create-admin --username admin --data-dir /var/lib/solune`。
- 若直接以当前用户运行而非 systemd，数据目录默认为 `~/.solune`。

#### 3. 源码运行

适用于二次开发或自定义构建：

```bash
git clone https://github.com/ThzxxArt/Solune.git /opt/Solune
cd /opt/Solune
uv sync --all-packages
corepack enable
pnpm --dir frontend install
pnpm --dir frontend build
uv run solune serve --host 127.0.0.1 --port 8000 --data-dir /var/lib/solune
```

生产环境请使用 systemd 托管 `uv run solune serve`（可把上面 unit 的 `ExecStart` 改为 `/opt/Solune/.venv/bin/solune serve ...`），不要直接在前台终端运行。Granian 运行时可通过 `--server granian` 或 `SOLUNE_SERVER=granian` 启用。

#### 4. 桌面端与移动端安装包

正式构建产物发布在 [GitHub Releases](https://github.com/ThzxxArt/Solune/releases)（桌面/移动壳是自托管服务端的 WebView 客户端，服务端仍需按上面方式部署）：

| 平台 | 安装包与安装方式 |
|---|---|
| Linux | `Solune_0.1.12_amd64.deb`：`sudo apt install ./Solune_0.1.12_amd64.deb`；`.rpm`：`sudo dnf install ./Solune-0.1.12-1.x86_64.rpm`；AppImage：`chmod +x Solune_0.1.12_amd64.AppImage && ./Solune_0.1.12_amd64.AppImage`（如无 FUSE 可加 `--appimage-extract-and-run`） |
| Windows | `Solune_0.1.12_x64-setup.exe`（NSIS，推荐）或 `.msi`，双击按向导安装 |
| macOS | `Solune_0.1.12_universal.dmg`，打开后拖入「应用程序」（Universal，支持 Intel 与 Apple Silicon） |
| Android | `Solune-0.1.12-android.apk`（正式 keystore 签名），允许安装未知来源后安装；`.aab` 用于应用商店分发 |
| iOS | v0.1.12 **不提供签名 IPA**（无 Apple Developer 签名凭据）；可使用 iOS Safari 添加到主屏幕作为 PWA 访问 |

> v0.1.12 说明：Windows 与 macOS 安装包目前为**未签名构建**，系统可能显示 SmartScreen / Gatekeeper 提示；请仅从官方 GitHub Release 下载并核对 `SHA256SUMS.txt`。后续配置对应签名证书后会自动发布签名安装包。
>
> 桌面 / 移动端首次启动会显示服务器设置页：填写 `https://你的域名` 或局域网 `http://服务器IP:8000`（需先在服务器放行端口），应用会探测 `/healthz`（8 秒超时）后进入；地址保存在本机，可在应用设置页「客户端服务器 → 切换服务器」修改（Tauri 桌面壳同时支持菜单 / 托盘「切换服务器…」），或使用 `?setup=1` / `?url=https://...` 强制重新配置。

### 二、备份与恢复

升级、迁移或卸载前务必备份 **数据库 + `secrets.key`**（缺失 `secrets.key` 会影响已签发的登录令牌与插件密钥派生）。原始媒体文件永不被 Solune 修改，不在备份范围内。

**Docker Compose 在线备份**（SQLite 在线备份，不停服）：

```bash
cd /opt/solune
mkdir -p backups

# 通过容器内 Python 对 SQLite 做一致性在线备份
docker compose exec -T solune /app/.venv/bin/python - <<'PY'
import sqlite3
src = sqlite3.connect("/data/solune.db")
dst = sqlite3.connect("/data/backup.db")
src.backup(dst)
dst.close()
src.close()
PY
docker compose cp solune:/data/backup.db "./backups/solune-$(date +%F).db"
docker compose cp solune:/data/secrets.key "./backups/secrets.key"
docker compose exec solune rm -f /data/backup.db

# 可选：完整打包数据卷（含缩略图/插件/缓存等；需短暂停服以保持一致）
# 卷名 = compose 目录名(solune) + 卷名(solune-data)；如修改过目录名请用 docker volume ls 确认
docker compose stop solune
docker run --rm -v solune_solune-data:/data -v "$PWD/backups:/backup" alpine \
  tar czf "/backup/solune-data-$(date +%F).tar.gz" -C /data .
docker compose start solune
```

**PyPI / 源码部署备份**：

```bash
# SQLite 在线备份（不停服）；数据目录按实际 --data-dir 修改，默认 ~/.solune
sudo sqlite3 /var/lib/solune/solune.db ".backup '/var/backups/solune-$(date +%F).db'"
sudo cp /var/lib/solune/secrets.key /var/backups/solune-secrets.key
```

**恢复**：先停止 Solune 服务，备份当前数据后，将数据库文件与 `secrets.key` 放回数据目录，并删除旧的 `solune.db-wal` / `solune.db-shm`（若存在），再启动服务并检查 `/healthz`、登录与媒体库。PostgreSQL 部署请使用 `pg_dump` / `pg_restore` 备份恢复；数据目录结构见 [`docs/部署指南.md`](docs/部署指南.md)。

### 三、升级

升级前建议先阅读 [`CHANGELOG.md`](CHANGELOG.md)，并完成上面的数据库 + `secrets.key` 备份。数据库结构升级由 Alembic 在服务启动时**自动迁移**；回滚需要恢复升级前的数据库备份。

#### 1. Docker Compose 升级

```bash
cd /opt/solune

# 1. 备份（见上）
# 2. 修改 compose.yaml 中的镜像标签，或临时指定目标版本（compose 使用了 ${SOLUNE_IMAGE:-...}）：
export SOLUNE_IMAGE=ghcr.io/thzxxart/solune:0.1.12
# 3. 拉取新镜像并重建容器（保留 /data 卷与媒体挂载）
docker compose pull
docker compose up -d

# 4. 查看启动迁移日志与健康状态
docker compose logs -f --tail=100 solune
curl -fsS http://127.0.0.1:8000/healthz
```

> 使用源码自行构建镜像的开发者：拉取/切换新版本代码后在 `deploy/` 目录执行 `docker compose -f compose.yaml -f compose.build.yaml up -d --build`。

#### 2. PyPI + systemd 升级

```bash
# 1. 备份（见上）
sudo systemctl stop solune
# 2. 升级内核与内置官方插件到最新版本
sudo -u solune /opt/solune/venv/bin/pip install --upgrade solune
# 3. 启动服务（自动执行数据库迁移）
sudo systemctl start solune
sudo systemctl status solune --no-pager
sudo -u solune /opt/solune/venv/bin/solune version
curl -fsS http://127.0.0.1:8000/healthz
```

#### 3. 源码部署升级

```bash
cd /opt/Solune
# 1. 备份数据（见上）
git fetch --tags
git checkout <目标版本 tag，例如 v0.1.12>
uv sync --all-packages
corepack enable
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend build
sudo systemctl restart solune
```

#### 4. 桌面端 / 移动端升级

- 从 GitHub Releases 下载新版本安装包，覆盖安装即可：
  - Linux：`sudo apt install ./Solune_<新版本>_amd64.deb` / `sudo dnf upgrade ./Solune-<新版本>-1.x86_64.rpm`，AppImage 替换文件；
  - Windows：运行新版 `.exe` / `.msi` 安装程序；
  - macOS：打开新 `.dmg` 替换「应用程序」中的 Solune；
  - Android：直接安装新版 APK（必须使用同一发布 keystore 签名，否则系统会提示签名不一致）；
  - iOS：仅在有签名 IPA 时通过对应分发渠道升级；没有签名 IPA 时可继续使用 PWA。
- 桌面 / 移动端只升级容器外壳，业务功能由服务端版本决定；服务端升级后刷新客户端即可（菜单「刷新页面」）。保存的服务器地址与登录状态保留在本机 WebView 存储中。

#### 5. 升级后验收

1. `/healthz` 返回的 `version` 为预期新版本；
2. 管理后台可登录，`系统` 页显示插件、ffmpeg / 转码能力正常；
3. 打开一个媒体库手动扫描、播放一个视频 / 音乐 / 图片；
4. 检查插件中心、定时任务与备份任务；如升级包含硬编码配置或插件大版本变更，按 `CHANGELOG.md` 处理。

### 四、日常使用

1. **初始化**：首次打开 `http://服务器IP:8000` 创建管理员账号（自动成为 admin）；之后普通用户可由管理员在「用户」页创建，或按需开启注册。
2. **建媒体库**：进入 `http://服务器IP:8000/admin/` →「媒体库」→「新建媒体库」→ 选择类型（电影 / 电视剧 / 综艺 / 短剧 / 短视频 / 音乐 / 图片）→ 填写服务器上的**绝对路径**（Docker 部署填写容器内挂载路径，如 `/media/movies`）→ 保存并扫描。推荐媒体目录只读挂载（`:ro`），Solune 不会修改原始文件。
3. **日常访问入口**：

| 入口 | 说明 |
|---|---|
| `http://服务器IP:8000/` | 用户侧（浏览、搜索、播放、片单、一起看、设置） |
| `http://服务器IP:8000/admin/` | 管理后台（媒体库、内容、插件、市场、存储、用户、任务、系统） |
| `http://服务器IP:8000/api/docs` | Swagger API 文档 |
| `http://服务器IP:8000/healthz` | 健康检查（返回 `{"status":"ok","version":"0.1.12"}`） |

4. **插件与扩展**：管理后台「插件」中配置 TMDB / 豆瓣 / Bangumi、字幕、弹幕、AI、通知等官方插件；「存储」中添加 WebDAV / SMB / 云盘；「插件市场」需按 [`docs/部署指南.md`](docs/部署指南.md) 配置签名索引。
5. **常用运维命令**：

```bash
# Docker Compose
docker compose ps                                  # 状态
docker compose logs -f --tail=100 solune           # 日志
docker compose restart solune                      # 重启
docker compose exec solune /app/.venv/bin/solune create-admin --username admin --data-dir /data  # 重置管理员密码

# systemd（PyPI / 源码部署）
sudo systemctl status solune --no-pager
sudo journalctl -u solune -f
sudo systemctl restart solune
sudo -u solune /opt/solune/venv/bin/solune create-admin --username admin --data-dir /var/lib/solune
```

6. **生产安全建议**：通过反向代理启用 HTTPS；不要把 8000 端口直接暴露公网；备份并妥善保管 `secrets.key` 与数据库备份；按需设置 `SOLUNE_ALLOW_REGISTRATION=false`、家长分级与受限媒体库；反向代理层启用登录限流与访问日志。

### 五、卸载

> **卸载前请先备份数据库与 `secrets.key`。** 卸载应用不会删除你挂载的原始媒体文件；但删除数据目录 / 删除数据卷会永久删除数据库、观看历史、插件配置、缓存与 `secrets.key`，无法恢复。

#### 1. 卸载 Docker Compose 部署

```bash
cd /opt/solune

# 停止并删除容器与网络；保留数据卷与原始媒体目录
docker compose down

# 如确认不再需要 Solune 数据，可删除数据卷（不可恢复！）
docker volume ls --filter name=solune          # 确认实际卷名，通常为 solune_solune-data
docker volume rm solune_solune-data
# 或者一步删除容器 + 数据卷：docker compose down -v

# 可选：删除镜像、部署目录与反向代理配置
docker image rm ghcr.io/thzxxart/solune:0.1.12
sudo rm -rf /opt/solune
```

如使用宿主机目录挂载数据（如 `/srv/solune/data`），需自行 `sudo rm -rf /srv/solune/data`；媒体目录（如 `/mnt/media`）按需保留，切勿误删。

#### 2. 卸载 PyPI / systemd 部署

```bash
# 停止并移除 systemd 服务
sudo systemctl disable --now solune
sudo rm -f /etc/systemd/system/solune.service
sudo systemctl daemon-reload

# 删除程序与数据目录（确认已备份！）
sudo rm -rf /opt/solune /var/lib/solune
sudo userdel solune || true
```

如使用默认数据目录，删除 `~/.solune`；如配置了反向代理、防火墙规则或独立数据库（PostgreSQL），一并清理对应站点配置、端口规则与数据库。`ffmpeg` 若不再被其他服务使用，可按系统包管理器卸载（`sudo apt remove ffmpeg`）。

#### 3. 卸载源码部署

```bash
sudo systemctl disable --now solune 2>/dev/null || true
sudo rm -f /etc/systemd/system/solune.service
sudo systemctl daemon-reload
sudo rm -rf /opt/Solune /var/lib/solune
# 若以普通用户运行并使用了默认目录：rm -rf ~/.solune
```

#### 4. 卸载桌面端 / 移动端

| 平台 | 卸载方式 |
|---|---|
| Linux（deb/rpm） | `sudo apt remove solune` 或 `sudo dnf remove solune`；AppImage 直接删除 AppImage 文件 |
| Windows | 「设置 → 应用 → 已安装的应用」找到 Solune 卸载（或运行安装目录中的卸载程序） |
| macOS | 将 `/Applications/Solune.app` 移到废纸篓 |
| Android | 在系统应用管理中卸载 Solune；或连接电脑执行 `adb uninstall com.thzxxart.solune` |
| iOS | 长按主屏幕图标删除应用（如已安装） |

桌面 / 移动端卸载只移除本机客户端与 WebView 本地存储（服务器地址、界面缓存等），**不会影响服务端数据库与媒体文件**；如需彻底清理，请再按上面对应方式卸载服务端。若客户端只是要更换服务器，不必卸载：进入应用设置页「客户端服务器 → 切换服务器」即可。

---

## 🧩 插件系统

### 四类插件

| 类型 | 形态 | 示例 |
|---|---|---|
| `capability` 能力声明型 | 只有 `solune-plugin.toml` | 媒体类型（`kinds.core`）、解析规则（`parser.zh`）、主题（`theme.aurora`） |
| `code` 代码型 | Python 包 + entry point `solune.plugins` | TMDB / 豆瓣 / NFO 刮削源、推荐打分器 |
| `ui` 界面型 | 清单 + 远程 ES Module（`window.Solune.vue` + `ctx.registerSlot`） | `example.hello-ui` 在首页注册「每日拾光」 |
| `service` 服务型 | 独立子进程 + JSON-RPC + OS 沙箱 | `runtime = "process"` 落盘插件（metadata / notification / danmaku / subtitle 代理） |

### 内置插件（21 个，随仓库发布；其中 4 个需外部凭据的插件默认关闭）

> 21 个官方插件都会随单个 `solune` 发行包内置并出现在插件中心。`metadata.bangumi`、`danmaku.dandanplay`、`subtitle.opensubtitles`、`subtitle.assrt` 默认配置为关闭，需要在插件中心启用并填写自己的 Token / API Key；TMDB 需填写 API Key 或 Read Access Token 后生效，豆瓣默认开启但可随时切换。

| 插件 ID | 名称 | 类型 | 扩展点 | 说明 |
|---|---|---|---|---|
| `kinds.core` | 核心影视 · 电影 / 电视剧 | 声明式 | `media.kind` × 2 | 两种最常用的视频类型与识别扩展名 |
| `kinds.media` | 影音相册 · 音乐 / 图片 | 声明式 | `media.kind` × 2 | 专辑结构与相册结构 |
| `kinds.extra` | 综艺 · 短剧 · 短视频 | 声明式 | `media.kind` × 3 | 纯 TOML 扩展出三种中国用户高频类型 |
| `parser.zh` | 中文文件名解析规则包 | 声明式 | `filename.parser` | 字幕组、国产剧、综艺、短剧、电影年份、裸剧名连集数、裸 `S01E01`/`01` 等 13 条规则 |
| `metadata.nfo` | 本地 NFO 元数据 | 代码 | `metadata.provider` | 读取 `movie.nfo` / `tvshow.nfo` / 分集 NFO 与本地海报、背景、Logo（支持嵌套评分、合集与大小写不敏感图片）；优先级 100，离线可用 |
| `metadata.tmdb` | TMDB 刮削源 | 代码 | `metadata.provider` | 中文标题/简介/海报/演职员/分集标题；需在插件配置里填写自己的 TMDB API Key 或 Read Access Token |
| `metadata.bangumi` | Bangumi 番组计划 | 代码 | `metadata.provider` | Bangumi v0 API：动画 / 剧集搜索、评分、标签、海报与分页分集；默认关闭，可选填访问令牌 |
| `metadata.douban` | 豆瓣刮削源（实验性） | 代码 | `metadata.provider` | 解析公开页面获取评分/简介/类型/地区/海报；带 7 天缓存并遵循使用条款；页面改版可能失效 |
| `recommend.similar` | 相似推荐打分器 | 代码 | `recommend.similar` | 类型 ×2、标签 ×1、年份相近、同合集、评分加权 |
| `notify.webhook` | Webhook 通知渠道 | 代码 | `notification.channel` | 订阅入库 / 元数据更新 / 扫描结束 / 追更事件并向自定义 URL POST JSON，可对接企业微信机器人、Bark、n8n 等；支持事件名数组与 `*` |
| `notify.bark` | Bark 通知渠道 | 代码 | `notification.channel` | 通过 Bark 服务向 iPhone 推送追更 / 入库 / 扫描通知，校验 Bark 返回码 |
| `notify.wecom` | 企业微信群机器人 | 代码 | `notification.channel` | 向企业微信群机器人 Webhook 推送 Markdown 通知并校验 `errcode`，超长消息自动截断 |
| `danmaku.dandanplay` | 弹幕 · 弹弹play | 代码 | `danmaku.provider` | 按剧名与集数匹配弹弹play 弹幕库并拉取弹幕（开放平台 AppId/AppSecret 必填，请求按秒级时间戳与路径签名）；默认关闭 |
| `subtitle.opensubtitles` | 字幕搜索 · OpenSubtitles | 代码 | `subtitle.provider` | OpenSubtitles.com REST API：按 IMDb / TMDB 外部 ID 与语言搜索全部字幕文件并保留原始编码；需填写自己的 API Key |
| `subtitle.assrt` | 字幕搜索 · 伪射手 | 代码 | `subtitle.provider` | 伪射手（assrt.net）开放 API 搜索与下载中文字幕，保留原始编码；需填写自己的 Token |
| `ai.openai` | AI 助手 · OpenAI 兼容 | 代码 | `search.assistant` + `subtitle.processor` | 兼容 OpenAI `/chat/completions`：自然语言搜索解析与分块字幕翻译；支持无 API Key 的自建兼容端点，默认官方端点未填 Key 时回退本地理解 |
| `storage.webdav` | 存储后端 · WebDAV | 代码 | `storage.backend` | 递归 PROPFIND + GET 读取 WebDAV / Nextcloud / 坚果云目录，按需缓存到本地；校验同源与路径安全 |
| `storage.smb` | 存储后端 · SMB / CIFS | 代码 | `storage.backend` | 通过 smbprotocol 读取 Windows 共享 / NAS / Samba 共享并缓存；填写服务器、共享名与账号 |
| `storage.cloud` | 存储后端 · 云盘 | 代码 | `storage.backend` | 使用自有账号凭据读取阿里云盘（`refresh_token` + `drive_id`）、115 或夸克（`cookie`）并缓存；`provider` 选择云盘类型 |
| `theme.aurora` | 流光极光 · 默认主题 | 声明式 | `theme` | 通过 `tokens` 注入品牌色 CSS 变量 |
| `example.hello-ui` | 每日拾光 · 首页示例插件 | 界面 + 声明式 | `ui.slot` | 演示远程 ESM 前端扩展，禁用即从首页消失 |

> 依赖外部服务的刮削 / 弹幕 / 字幕 / AI 插件均支持在插件中心填写自己的凭据，并可通过自定义 API 地址指向自建镜像或本地 OpenAI 兼容端点（清单以 `net.outbound_config` 显式声明可放行的配置主机，见插件开发指南）。

### 看一眼插件长什么样

声明式媒体类型（`plugins/kinds-extra` 节选）：

```toml
[[capabilities]]
point = "media.kind"
name = "short_drama"

[capabilities.meta]
kind = "short_drama"
library_kind = "short_drama"
label = "短剧"
icon = "zap"
structure = "series"         # single | series | album | photo_album
episode_label = "集"
extensions = ["mp4", "mkv", "mov", "ts", "flv", "webm", "m4v"]
accent = "#E86A8A"
```

代码型刮削源：

```python
class TmdbPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        ctx.register("metadata.provider", "tmdb", TmdbProvider(ctx), priority=80,
                     kinds=["movie", "series", "variety", "short_drama"])
```

界面型插件（`plugins/example-hello-ui/.../ui/entry.js` 节选）：

```js
export default {
  activate(ctx) {
    const { h, ref, computed } = window.Solune.vue
    const DailyQuote = { setup() { /* ... */ return () => h('section', /* ... */) } }
    ctx.registerSlot('home.sections', { id: 'daily-quote', order: 90, component: DailyQuote })
  },
}
```

完整参考（清单字段、全部扩展点、`PluginContext`、权限模型、四个从零开始的示例、落盘插件、调试与发布）见 **[`docs/插件开发指南.md`](docs/插件开发指南.md)**。

---

## 🏗️ 架构

```
 ┌────────────────────────── 客户端 ──────────────────────────┐
 │  用户侧 Web / PWA (Vue 3)      管理侧 (Vue 3 + Naive UI)    │
 │  远程 ESM 插件模块（import() + window.Solune）              │
 └───────────────┬───────────────────────────┬────────────────┘
                 │ HTTPS · WebSocket · HLS · Range
 ┌───────────────▼───────────────────────────▼────────────────┐
 │             Solune Server（Python 3.13 · asyncio 单进程）    │
 │  ┌ HTTP 网关 (FastAPI)：认证 → 权限 → 限流 → 审计 → 路由 ┐  │
 │  ├ 插件运行时：发现 · 清单校验 · 权限网关 · 扩展点注册表   ┤  │
 │  │              事件总线 · 任务队列 · 热启停 · 前端模块托管  │  │
 │  ├ 核心服务：媒体库 · 扫描/识别/刮削 · 播放决策 · HLS 会话  ┤  │
 │  │      一起看放映厅(WebSocket) · 片单 · 跳过标记 · 硬件探测 ┤  │
 │  │      统一搜索(FTS5) · 图片管线 · 收藏/进度               ┤  │
 │  ├ 基础设施：SQLite(WAL)/PostgreSQL + Alembic · 存储管理器（本地/远程缓存） ┤  │
 │  └──────────────┬───────────────────────┬────────────────┘  │
 └─────────────────┼───────────────────────┼───────────────────┘
                   │ 只读                       │ 按需
           本地磁盘 / 挂载卷            ffmpeg / ffprobe 子进程
                                          （探测、抽帧、HLS 转码）
```

**仓库结构**

```
Solune/
├── backend/                    # 内核 + FastAPI 服务（包 solune，Alembic 迁移 + 281 项 pytest 测试）
├── packages/sdk-python/        # solune-plugin-sdk：插件稳定契约源码，构建发布包时自动打入 solune wheel
├── plugins/                    # 21 个官方插件源码（声明式 TOML + Python + 远程 ESM UI），构建时自动打入 solune wheel
├── frontend/
│   ├── tokens/tokens.css       # 「日月拾光」设计令牌（用户侧与管理侧共用，含宣纸白浅色覆盖）
│   ├── web/                    # 用户侧 SPA（Vue 3 + Pinia + Vue Query + Artplayer + hls.js）+ Vitest 测试
│   └── admin/                  # 管理侧 SPA（Vue 3 + Naive UI）+ Vitest 测试
├── e2e/                        # Playwright E2E、视觉回归基线与文档截图生成（独立 npm 工程，71 项测试）
├── native/shell/               # 桌面 / 移动壳共用连接设置页与离线错误页（严格 CSP + /healthz 探测）
├── desktop/tauri/              # Tauri 2 桌面壳（Rust 菜单/托盘、导航边界、7 项单元测试、全平台图标）
├── mobile/capacitor/           # Capacitor 6 移动壳（已提交 Android / iOS 工程，动态服务器配置 + 9 项 JVM 单测）
├── assets/branding/            # 品牌资产：SVG 横幅、主标、横版 Logo、favicon 与 PNG 图标
├── deploy/                     # Dockerfile、compose.yaml、compose.build.yaml、Caddyfile、nginx.conf
├── docs/                       # 设计方案、插件开发指南、部署指南、发布指南、API 参考、界面截图
├── scripts/seed_demo.py        # 合成演示媒体生成器（Pillow + ffmpeg）
├── scripts/system_test.py      # 真实服务器全量系统测试（106 API 操作 / RBAC / 并发负载 / 备份恢复）
├── scripts/verify_release.py   # 发布版本一致性、tag 与打包脚本校验
└── .github/workflows/
    ├── ci.yml                  # 8 个 Job：后端、前端、Python 包、E2E、Tauri 桌面、Android、iOS、Docker
    └── release.yml             # tag 发布：PyPI、GHCR、三平台桌面、Android/iOS、GitHub Release
```

**技术选型一览**

| 层 | 选型 |
|---|---|
| 后端 | Python 3.13、FastAPI、Pydantic v2、SQLAlchemy 2.0 async、Alembic、SQLite（WAL + FTS5）/ PostgreSQL（tsvector GIN）、Uvicorn（默认）/ Granian 2（`--server granian`） |
| 媒体 | ffmpeg / ffprobe、Pillow + pillow-heif、mutagen、jieba、pypinyin、OpenCC、smbprotocol、httpx |
| 安全 | Argon2id、PyJWT、单次使用轮换刷新令牌、个人 API Key、cryptography（Ed25519）、bubblewrap / POSIX rlimits |
| 前端 | Vue 3.5 + TypeScript + Vite、Pinia、TanStack Vue Query、Artplayer、hls.js、JASSUB（ASS 特效字幕）、自研相册灯箱（键盘/滑动切换）、Naive UI（管理侧）、自研响应式 i18n（zh-CN / en） |
| 工具链 | uv workspace、pnpm workspace、ruff、vue-tsc、pytest + pytest-cov（thread + greenlet）、Vitest + @vue/test-utils + jsdom、Playwright（E2E + 视觉基线）、GitHub Actions、Docker 多阶段构建 |
| 部署 | Docker 多阶段构建、docker compose、Caddy / Nginx 示例、子路径 `SOLUNE_BASE_PATH`、Tauri 2 桌面壳 / Capacitor 6 移动壳 |

**代码规模速览**（v0.1.12 · 桌面与移动客户端体验优化及缺陷修复）：后端、插件 SDK 与 21 个官方插件合计约 2.3 万行 Python；用户侧约 2.0 万行、管理侧约 0.7 万行 Vue/TS；原生壳含 Tauri 2 + Rust 托盘/菜单/窗口状态与 Capacitor 6 Android/iOS 工程；测试侧包含 305 项后端 pytest（26 个测试文件）、634 项前端 Vitest（Web 447 + Admin 187，68 个测试文件）、71 项 Playwright E2E / 视觉 / 质量 / 验收 / 原生壳测试（42 张视觉基线截图 + 43 张文档截图）、11 项 Rust 单测、11 项 Android JVM 单测，以及 456 项真实服务器全量系统检查（107/107 OpenAPI 操作、RBAC、并发负载、备份恢复、Granian 运行时）。

---

## 🧪 测试与质量

拾光把「可验证」当作功能的一部分：后端、两个前端应用与真实浏览器 E2E 都有独立的覆盖率门槛，并在 CI 中并行校验。

| 层级 | 工具与位置 | 规模 | 覆盖率 / 视觉基线 |
|---|---|---|---|
| 后端（内核 + SDK + 21 个插件） | pytest · `backend/tests/` | 305 项 / 26 个测试文件 | **87.17%（87.2%）**（语句 10564 / 分支 3662，语句 + 分支，`--cov-fail-under=85`） |
| 用户侧 Web | Vitest + @vue/test-utils + jsdom · `frontend/web/tests/` | 447 项 / 48 个文件 | 语句 98.07% · 分支 89.22% · 函数 98.24%（阈值 85%） |
| 管理后台 | Vitest + @vue/test-utils + jsdom · `frontend/admin/tests/` | 187 项 / 20 个文件 | 语句 99.01% · 分支 90.68% · 函数 92.42%（阈值 85%） |
| E2E 与视觉回归 | Playwright · `e2e/` | 71 项（用户侧 9、管理侧 8、移动端 2、一起看 1、视觉 25、全页面质量巡检 6、子路径真实部署 1、全链路验收 6、原生壳 13） | **42 张** `toHaveScreenshot` 基线（桌面 + 移动 + 深色 / 浅色 / English + 弹窗 + 存储页；平板布局由全页面质量巡检覆盖） |
| 原生桌面壳 | Tauri 2 · `desktop/tauri/` | 11 项 Rust 单测 | `cargo fmt` / `clippy -D warnings` / `cargo test` 通过，Linux `.deb` / `.rpm` 打包成功；发布工作流覆盖 Linux / Windows / macOS |
| 原生移动壳 | Capacitor 6 · `mobile/capacitor/` | 11 项 Android JVM 单测 | `testDebugUnitTest` 通过；签名 release APK / AAB 构建结果见 Release 记录（`versionName 0.1.12`，`versionCode 13`，minSdk 22 / targetSdk 34），CI 增加 iOS 模拟器编译 |
| Python 分发包 | `uv build --package solune` + `scripts/verify_python_dist.py` / `smoke_python_dist.py` | 1 个 sdist + 1 个 wheel（内置 SDK、21 个官方插件与双前端） | **单包 2 个分发文件**元数据/内置资源/入口点校验通过，`twine check` 通过；干净虚拟环境安装后真实启动、双前端与 21 个插件发现冒烟通过 |
| 真实服务器全量系统测试 | `scripts/system_test.py` | 456 项检查 / 107 个 OpenAPI 操作 | **107/107** 操作覆盖、36 个管理操作 RBAC 回放 122 次、20 并发 140 请求（57.8 RPS，p50 297.4ms，p95 580.2ms，max 688.9ms）、真实 WebSocket / 插件链路、备份恢复与 Granian 运行时（含注册流程）验证 | 后端 CI Job 执行 |
| CI | GitHub Actions · `.github/workflows/ci.yml` | 8 个 Job | 后端 lint/format/覆盖率/系统测试、前端 typecheck/单测覆盖率/构建、Python 分发包构建与 wheel 冒烟、Playwright E2E + 视觉基线、Tauri fmt/clippy/test/Linux `.deb`、Android 单测 + debug APK、iOS 模拟器编译、Docker 构建与非 root 容器冒烟 |
| Release | GitHub Actions · `.github/workflows/release.yml` | 11 个 Job | tag 触发：复用 CI 门禁、PyPI Trusted Publishing/Token、多架构 GHCR、Linux / Windows / macOS 桌面安装包、Android 签名 APK/AAB、iOS 签名 IPA、GitHub Release + `SHA256SUMS.txt`；支持手动 dry-run |

- 后端测试真实运行 ffmpeg / ffprobe 合成媒体（非 mock），并包含独立回归测试 `test_acceptance_fixes.py`、`test_v012_improvements.py`、v0.1.3 的 `test_v013_plugin_improvements.py`、v0.1.4 的 `test_v014_interface_improvements.py`、v0.1.5 的 `test_v015_client_improvements.py`、v0.1.6 的 `test_v016_kernel_plugin_improvements.py` 与 v0.1.7 的 `test_v017_kernel_plugin_improvements.py` 与 v0.1.8 的 `test_v018_interface_improvements.py` 与 v0.1.9 的 `test_v019_kernel_plugin_improvements.py` 与 v0.1.10 的 `test_v0110_kernel_plugin_improvements.py` 与 v0.1.11 的 `test_v0111_interface_improvements.py` 与 v0.1.12 的 `test_v0112_client_improvements.py`（偏好白名单 / 会话断开 / 管理侧输入与路径校验 / 审计过滤 / 片单协作者 / 转码失败与 HLS 禁用用户 / 助手真实分页 / 元数据边界 / 弹弹play / NFO / TMDB / OpenSubtitles / 市场签名与 semver / SDK 下载校验 / 远端字幕缓存指纹 / WS 匿名隔离 / 桌面下载与窗口状态 / Android 路径范围与保存暂存 / PWA 子路径与更新提示 / 原生桥取消与客户端信息）（SQL 单引号守卫、RPC 写入取消、任务 worker 容错 / 重试串行、存储路径异常占位、图片 key 校验、WS 账号状态 / 踢下线与票据上限、`/auth/register`、放映厅 / 收藏 / 追更 / 标记 / 播放进度并发 upsert、MP4 标签与合辑 / 容器计数、字幕大小写与 Big5 解码、片头章节 / 未知时长、助手清理、元数据与插件容错）：覆盖认证与权限、扫描 / 移动追踪 / 刮削（TMDB / 豆瓣 / Bangumi / NFO 假 HTTP）、待确认队列、播放决策与 HLS、字幕转换与内封提取、ASS 原始字幕、搜索（FTS5 / PostgreSQL 方言 / 拼音 / 繁简）、片单（含分享 / 协作 / 导入导出）、一起看 WebSocket、跳过标记 / 社区建议 / 自动探测算法、硬件编码探测（VA-API 参数与回退）、转码并发槽位与负载统计、海报四模板、远程存储插件（WebDAV / SMB / 云盘假客户端与完整远程扫描/播放链路）、插件运行时权限网关（含配置 URL 白名单）、SPA 托管与 `base_path` 子路径、CLI（含 Granian 运行时分派）、弹幕聚合、在线字幕搜索与翻译、AI 自然语言搜索与分块翻译、插件市场（签名 / 镜像 / 安装更新卸载 / 安全解压）、进程外插件 JSON-RPC 与 OS 沙箱规格、DLNA 投屏、家长分级（含继承链 / 媒体文件 / 海报 / 跳过标记 / 计数）、图形字幕过滤与 UTC 时间输出。
- 覆盖率配置为 `concurrency = ["thread", "greenlet"]`，以正确追踪 SQLAlchemy 异步会话跨越 greenlet 的代码行。
- 前端测试覆盖全部 `src/**/*.ts` 与 `.vue`（lib、stores、components、views、router、main），mock `@/lib/api`、Artplayer、hls.js、Naive UI 等外部依赖。
- E2E 使用 `e2e/scripts/start-server.mjs` 启动真实 `solune serve`（独立临时数据目录 + 已构建的两个前端），`e2e/scripts/seed.mjs` 仅通过公开 HTTP API 生成 7 个媒体库、观看进度、收藏、片单、跳过标记、第二个用户与插件配置；`prefers-reduced-motion` + 固定时钟 + 动态区域遮罩保证视觉基线稳定。
- **全页面质量巡检**（`e2e/tests/quality.spec.ts`）：中文与 English 双语言、桌面 / 平板 768×1024 / 移动端 390×844 三档视口，遍历用户侧 15 个页面与管理侧 10 个页面，并打开搜索面板、管理侧全部主要弹窗 / 配置抽屉与移动端播放器及弹幕菜单，检查运行时 `pageerror`、页面内容、横向溢出、交互控件可访问名称、图片 `alt` 与表单控件关联标签（已借此修复设置页开关、管理端搜索框、插件启停开关、播放器移动端按钮与全部管理侧弹窗表单缺失的可访问名称，以及后台任务页 6px 溢出）。
- **真实子路径部署 × E2E**（`e2e/tests/basepath.spec.ts`）：启动 `SOLUNE_BASE_PATH=/solune` 真实服务器，验证重定向、HTML `<base>` / 运行时配置注入、PWA manifest、相对化 PWA 资源链接、Cookie Path、深链接/资产加载、管理后台全部返回用户侧链接与条目链接、登录页返回链接与 WebSocket 全链路。
- **全链路验收 × E2E**（`e2e/tests/web-acceptance.spec.ts`）：新用户首次引导 / 重看引导与账号偏好跨设备同步（用户侧 + 管理侧语言 / 主题 / TV 模式）、家长控制分级设置与超龄内容过滤、片单编辑 / 队列播放 / 导出文件下载 / 文件导入 / 海报模板切换、曲目与照片独立详情、播放器画质档位与 TV 遥控器媒体键、投屏暂停 / 继续 / 停止控制、管理后台媒体库（含受限库用户多选与排除目录）/ 存储 / 用户 / 插件配置真实创建编辑删除，以及管理侧登录页版本与登录前语言切换、插件中心搜索筛选。
- **真实服务器全量系统测试**（`scripts/system_test.py`）：与 OpenAPI 自动对账实现 107/107 操作实测覆盖；完整管理操作匿名 401 / 普通用户 403 权限矩阵回放；受限媒体库、家长分级（含媒体流 / 海报 / 跳过标记 / 弹幕 / 字幕 / 一起看 / 片单与计数）、API Key、刷新令牌轮换、路径穿越；真实 WebSocket 一起看房间控制 / 聊天 / 权限；基于本地假 HTTP 服务的真实插件运行时链路（WebDAV 远程扫描与播放、Bangumi / TMDB / 豆瓣刮削与待确认、OpenAI 搜索与字幕翻译、弹弹play 弹幕、OpenSubtitles 下载、Webhook 追更通知、签名市场安装 / 更新 / 卸载 + 进程外插件）；在线备份恢复与重启；Granian 运行时实例验证（含默认关闭注册拒绝、开启注册与重复用户名冲突流程）。
- **原生壳 × E2E**（`e2e/tests/native-shell.spec.ts`）：通过真实静态服务器加载 `native/shell` 设置页并连接真实 Solune 服务器（含 `/solune` 子路径部署），覆盖地址校验 / 协议与凭据拒绝 / 归一化 / 查询串与片段拒绝 / 空格拒绝、不可达探测失败与重试、HTTP 错误 / 非 Solune 响应 / 超时 / 离线分类、成功保存与自动连接、`?setup=1` / `?url=`、清除已保存地址（含取消进行中的自动连接与原生桥 `clearLastUrl`）、已保存服务器不可达恢复、损坏本地地址回退原生桥、`SoluneNative` 原生桥接（不跳转 WebView）、Tauri 注入桥在设置页显示服务器卡片与客户端信息并触发重配置、离线错误页重试 / 切换服务器与窄屏无溢出可访问性；共 13 项。
- **原生桌面 / 移动壳构建**：Tauri 2 桌面壳通过 `cargo fmt -- --check`、`cargo clippy --all-targets -- -D warnings`、11 项 Rust 单元测试（本地设置页 URL / origin 锁定 / 外部链接分类 / 重置地址 / 重配置动作 / 同源新窗口 / 注入桥脚本 / 窗口状态解析与文件持久化 / 缩放边界 / 下载目录回退）与 Linux `.deb` 打包校验；Capacitor 6 移动壳通过 11 项 Android JVM 单测（7 项 `ServerUrlPolicy` URL 策略含子路径范围 + 3 项 `DownloadPolicy` 文件保存 / MIME 策略 + 1 项 Capacitor 模板）、`assembleDebug` 与正式 keystore 的 `assembleRelease bundleRelease` 签名 APK / AAB（`apksigner verify` 与 `jarsigner -verify` 通过，缺签名时 release 构建快速失败）；CI 增加 iOS plist 校验与模拟器编译；发布工作流覆盖 Linux / Windows / macOS 桌面安装包与 Android / iOS 签名包。
- **发布与安装包工程**：`scripts/verify_release.py` 校验 73 个版本标记与 tag 一致，并校验 Android `versionCode` 与 iOS `CURRENT_PROJECT_VERSION` 一致，同时校验三份品牌 Logo 版本徽章、`uv.lock` / `Cargo.lock` / `package-lock.json` 版本以及原生客户端安全 / 打包约束（`%BASE_URL%` PWA 资源、Tauri capability / CSP、iOS 后台音频与加密声明、Web manifest）；单个 `solune` Python 发行包（内核 + 插件 SDK + 21 个官方插件 + 双前端）经 archive 校验、`twine check` 与干净环境真实启动冒烟；Docker 镜像改用非 root UID 10001 并带 OCI 标签与容器运行时冒烟（CI 动态校验版本标签与 `/healthz`）；`release.yml` 支持 tag 正式发布与手动 dry-run（聚合产物 + `SHA256SUMS.txt` 校验，部分 Android Secrets 明确报错），所需凭据与步骤见 [`docs/发布指南.md`](docs/发布指南.md)。
- 视觉回归基线位于 `e2e/tests/visual.spec.ts-snapshots/`；文档截图 `docs/screenshots/` 由 `e2e/tests/docs.screenshots.spec.ts` 真实运行生成。完整多维测试报告见 [`docs/测试报告.md`](docs/测试报告.md)。

```bash
# 后端：lint + 格式 + 覆盖率门槛 + 真实服务器全量系统测试
uv run ruff check backend packages plugins scripts && uv run ruff format --check backend packages plugins scripts
uv run pytest -p no:logging --cov=solune --cov-branch --cov-fail-under=85
uv run python scripts/system_test.py --report system-test-report.json

# 前端：类型检查 + 两个应用的覆盖率门槛 + 构建
pnpm --dir frontend install
pnpm --dir frontend -r typecheck
pnpm --dir frontend test          # 等价于 pnpm -r test:coverage
pnpm --dir frontend build

# 原生壳：Tauri 格式/检查/单测/Linux 打包 + Android 单测/签名 release（需临时 keystore）
cd desktop/tauri && npm ci && (cd src-tauri && cargo fmt -- --check && cargo clippy --all-targets -- -D warnings && cargo test) && npx tauri build --bundles deb,rpm
cd ../../mobile/capacitor && npm ci && npx cap sync android && cd android && ./gradlew testDebugUnitTest assembleDebug assembleRelease bundleRelease --no-daemon

# 发布工程：版本一致性 / Python 分发包 / wheel 冒烟 / 资产聚合
python3 scripts/verify_release.py --tag v0.1.12
python3 scripts/prepare_python_dist.py && uv build --package solune --out-dir dist/python
python3 scripts/verify_python_dist.py --dist dist/python --version 0.1.12
python3 scripts/smoke_python_dist.py --dist dist/python --version 0.1.12
python3 scripts/assemble_release_assets.py --input dist --output release --version 0.1.12
python3 scripts/prepare_python_dist.py --clean

# E2E + 视觉回归（需先构建前端；首次会自动生成 demo-media 并初始化数据）
cd e2e && npm ci && npx playwright install chromium && npx playwright test

# 重新生成 docs/screenshots（43 张真实截图）
cd e2e && npm run docs:screenshots
# 视觉基线有意变更时更新基线
cd e2e && npm run test:update
```

---

## 🗺️ 路线图

拾光从 `0.1.0` 起步，以下如实区分「已经可用」与「仍在路上」。

### ✅ 已实现（v0.1.0 基础 + M2 + M3 + M4 收尾）

- [x] 插件运行时：entry points 发现、清单校验与 `solune_api` 兼容检查、依赖排序、权限声明、事件总线、任务队列、热启停、API 路由热挂载
- [x] 声明式能力：`media.kind`、`filename.parser`、`theme`、`transcode.profile`；落盘插件目录与重新扫描
- [x] 界面型插件：`/api/v1/plugins/ui`、远程 ESM 加载、`window.Solune.vue`、`home.sections` 插槽（`example.hello-ui`）
- [x] 7 种媒体类型（电影、电视剧、综艺、短剧、短视频、音乐、图片）与目录结构归组
- [x] 扫描管线：枚举 → 增量比对 → 探测 → 解析 → 归组 → 刮削 → 抽帧/缩略图 → FTS 索引；移动/改名追踪、缺失标记
- [x] 刮削：NFO 本地来源、TMDB（中文、分集标题、演职员、缓存）、Bangumi（v0 API，默认关闭）、豆瓣（实验性、缓存）、置信度阈值与待确认队列
- [x] 搜索：jieba + FTS5、拼音全拼/首字母、繁简互通、联想与 `⌘K` 搜索面板；AI 自然语言搜索（本地启发式回退）
- [x] 播放：客户端能力探测、可解释决策、直链 Range、重封装（视频 copy）、HLS 转码（libx264/AAC + 硬件编码自动探测/回退）、会话心跳与回收、播放信息面板、自动连播偏好、续播进度
- [x] 字幕：外挂 SRT/ASS/VTT 与内封文本字幕 → WebVTT；轨道选择菜单；按季集编号匹配外挂字幕文件名；在线字幕搜索（OpenSubtitles / 伪射手）与 AI 字幕翻译
- [x] 用户侧：登录/初始化、首页、浏览/筛选、详情（剧集/专辑/相册）、电影与剧集播放器、音乐库与常驻播放条/正在播放页、图片库与灯箱、短视频 Feed、搜索、播放历史与收藏、PWA 壳
- [x] 管理侧：总览、媒体库（可见性 / 白名单）、内容管理（搜索/编辑/字段锁/年龄分级/重新刮削）、插件中心（配置表单/Schema/扩展点）、插件市场、待确认、用户、任务中心、系统与审计日志
- [x] M2 · 片单 / 合集：片单列表、详情、新建/删除、加入/移除条目、片单一键播放
- [x] M2 · 一起看：WebSocket 放映厅、邀请链接/房间号、房主控制同步（播放/暂停/拖动）、成员列表、实时聊天
- [x] M2 · 跳过片头片尾：用户级标记、按剧集继承、播放器「跳过片头/片尾」按钮与起终点记录菜单；同好推荐（社区中位数建议）与一键采纳
- [x] M2 · 设置与主题：墨夜 / 宣纸白浅色主题、账号偏好同步、自动连播、昵称、改密码、API 密钥管理
- [x] M2 · 播放器手势与 HUD：左半屏亮度、右半屏音量、横滑快进快退、长按 2× 倍速
- [x] M2 · 硬件加速转码：NVENC / QSV / AMF / VideoToolbox 自动探测，优先使用并在失败时回退 `libx264`；系统页展示
- [x] M2 · 通知插件：`notification.channel` 扩展点 + `notify.webhook`（入库 / 元数据更新 / 扫描结束）；M3 扩展追更事件与 Bark / 企业微信渠道
- [x] M3 · 弹幕：`danmaku.provider` + `danmaku.dandanplay` 插件；Canvas 弹幕层、透明度 / 速度 / 字号 / 屏蔽词设置
- [x] M3 · 追更：剧集订阅（`/me/subscriptions`）、扫描新剧集事件 `watchlist.new_episode`、详情页铃铛与「我的追更」；官方 `notify.bark` / `notify.wecom` 渠道
- [x] M3 · 片单分享与协作：公开只读分享链接与 `/shared/collections/:token` 页面、导出 / 导入 JSON、协作者（owner / editor）
- [x] M3 · 分享海报：Pillow 实时合成 1080×1440 海报，详情页预览与下载
- [x] M3 · TV 焦点模式：`?tv=1` 或设置页开关，方向键空间导航、焦点高亮与更大字号
- [x] M3 · 插件市场：签名索引（Ed25519 + SHA-256）、镜像回退、安全解压、安装 / 更新 / 卸载 API 与管理侧页面
- [x] M3 · 进程外插件：`runtime = "process"` 子进程 JSON-RPC 代理（metadata / notification / danmaku / subtitle + 事件转发）、最小环境变量、超时与崩溃隔离
- [x] M3 · 内容源插件：`metadata.bangumi`、`danmaku.dandanplay`、`subtitle.opensubtitles`、`subtitle.assrt`
- [x] M3 · AI 插件：`ai.openai`（OpenAI 兼容）自然语言搜索 + 字幕翻译；未配置时回退本地启发式
- [x] M3 · 多用户访问控制与家长分级：受限媒体库 + 白名单、条目年龄分级与 `parentalMaxAge`，全链路过滤
- [x] M3 · DLNA 投屏：SSDP 发现、AVTransport SOAP 控制、播放器投屏面板
- [x] M3 · 原生壳：Tauri 2 桌面壳（`desktop/tauri`）与 Capacitor 6 移动壳（`mobile/capacitor`）共用 `native/shell` 服务器配置 / 探测 / 离线恢复页；桌面托盘、菜单、同源导航边界；Android 动态服务器配置与返回键处理；iOS 后台音频声明与外部链接浏览器插件；Media Session 锁屏 / 媒体键集成与离线提示
- [x] M4 · 远程存储插件：WebDAV / SMB / 阿里云盘 / 115 / 夸克（`storage.backend` 扩展点、按需缓存、管理侧「存储」页与媒体库存储选择）
- [x] M4 · PostgreSQL 全文检索方言适配：`tsvector` + GIN + `to_tsquery` 与拼音前缀索引（方言 DDL / 查询与 SearchService 分支测试）
- [x] M4 · English i18n：用户侧与管理侧完整英文词典、界面语言切换与持久化、日期与 Naive UI locale 同步
- [x] M4 · ASS 特效字幕：JASSUB（libass WASM）渲染、原始 ASS 接口、内封 ASS 提取、WebVTT 回退
- [x] M4 · 跳过片头自动探测：章节解析 + 跨集音频指纹对齐、缓存与播放器一键探测
- [x] M4 · 硬件加速进阶：VA-API 编码器与设备节点、编码器逐个自检回退、并发转码槽位排队、每会话 CPU / 分片负载统计
- [x] M4 · 分享海报自定义模板：四套模板 + 强调色 + 模板列表 API + 详情页切换
- [x] M4 · TMDB / 豆瓣更多字段：演职员头像、Logo、季海报、keywords / networks / companies / languages、tagline / homepage / 预算票房、年龄分级映射、IMDb / 语言 / 集数 / 季数 / 投票数
- [x] M4 · 子路径部署：`SOLUNE_BASE_PATH` 贯通后端中间件、Cookie、HTML `<base>` 注入、manifest、Service Worker、Vite 相对资源、前端 Router / API / 分享 / 隐藏链接
- [x] M4 · 进程外插件 OS 沙箱：bubblewrap 命名空间 / 只读挂载 / 网络权限隔离 + POSIX rlimits / `no_new_privs` 回退与可配置资源限额
- [x] 工程化：Dockerfile/compose、反向代理示例、CI 8 个 Job（后端 lint/format/覆盖率/全量系统测试 + 前端 typecheck/单测覆盖率/构建 + Python 分发包构建与 wheel 冒烟 + Playwright E2E/视觉基线 + Tauri 桌面 fmt/clippy/test/build + Android 单测/debug APK + iOS 模拟器编译 + Docker 构建/非 root 容器冒烟）、tag 驱动的 Release 工作流（PyPI / GHCR / Linux·Windows·macOS 桌面安装包 / Android·iOS 签名包 / GitHub Release + 校验和）、305 项后端测试、634 项前端 Vitest、71 项 Playwright 测试与 42 张视觉基线、11 项 Rust 单测、11 项 Android JVM 单测、456 项真实服务器系统检查、品牌资产、演示媒体生成器
- [x] v0.1.12 · 桌面与移动客户端体验优化及缺陷修复：Tauri `on_download` 下载处理、窗口尺寸 / 最大化持久化、全屏与缩放菜单；Android 缓存暂存式文档保存 / MIME 透传 / 单次保存锁 / 桥线程页面归属校验 / 子路径范围收紧；iOS 取消保存结果识别与本地壳设置地址加固；原生设置页拒绝查询串 / 片段 / 空格并区分离线探测；PWA `%BASE_URL%` 子路径资源与 Service Worker 更新提醒；短视频 Media Session 与 `touch-action`、顶栏 / 登录页 / 短视频安全区、灯箱滚动恢复；设置页原生客户端信息与 Windows 保留文件名保护；`verify_release.py` 原生客户端安全 / 打包约束校验
- [x] v0.1.11 · 管理侧与用户侧体验优化及缺陷修复：偏好白名单校验、改密/禁用/角色变更/删除用户踢下线与停止播放会话、WsHub 管理事件仅管理员与匿名隔离、管理侧名称/路径/白名单/锁定字段校验与审计过滤、媒体库计数排除软删除、片单与协作者原子 upsert、转码失败 503、HLS 禁用户校验、助手真实 `total`/`hasMore`；管理侧登录重试 / API 刷新瞬时失败保留会话 / 403 清理 / 任务卸载停轮询 / 插件与市场/待确认/存储并发与配置保留；用户侧自助注册 UI、播放器层级与结束/暂停进度状态机、片单索引与旧播放器销毁、弹幕过期响应与错误清空、一起看连接清理与超时关闭、音乐 HLS 音轨、媒体会话卸载隔离、英文类型词条与音乐收藏方形海报；SMB 端口、TMDB keywords/release_dates、NFO 大小写与 XML 修复、弹弹play 错误传播与短色值、OpenSubtitles 登录重试、SDK 下载校验、verify_release 多 UA/compose/Capacitor 检查与系统/E2E 环境隔离
- [x] v0.1.10 · 内核与内置插件核心功能增强与缺陷修复：PluginDB 单引号 DQS 表名防线、ProcessRpc 写入取消清理、JobQueue worker 异常恢复 / 重试串行、StorageManager 路径异常收敛、ImageService 键校验与原子标记、WsHub 账号状态校验 / 踢下线与票据上限、create-admin 校验与撤销刷新令牌；可选 `/auth/register` 自助注册；封面 / 追更 / 标记 / 播放进度原子 upsert；MP4 原子标签与合辑归组、trackCount / photoCount、字幕大小写与 Big5 解码、片头章节 OP1/NCED 与未知时长尾段保护、本地助手清理、元数据与 TMDB / 豆瓣 / Bangumi / NFO / 弹弹play / 云盘插件容错
- [x] v0.1.9 · 内核与内置插件核心功能增强与缺陷修复：插件生命周期锁 / API 兼容性统一校验 / 重载拓扑重试与错误清理 / 存储后端失效；TaskRegistry 防任务劫持、JobQueue 取消串行、ProcessRpc 取消清理、GuardedHttp 重定向查询参数清理；PluginKV / 元数据缓存原子 upsert；多碟目录碟号推断与同名曲目区分、字幕语言词边界与本地遍历失败保护；播放分辨率限制优先、`maxWidth`/`maxHeight` 等比缩放与非法尺寸归一化；图片 / 内封字幕纳秒指纹缓存、在线字幕文件名哈希防碰撞、ASS 时间与标题加固；元数据数值过滤 / 年份锁 / 远端图片限制、助手结果归一化与年份区间排序；一起看多标签页连接、禁用账号撤销刷新令牌；NFO / WebDAV / 投屏 XML 全文实体防护、Bangumi 分页容错与详情缓存、弹弹play 弹幕溢出容错、伪射手下载元数据、AI JSON 提取清洗、TMDB logo 容错、阿里云盘 refresh_token 持久化与刷新串行
- [x] v0.1.8 · 管理侧与用户侧体验优化及缺陷修复：搜索/联想/FTS 候选按访问控制扩展并返回 `hasMore`、AI 搜索检索期过滤；首页继续观看/收藏先过滤后取配额；搜索面板清除旧联想并防过期响应；视频暂停背景音乐与媒体会话处理器栈恢复；播放器详情失败回收会话、画质续播绑定条目、一起看异常隔离、视频/HLS 错误重试；弹幕故障不缓存并保留最近快照与手动重载；短视频错误重试；管理侧 Web Locks 刷新与断网/5xx 会话自动恢复；插件/存储/媒体库/任务/总览/内容页错误态与过期响应防护；插件市场/插件操作防并发；播放判定校验 `maxWidth` 与 HLS 就绪检查；登录/改密长度限制与失败跟踪表有界；删除用户清理媒体库白名单；设置页 API 密钥加载错误重试与库 store 并发去重
- [x] v0.1.7 · 内核与内置插件核心功能增强与缺陷修复：家长分级继承完整祖先链与播放/下一集/曲目选择过滤；片单仅创建者可改公开状态；字幕先鉴权再返回位图字幕 422；多值 `X-Forwarded-Proto` 识别 Secure Cookie；API Key 拒绝空白名称；`SOLUNE_BASE_PATH` 字符与 `..`/`//` 校验；刷新文件同步图片尺寸/时长；音乐 `album_artist`/`disc` 多碟排序与目录剥离、同名剧集按年份区分；事件总线 / 一起看并发广播与清理；运行中取消优先、重试清理结果、片头探测锁异常清理、SSDP 空列表容错；GuardedHttp 跨主机剥离 `auth`/`cookies` 参数；ASCII 多词 LIKE 原句兜底；元数据高优先级来源失败回退与 NFO 评分优先级、空演职员/已有剧照保护；TMDB 详情缓存、Bangumi 分页容错、NFO `<thumb>`；字幕翻译缓存按源指纹失效；PluginDB 外键/UPDATE OR 语法、PluginKV 过期清理、插件启动 import 错误展示、进程 RPC 超长 stderr 行容错；Assrt `id:index` 多文件选择与官方插件配置归一化
- [x] v0.1.6 · 内核与内置插件核心功能优化与缺陷修复：家长分级继承至子条目与公开分享；片单关闭公开撤销分享链接；停用存储/重叠路径/空路径校验；全量扫描强制重探、探测失败不回写指纹、外挂字幕同步与嵌套/裸集数解析；远程枚举不完整保护与遍历上限报错；任务队列 SQL 领取/类型并发上限/并发去重/取消优先；迁移 URL 百分号转义；头像下载移出写事务；登录限流串行化与 Argon2 线程池；片头探测移出事件循环与单飞；音频直放与 ffprobe 容错、转码/子进程清理、字幕 BOM 与在线字幕复用；PluginDB 词法校验/前缀防碰撞、GuardedHttp 任意头部剥离、进程 RPC 容错、加载失败插件状态修复；弹弹play 现行签名与 p/m 弹幕结构、NFO 嵌套评分与 UTF-16、TMDB 年份重试、豆瓣错误页不缓存、Bangumi 类型/日志、AI 无 Key 自建端点、解析规则顺序、云盘分页与错误页、Assrt 多文件、推荐打分、Bark Key 编码、示例 UI 本地日；PWA 不缓存错误页
- [x] v0.1.5 · 桌面与移动客户端体验增强与缺陷修复：Tauri 注入桥与设置页切换服务器、编辑菜单 / 点击 Dock 恢复 / 同源新窗口留在应用内；Android 系统文档保存与外链桥、iOS `SoluneFilePlugin` 文件导出与后台音频会话；原生壳剪贴板降级、移动端播放器两行顶栏与安全区 / 交互区域触摸隔离 / `touchcancel` 与多指取消；音乐切歌进度归属与随机播放防死循环、断网 bootstrap 保留令牌与在线重试、未授权停止音乐、短视频按钮触控与双击去重；设置 / 错误页地址校验回退与自动连接取消、Android 主线程安全读 URL / URL 归一化 / 错误页返回键 / 历史清理；API 时间统一 UTC、图形字幕过滤与 422；73 个版本标记与构建号一致性、CI 动态版本校验
- [x] v0.1.4 · 管理侧与用户侧体验增强与缺陷修复：管理后台轮询失败保留旧数据/加载失败重试、待确认错误态与 `no_provider` 提示、系统日志独立重试、任务中心活跃/空闲动态轮询与操作防抖、用户搜索/筛选/自身角色保护/用户名校验、媒体库排除目录编辑与清空、停用存储禁用标记、插件搜索筛选与安全主页校验、市场卸载确认与刷新保留、总览最近入库检索与键盘操作、会话失效统一跳转；用户侧搜索过期分页丢弃、短视频错误遮罩与收藏防抖、设置主题回滚与 API 密钥删除确认、详情追更/片单容错与 Escape 关闭、片单导入校验、分页空页停止、音乐播放器暂停旧音频与错误提示；播放器切换清理旧跳过标记、在线字幕搜索/下载/翻译与探测过期响应丢弃、AI 字幕防重复翻译、在线字幕复用、片单队列首项修复、一起看晚到条目跳转/断线禁用聊天/离场清理 `?party=`、离场先上报进度；登录页版本与语言切换、运行时注入版本号、英文词条与可访问性补齐
- [x] v0.1.3 · 官方内置插件优化与缺陷修复：115 下载改用 `pickcode` 查询并兼容 JSON/直链流、云盘根路径鉴权校验与分页/错误码校验；WebDAV 同源与路径穿越校验；远程缓存目录排除修复与 manifest 提前落盘；`Storage.enabled` 真正生效、远程枚举失败不误标缺失、刷新文件保留字幕轨道；NFO 坏候选回退/分集 NFO/大小与实体限制；TMDB 超 12 季分集与缓存键、豆瓣类型过滤与解析、Bangumi 分集分页与缓存；OpenSubtitles 外部 ID/多文件/语言归一化与伪射手字段修复，两插件保留原始字幕编码；AI 分块翻译与解析缓存；弹弹play 集数提示与弹幕清洗；通知插件通配符具名投递/错误码校验；解析规则与媒体扩展名补全；插件配置抽屉、插件市场、UI 插件宿主竞态/主题/错误边界/样式清理与 HTTP 安全加固
- [x] v0.1.2 · 内核与官方插件加固：媒体库路径移除按库隔离、存储后端实例缓存与生命周期关闭、`path_for` 防穿越、远程缓存原子写入；云盘分页 / 令牌自动刷新 / 轻量存在性检查；外部 ID 归一化迁移与电影 / 剧集字幕上下文；PostgreSQL JSON 搜索兜底；插件失败清理 / 市场更新保留配置 / 生效配置合并 / 进程 RPC 协议容错；有界弹幕缓存、片头探测 6 集上限与季条目支持、字幕大小限制与原子缓存、刷新令牌清理、一起看广播超时、全局 WS 管理员事件过滤
- [x] M4+ · 交互式新手引导：首次登录 4 步导览、可跳过 / 重看、完成状态同步到账号
- [x] M4+ · TV 标准遥控器键值映射：返回 / 确认 / 媒体播放暂停 / 上一首 / 下一首，播放器与音乐播放器响应媒体键
- [x] M4+ · Granian 运行时：`--server granian` / `SOLUNE_SERVER=granian`，CI 全量系统测试真实启动验证
- [x] M4+ · 全链路完整性补全：用户侧家长控制设置、受限媒体库白名单多选与用户 ID 复制、投屏暂停 / 继续 / 停止、全局裸路由 Toast、曲目 / 照片独立详情、音乐历史跳转专辑、全页面分页加载、后台会话停止与动态任务类型筛选、原生壳服务器地址配置页
- [x] M4+ · 生产级加固：字段锁 / 年份清空 / 路径排除规则与存储引用完整性、公开分享匿名媒体、字幕路径防穿越、登录失败限流与 API Key 使用时间、插件热重载 / 重定向白名单 / SQL 守卫、启动会话回收与任务启动顺序、远程存储隔离、管理侧路由与定时器清理、安全响应头
- [x] M4+ · 原生壳与媒体会话：共享原生设置 / 错误页、`/healthz` CORS 探测、Tauri 托盘 / 菜单 / 导航边界 / 品牌图标、Android 动态 `server.url` + 受限 JS 桥 + 返回键与状态栏、iOS 工程配置 / 品牌资源 / 外部链接插件、Web 端 Media Session 媒体键与锁屏元数据、离线提示条
- [x] 文档：设计方案（M2/M3 附录 + M4 附录 C + 验收修复记录 + v0.1.2–v0.1.12 附录）、插件开发指南、部署指南、API 参考、43 张真实截图

### 🚧 仍未完成 / 环境待复测（如实记录）

- [ ] **实体遥控器硬件验证**：标准键盘 / HID 遥控器键值映射已实现并通过单测、E2E 与 `lib/tv` 测试，但尚未在实体电视 / 红外 / 蓝牙遥控器硬件上实测；品牌专有配对由操作系统或电视盒子完成
- [ ] **真实环境复测**：PostgreSQL 端到端、VAAPI / QSV / NVENC 硬件编码实测、bubblewrap 在目标 Linux 主机的命名空间边界在当前开发环境缺少真实服务或硬件，已通过方言/参数/命令构造单测、CI runner bwrap 路径与自动回退覆盖，部署前建议在目标环境复测
- [ ] 官方云盘 / SMB / TMDB / 豆瓣 / 在线字幕 / AI 等依赖第三方接口与部署者凭据的真实互联网服务：已通过本地假 HTTP 服务的真实插件运行时链路 + 协议级单测覆盖，部署前请用自有凭据复测；DLNA 投屏仅通过协议解析 / SOAP 构造单测与播放器面板 E2E 覆盖，未连接真实局域网设备
- [ ] **原生安装包与真机验证**：发布工作流已配置 PyPI / GHCR / Linux `.deb/.rpm/.AppImage` / Windows NSIS+MSI / macOS Universal DMG / Android 签名 APK+AAB 与 `SHA256SUMS.txt`；Android 正式签名需要仓库配置 `ANDROID_KEYSTORE_*` Secrets（配置方法见 `docs/发布指南.md`）；当前没有 Apple 账号与 Windows 代码签名证书，因此 v0.1.12 不产出 iOS 签名 IPA（仅保留 iOS 模拟器编译），Windows / macOS 桌面安装包为未签名构建；配置对应签名凭据后发布流程会自动启用签名 IPA 与桌面签名。Android / iOS 真机上的局域网连接、系统返回键、锁屏媒体键、后台音频、原生文件保存面板与托盘行为仍需在实体设备上复测

> 路线图会根据反馈调整；欢迎在 Issues / Discussions 里投票与提需求。

---

## 🧑‍💻 参与贡献

非常欢迎任何形式的贡献：报告 Bug、改进中文文案、补充解析规则、写插件、完善文档或提交 PR。

```bash
uv sync --all-packages
uv run ruff check backend packages plugins scripts && uv run ruff format --check backend packages plugins scripts
uv run pytest -p no:logging --cov=solune --cov-branch --cov-fail-under=85
pnpm --dir frontend install
pnpm --dir frontend -r typecheck && pnpm --dir frontend test && pnpm --dir frontend build

# E2E / 视觉回归（详见「测试与质量」；含真实子路径部署、English/平板/可访问性全页面巡检）
cd e2e && npm ci && npx playwright install chromium && npx playwright test
```

- 开发约定与提交规范见 [`CONTRIBUTING.md`](CONTRIBUTING.md)
- 安全问题请查看 [`SECURITY.md`](SECURITY.md)，不要公开提交 Issue
- 写插件请从 [`docs/插件开发指南.md`](docs/插件开发指南.md) 开始

---

## 🎨 品牌资产

| 文件 | 用途 |
|---|---|
| [`assets/branding/banner.svg`](assets/branding/banner.svg) | 1280×420 横幅（本 README 顶部） |
| [`assets/branding/logo-mark.svg`](assets/branding/logo-mark.svg) | 应用图标 / 标志：日轮、月牙、星芒与轨道环 |
| [`assets/branding/logo.svg`](assets/branding/logo.svg) | 横版 Logo 组合（深色底板） |
| [`assets/branding/favicon.svg`](assets/branding/favicon.svg)、`icon-192.png`、`icon-512.png` | 站点图标与 PWA 图标 |

品牌含义：**Sol（太阳）+ Lune（月亮）= Solune**；太阳暖金与月亮冷蓝在墨色夜幕上相遇，星芒是「拾起的一束光」。所有图标均为原创矢量绘制，采用 MIT 协议随项目一同开源，可在遵循协议的前提下用于与项目相关的展示。

---

## 📄 开源协议与声明

- 本项目基于 **[MIT License](LICENSE)** 开源，Copyright © 2026 ThzxxArt。
- **合规使用**：Solune 是自托管媒体管理工具，不提供、不托管、不下载任何影视或音乐资源。请仅管理你合法拥有或有权访问的内容；第三方元数据（TMDB、豆瓣等）需遵守其各自的服务条款，使用刮削插件产生的请求由部署者自行负责。
- **致谢**：感谢 Jellyfin、Kodi 社区在媒体库理念与 NFO 格式上的长期积累；感谢 FastAPI、Vue、Naive UI、Artplayer、hls.js、SQLAlchemy、jieba、pypinyin、OpenCC、ffmpeg、Pillow、mutagen 等优秀的开源项目。
- **联系**：GitHub [@ThzxxArt](https://github.com/ThzxxArt) · 仓库 [ThzxxArt/Solune](https://github.com/ThzxxArt/Solune)

<div align="center">
  <br />
  <img src="assets/branding/logo.svg" alt="Solune 拾光" width="420" />
  <p><sub>把光影与旋律，收进一个家。<br />Built with ❤️ for Chinese users · Sol + Lune</sub></p>
</div>
