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
    <img src="https://img.shields.io/badge/Version-0.1.25-5b8cff?style=for-the-badge" alt="Version 0.1.25" />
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
    <img src="https://img.shields.io/badge/Tests-456%20backend%20%C2%B7%20728%20frontend%20%C2%B7%2072%20E2E-f6b64b?style=for-the-badge" alt="Tests: 456 backend, 728 frontend, 72 E2E" />
    <img src="https://img.shields.io/badge/Coverage-Backend%2087.2%25%20%C2%B7%20Web%2097.7%25%20%C2%B7%20Admin%2098.9%25-3ecf8e?style=for-the-badge" alt="Coverage" />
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
| 部署要装一堆中间件 | **一行命令在线安装**：自动装好 Docker、拉取内置 ffmpeg 与双前端的官方镜像并启动；也可以只装单个 Python 包 |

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
- **原生壳**：官方 Tauri 2 桌面壳（`desktop/tauri`）与 Capacitor 6 移动壳（`mobile/capacitor`）共用 [`native/shell`](native/shell) 设置页：连接前以 `cache: 'no-store'` 探测 `/healthz`（超时 / 不可达 / 非 Solune / 离线提示，支持取消进行中的自动连接），校验并归一化 `http(s)` 与子路径地址（拒绝凭据、空格 / 控制字符、查询串与片段），支持 `?url=` / `?setup=1`、清除已保存地址与离线错误恢复；桌面壳提供应用菜单（含编辑菜单剪贴板快捷键、切换全屏、窗口置顶、页面缩放）+ 系统托盘（打开主窗口 / 切换服务器 / 退出）、关闭隐藏到托盘（托盘不可用时正常关闭）、点击 Dock 恢复窗口、同源导航锁定、外部链接交给系统浏览器、同源新窗口留在应用内、命名冲突自动编号的下载委托、窗口尺寸 / 最大化 / 正常尺寸还原与缩放持久化，并通过注入桥支持设置页内切换服务器；Android 工程动态设置服务器地址并通过受限 `SoluneNative` 桥（连接 / 切换服务器 / 外链 / 缓存暂存式文件保存 / 清除）与离线错误页恢复，桥接按 origin + 子路径校验当前页面并对 URL 边界严格归一化；iOS 工程含 `@capacitor/browser` 与系统外链插件（`http(s)` / `mailto` / `tel`）、后台音频声明、防止重复呈现 / 交互取消不悬挂的系统文件导出插件、返回 / 前进滑动手势与品牌图标 / 启动图；Web 端提供 Media Session 锁屏 / 媒体键控制（音乐 / 视频 / 短视频）、原生设置入口与离线提示条、`%BASE_URL%` 子路径 PWA 资源与带「立即刷新」动作的 Service Worker 更新提醒。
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

### 🧭 v0.1.25 安全边界、扫描 / 播放健壮性与前端轮询一致性

- **认证与安全边界**：访问令牌与密码哈希派生声明绑定，自助改密 / 管理员重置后旧 Access Token 立即失效；插件市场下载拒绝未配置的 loopback / link-local / 云元数据地址并逐跳校验重定向；DLNA 发现拒绝访问本机 / 链路本地地址并增加设备描述总截止时间。
- **扫描与跨数据库一致性**：损坏或无法探测的新媒体文件不入库；外挂字幕同步改为单次会话分批查询；`sort_title` 与审计日志目标按列宽截断，SQLite / PostgreSQL 行为一致；管理侧分页排序增加稳定 `id` 次序；探测流数量限制在 128 条；章节解析拒绝非法时间。
- **事件 / 助手 / 插件 / 原生端**：事件总线同步回调转入工作线程并受单项超时约束；AI 搜索本地回退保留片名中的年份 / 「的」并只识别独立年份；一起看增加每用户 20 房间配额；WebDAV 非根目录 URL 补全结尾 `/`；SDK 路径排除覆盖后代并回收下载锁；AI 字幕切块支持带编号 WebVTT；OpenSubtitles JWT 缓存绑定账号 / 镜像；原生壳 `probeServer` 强制超时；iOS 主线程读取 `WKWebView.url` 并归一化重复斜杠。
- **前端可靠性**：管理后台总览 / 媒体库 / 状态角标定时轮询在请求未完成时跳过，手动刷新仍以序号丢弃过期结果；播放器错误统一停止上报、清理媒体源并结束会话；详情页首屏不再被季请求阻塞；语言 / TV 偏好跟随账号后续变更并保留显式本机选择；媒体库 store 原子重载与失败重试；轮播焦点 / 隐藏 / 减少动态暂停与显式暂停按钮；覆盖层 Escape 捕获防冲突；一起看重连稳定 30 秒后才重置退避；管理侧复用英文类型标签。
- **发布与测试**：73 个源码版本标记同步为 `0.1.25` / Android `versionCode 26` / iOS `CURRENT_PROJECT_VERSION 26`；新增 `backend/tests/test_v0125_kernel_plugin_improvements.py` 16 项回归测试与 Web 7 项、管理侧 6 项 Vitest 用例，完整结果见 `docs/测试报告.md`。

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

### 方式一：一行命令在线安装（推荐：Docker 或 PyPI / Release + systemd）

适用于 Linux 服务器（amd64 / arm64），需要 root / sudo 权限、互联网连接与系统自带的 bash / curl，**无需预先安装 Docker、Python、ffmpeg、uv 或 Node.js**。脚本提供两种模式：

**Docker 模式（默认）**：自动安装 Docker Engine / Compose v2 并启动 Docker 服务、拉取官方镜像（内置 ffmpeg、双前端与 21 个官方插件）、创建 `/opt/solune`（数据 / 媒体 / 配置 / compose 文件）、启动容器并等待 `/healthz`：

```bash
curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash
```

**PyPI / GitHub Release + systemd 模式**：追加 `--mode systemd`，自动安装 `ffmpeg / ffprobe`、uv 管理的 Python 3.13、虚拟环境与 `solune` 包，创建系统用户 `solune` 与 `/etc/systemd/system/solune.service`，启动服务并等待 `/healthz`（需要 systemd 作为 init；端口需 1024–65535）：

```bash
# 默认从 PyPI 安装最新版
curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash -s -- --mode systemd
# 固定版本 / GitHub Release wheel / PyPI 镜像源
curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash -s -- \
  --mode systemd --source release --version 0.1.25 --index-url https://pypi.tuna.tsinghua.edu.cn/simple
```

安装完成后终端会打印用户侧与管理后台地址；首次打开用户侧创建管理员即可。再次执行同一条命令即可升级（保留数据、媒体与 `app.env` 配置）。

常用参数与环境变量：

```bash
# 自定义端口与媒体目录（默认 8000 与 /opt/solune/media）
curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash -s -- --port 9000 --media-dir /srv/media
# 指定发布版本 / 站点名（Docker 可加 --image 换镜像源）
curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash -s -- --version 0.1.25 --site-name 我的拾光
# 可选：首次安装时自动创建管理员，或启用子路径部署
curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo env SOLUNE_ADMIN_USERNAME=admin SOLUNE_ADMIN_PASSWORD='change-me-now' SOLUNE_BASE_PATH=/solune bash
# 仅生成配置预览（systemd 模式生成 solune.service 预览，不安装依赖 / 不启动）
curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | bash -s -- --dry-run --dir /tmp/solune-preview
# 卸载（移除容器或 systemd 服务与安装器配置，保留数据与媒体目录）
curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash -s -- --uninstall
```

Docker 模式可在安装后编辑 `/opt/solune/app.env` 并执行 `cd /opt/solune && sudo docker compose up -d`；systemd 模式编辑 `/opt/solune/app.env` 后执行 `sudo systemctl restart solune`。也可使用 `--reconfigure` 按当前环境变量重新生成。完整选项、文件布局与故障排查见 [`docs/部署指南.md`](docs/部署指南.md#一一键在线安装推荐)。

### 方式二：Docker Compose（手动，镜像内置 ffmpeg 与前端）

**不需要拉取源码**，直接使用 GHCR 官方镜像。生产环境请按下方「生产部署 → 生产安装 → 手动 Docker Compose」创建 `/opt/solune/compose.yaml` 后启动；临时体验也可以直接：

```bash
docker run -d --name solune --restart unless-stopped \
  -p 8000:8000 -v solune-data:/data \
  ghcr.io/thzxxart/solune:0.1.25
```

打开 <http://服务器IP:8000> → 创建管理员 → 进入管理侧 `/admin/` → 新建媒体库 → 自动扫描。

镜像以非 root 用户（UID 10001）运行，`/data` 为数据卷；如改用宿主机目录挂载 `/data`，请确保该目录可被 UID 10001 写入。

### 方式三：PyPI 安装（无需 Node.js）

前置：**Python 3.13+**、`ffmpeg / ffprobe`（用于探测、抽帧与转码）。内核 wheel 已内置构建好的用户侧 Web 与管理后台前端。

```bash
pip install solune                     # 单个包：内核 + 插件 SDK + 21 个官方插件 + 双前端
solune serve --host 0.0.0.0 --port 8000 --data-dir ~/.solune
# 忘记管理员密码：
solune create-admin --username admin --data-dir ~/.solune
```

> 官方插件与插件 SDK 已全部内置在单个 `solune` 发行包中，不再需要 `solune[official]` extra 或单独安装 `solune-plugin-*` 包。

### 方式四：源码运行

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

版本发布流程与所需 GitHub Secrets 见 [`docs/发布指南.md`](docs/发布指南.md)。企业内网或自建分发可执行 `scripts/verify_release.py --tag v0.1.25` 与 `.github/workflows/release.yml` 进行 dry-run。

---

## 🏭 生产部署：安装、升级、使用与卸载

本节给出一套可直接用于生产环境的完整操作教程。推荐使用一行命令在线安装（Docker 模式自动装好 Docker、镜像与持久化目录；`--mode systemd` 模式自动装好 ffmpeg / uv / Python 3.13 / systemd 服务）；也支持手动 Docker Compose、PyPI + systemd 或源码运行；更多参数与反向代理细节见 [`docs/部署指南.md`](docs/部署指南.md)。

### 一、生产安装

#### 1. 一行命令在线安装（推荐：Docker 或 PyPI / Release + systemd）

适用于 Linux 服务器（amd64 / arm64），需要 root / sudo 权限、互联网连接与系统自带的 bash / curl。脚本提供两种模式。

**Docker 模式（默认，镜像内置全部运行时）**：

- 缺少 Docker Engine / Docker Compose v2 时自动安装（官方安装脚本，失败时回退系统软件源 / Compose 插件二进制）并启动服务；
- 拉取 `ghcr.io/thzxxart/solune` 官方镜像（内置 ffmpeg、Python 3.13、双前端与 21 个官方插件）；
- 创建 `/opt/solune`：`compose.yaml`、`.env`、`app.env`、`data/`（UID 10001 可写）、`media/`（只读挂载到容器 `/media`）；
- 启动容器并等待 `/healthz` 就绪，打印用户侧 / 管理后台地址。

```bash
curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash
```

**PyPI / GitHub Release + systemd 模式（裸机，自动装齐 ffmpeg、uv、Python 3.13 与 systemd 服务）**：

- 自动安装 `ffmpeg / ffprobe`、uv 管理的 Python 3.13（`<安装目录>/python`）、虚拟环境（`<安装目录>/venv`）与 `solune` 包（PyPI 最新 / 指定版本，或 GitHub Release wheel + SHA-256 校验）；
- 创建系统用户 `solune`、数据目录（`<安装目录>/data`，solune 可写）、媒体目录（`<安装目录>/media`）与 `/etc/systemd/system/solune.service`（`EnvironmentFile=<安装目录>/app.env`、`ProtectSystem=strict`、`NoNewPrivileges=true`、`PrivateTmp=true`）；
- 启动并启用服务，等待 `/healthz` 就绪；需要 systemd 作为 init，端口需 1024–65535。

```bash
# PyPI 最新版
curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash -s -- --mode systemd
# GitHub Release wheel 固定版本 + PyPI 镜像源
curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash -s -- \
  --mode systemd --source release --version 0.1.25 --index-url https://pypi.tuna.tsinghua.edu.cn/simple
```

打开终端打印的地址创建管理员即可。Docker 模式默认数据目录 `/opt/solune/data`，把媒体文件放入 `/opt/solune/media` 后在管理后台填写 `/media/...`；systemd 模式媒体目录为 `/opt/solune/media`（本机路径，管理后台直接填写该目录或子目录）。再次执行同一条命令即可升级并保留数据、媒体与配置；`--uninstall` 可移除容器或 systemd 服务与安装器配置（保留数据与媒体）。参数示例：

```bash
# 自定义端口、媒体目录、版本与站点名
curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash -s -- \
  --port 9000 --media-dir /srv/media --version 0.1.25 --site-name 我的拾光
# 首次安装自动创建管理员 + 子路径部署（两种模式通用）
curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo env \
  SOLUNE_ADMIN_USERNAME=admin SOLUNE_ADMIN_PASSWORD='change-me-now' SOLUNE_BASE_PATH=/solune bash
```

高级应用配置（如 `SOLUNE_SECRET_KEY`、`SOLUNE_ALLOW_REGISTRATION`、`SOLUNE_DB_URL`）可直接编辑 `/opt/solune/app.env`：Docker 模式执行 `cd /opt/solune && sudo docker compose up -d`（`docker compose` 会自动加载同目录的 `compose.override.yaml`，安装器不会覆盖该文件）；systemd 模式执行 `sudo systemctl restart solune`。完整参数、环境变量、升级 / 卸载与故障排查见 [`docs/部署指南.md`](docs/部署指南.md#一一键在线安装推荐)。

#### 2. 手动 Docker Compose（无需拉取源码）

前置：Docker 24+ 与 Docker Compose v2。镜像 `ghcr.io/thzxxart/solune:0.1.25` 内置 ffmpeg、用户侧 Web 与管理后台，以非 root 用户 UID `10001` 运行。**不需要 `git clone` 仓库**，把下面的 `compose.yaml` 保存到服务器即可。

```bash
# 1. 创建部署目录，并写入可直接使用的 compose.yaml
sudo mkdir -p /opt/solune && sudo chown "$USER":"$USER" /opt/solune
cd /opt/solune
cat > compose.yaml <<'YAML'
services:
  solune:
    image: ${SOLUNE_IMAGE:-ghcr.io/thzxxart/solune:0.1.25}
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

#### 3. PyPI + systemd（手动，裸机备选）

> 推荐直接使用上面的 `--mode systemd` 一键安装（自动装齐 ffmpeg / uv / Python 3.13 / venv / systemd 服务）。以下手动步骤适合需要自定义用户、路径或调试的场景；手动部署默认数据目录 `/var/lib/solune`，一键安装默认 `/opt/solune/data`。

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

#### 4. 源码运行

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

#### 5. 桌面端与移动端安装包

正式构建产物发布在 [GitHub Releases](https://github.com/ThzxxArt/Solune/releases)（桌面/移动壳是自托管服务端的 WebView 客户端，服务端仍需按上面方式部署）：

| 平台 | 安装包与安装方式 |
|---|---|
| Linux | `Solune_0.1.25_amd64.deb`：`sudo apt install ./Solune_0.1.25_amd64.deb`；`.rpm`：`sudo dnf install ./Solune-0.1.25-1.x86_64.rpm`；AppImage：`chmod +x Solune_0.1.25_amd64.AppImage && ./Solune_0.1.25_amd64.AppImage`（如无 FUSE 可加 `--appimage-extract-and-run`） |
| Windows | `Solune_0.1.25_x64-setup.exe`（NSIS，推荐）或 `.msi`，双击按向导安装 |
| macOS | `Solune_0.1.25_universal.dmg`，打开后拖入「应用程序」（Universal，支持 Intel 与 Apple Silicon） |
| Android | `Solune-0.1.25-android.apk`（正式 keystore 签名），允许安装未知来源后安装；`.aab` 用于应用商店分发 |
| iOS | v0.1.25 **不提供签名 IPA**（无 Apple Developer 签名凭据）；可使用 iOS Safari 添加到主屏幕作为 PWA 访问 |

> v0.1.25 说明：Windows 与 macOS 安装包目前为**未签名构建**，系统可能显示 SmartScreen / Gatekeeper 提示；请仅从官方 GitHub Release 下载并核对 `SHA256SUMS.txt`。后续配置对应签名证书后会自动发布签名安装包。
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
# SQLite 在线备份（不停服）；数据目录按实际 --data-dir 修改：
# 手动 PyPI / systemd 默认 /var/lib/solune，一键 --mode systemd 默认 /opt/solune/data
sudo sqlite3 /opt/solune/data/solune.db ".backup '/var/backups/solune-$(date +%F).db'"
sudo cp /opt/solune/data/secrets.key /var/backups/solune-secrets.key
```

**恢复**：先停止 Solune 服务，备份当前数据后，将数据库文件与 `secrets.key` 放回数据目录，并删除旧的 `solune.db-wal` / `solune.db-shm`（若存在），再启动服务并检查 `/healthz`、登录与媒体库。PostgreSQL 部署请使用 `pg_dump` / `pg_restore` 备份恢复；数据目录结构见 [`docs/部署指南.md`](docs/部署指南.md)。

### 三、升级

升级前建议先阅读 [`CHANGELOG.md`](CHANGELOG.md)，并完成上面的数据库 + `secrets.key` 备份。数据库结构升级由 Alembic 在服务启动时**自动迁移**；回滚需要恢复升级前的数据库备份。

#### 1. Docker Compose 升级

```bash
cd /opt/solune

# 1. 备份（见上）
# 2. 修改 compose.yaml 中的镜像标签，或临时指定目标版本（compose 使用了 ${SOLUNE_IMAGE:-...}）：
export SOLUNE_IMAGE=ghcr.io/thzxxart/solune:0.1.25
# 3. 拉取新镜像并重建容器（保留 /data 卷与媒体挂载）
docker compose pull
docker compose up -d

# 4. 查看启动迁移日志与健康状态
docker compose logs -f --tail=100 solune
curl -fsS http://127.0.0.1:8000/healthz
```

> 使用源码自行构建镜像的开发者：拉取/切换新版本代码后在 `deploy/` 目录执行 `docker compose -f compose.yaml -f compose.build.yaml up -d --build`。

#### 2. PyPI + systemd 升级

> 使用一键 `--mode systemd` 安装时，直接重新执行同一条安装命令即可升级（自动识别来源与配置，保留数据 / 媒体 / `app.env`）；下面是手动部署的升级步骤。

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
git checkout <目标版本 tag，例如 v0.1.25>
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
| `http://服务器IP:8000/healthz` | 健康检查（返回 `{"status":"ok","version":"0.1.25"}`） |

4. **插件与扩展**：管理后台「插件」中配置 TMDB / 豆瓣 / Bangumi、字幕、弹幕、AI、通知等官方插件；「存储」中添加 WebDAV / SMB / 云盘；「插件市场」需按 [`docs/部署指南.md`](docs/部署指南.md) 配置签名索引。
5. **常用运维命令**：

```bash
# Docker Compose
docker compose ps                                  # 状态
docker compose logs -f --tail=100 solune           # 日志
docker compose restart solune                      # 重启
docker compose exec solune /app/.venv/bin/solune create-admin --username admin --data-dir /data  # 重置管理员密码

# systemd（一键 --mode systemd 默认数据目录 /opt/solune/data；手动部署默认 /var/lib/solune）
sudo systemctl status solune --no-pager
sudo journalctl -u solune -f
sudo systemctl restart solune
sudo runuser -u solune -- /opt/solune/venv/bin/solune create-admin --username admin --data-dir /opt/solune/data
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
docker image rm ghcr.io/thzxxart/solune:0.1.25
sudo rm -rf /opt/solune
```

如使用宿主机目录挂载数据（如 `/srv/solune/data`），需自行 `sudo rm -rf /srv/solune/data`；媒体目录（如 `/mnt/media`）按需保留，切勿误删。

#### 2. 卸载 PyPI / systemd 部署

> 使用一键 `--mode systemd` 安装时，可执行 `curl -fsSL https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash -s -- --mode systemd --uninstall`：停止并禁用 `solune.service`，移除 unit、venv、Python 运行时与安装器配置，保留数据与媒体目录（系统用户 `solune` 保留）。以下为手动部署的完整清理步骤。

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
├── backend/                    # 内核 + FastAPI 服务（包 solune，Alembic 迁移 + 456 项 pytest 测试）
├── packages/sdk-python/        # solune-plugin-sdk：插件稳定契约源码，构建发布包时自动打入 solune wheel
├── plugins/                    # 21 个官方插件源码（声明式 TOML + Python + 远程 ESM UI），构建时自动打入 solune wheel
├── frontend/
│   ├── tokens/tokens.css       # 「日月拾光」设计令牌（用户侧与管理侧共用，含宣纸白浅色覆盖）
│   ├── web/                    # 用户侧 SPA（Vue 3 + Pinia + Vue Query + Artplayer + hls.js）+ Vitest 测试
│   └── admin/                  # 管理侧 SPA（Vue 3 + Naive UI）+ Vitest 测试
├── e2e/                        # Playwright E2E、视觉回归基线与文档截图生成（独立 npm 工程，72 项测试）
├── native/shell/               # 桌面 / 移动壳共用连接设置页与离线错误页（严格 CSP + /healthz 探测）
├── desktop/tauri/              # Tauri 2 桌面壳（Rust 菜单/托盘、窗口状态、下载、导航边界、14 项单元测试、全平台图标）
├── mobile/capacitor/           # Capacitor 6 移动壳（已提交 Android / iOS 工程，动态服务器配置 + 11 项 JVM 单测）
├── assets/branding/            # 品牌资产：SVG 横幅、主标、横版 Logo、favicon 与 PNG 图标
├── deploy/                     # install.sh 一键在线安装脚本、Dockerfile、compose.yaml、Caddyfile、nginx.conf
├── docs/                       # 设计方案、插件开发指南、部署指南、发布指南、API 参考、界面截图
├── scripts/seed_demo.py        # 合成演示媒体生成器（Pillow + ffmpeg）
├── scripts/system_test.py      # 真实服务器全量系统测试（455 项检查 / 107 API 操作 / RBAC / 并发负载 / 备份恢复）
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
| 部署 | 一键在线安装脚本（自动安装 Docker / Compose 并启动）、Docker 多阶段构建、docker compose、Caddy / Nginx 示例、子路径 `SOLUNE_BASE_PATH`、Tauri 2 桌面壳 / Capacitor 6 移动壳 |

**代码规模速览**（v0.1.25 · 安全边界、扫描 / 播放健壮性与前端轮询一致性）：后端、插件 SDK 与 21 个官方插件合计约 2.3 万行 Python；用户侧约 2.0 万行、管理侧约 0.7 万行 Vue/TS；原生壳含 Tauri 2 + Rust 托盘/菜单/窗口状态/下载与 Capacitor 6 Android/iOS 工程；测试侧包含 456 项后端 pytest（38 个测试文件）、728 项前端 Vitest（Web 520 + Admin 208，69 个测试文件）、72 项 Playwright E2E / 视觉 / 质量 / 验收 / 原生壳测试（42 张视觉基线截图 + 43 张文档截图）、14 项 Rust 单测、11 项 Android JVM 单测，以及 455 项真实服务器全量系统检查（107/107 OpenAPI 操作、RBAC、并发负载、备份恢复、Granian 运行时）。

---

## 🧪 测试与质量

拾光把「可验证」当作功能的一部分：后端、两个前端应用与真实浏览器 E2E 都有独立的覆盖率门槛，并在 CI 中并行校验。

| 层级 | 工具与位置 | 规模 | 覆盖率 / 视觉基线 |
|---|---|---|---|
| 后端（内核 + SDK + 21 个插件） | pytest · `backend/tests/` | 456 项 / 38 个测试文件 | **87.18%（87.2%）**（语句 12059 / 分支 4316，语句 + 分支，`--cov-fail-under=85`） |
| 用户侧 Web | Vitest + @vue/test-utils + jsdom · `frontend/web/tests/` | 520 项 / 48 个文件 | 语句 97.65% · 分支 88.48% · 函数 97.87%（阈值 85%） |
| 管理后台 | Vitest + @vue/test-utils + jsdom · `frontend/admin/tests/` | 208 项 / 21 个文件 | 语句 98.88% · 分支 90.20% · 函数 92.61%（阈值 85%） |
| E2E 与视觉回归 | Playwright · `e2e/` | 72 项（用户侧 9、管理侧 8、移动端 2、一起看 1、视觉 25、全页面质量巡检 6、子路径真实部署 1、全链路验收 6、原生壳 14） | **42 张** `toHaveScreenshot` 基线（桌面 + 移动 + 深色 / 浅色 / English + 弹窗 + 存储页；平板布局由全页面质量巡检覆盖） |
| 原生桌面壳 | Tauri 2 · `desktop/tauri/` | 14 项 Rust 单测 | `cargo fmt` / `clippy -D warnings` / `cargo test` 通过，Linux `.deb` / `.rpm` 打包成功；发布工作流覆盖 Linux / Windows / macOS |
| 原生移动壳 | Capacitor 6 · `mobile/capacitor/` | 11 项 Android JVM 单测 | `testDebugUnitTest` 通过；签名 release APK / AAB 构建结果见 Release 记录（`versionName 0.1.25`，`versionCode 26`，minSdk 22 / targetSdk 34），CI 增加 iOS 模拟器编译 |
| Python 分发包 | `uv build --package solune` + `scripts/verify_python_dist.py` / `smoke_python_dist.py` | 1 个 sdist + 1 个 wheel（内置 SDK、21 个官方插件与双前端） | **单包 2 个分发文件**元数据/内置资源/入口点校验通过，`twine check` 通过；干净虚拟环境安装后真实启动、双前端与 21 个插件发现冒烟通过 |
| 真实服务器全量系统测试 | `scripts/system_test.py` | 455 项检查 / 107 个 OpenAPI 操作 | **107/107** 操作覆盖、36 个管理操作 RBAC 回放 122 次、20 并发 140 请求（v0.1.25 本地 85.7 RPS，p50 207.3ms，p95 403.0ms，max 428.5ms）、真实 WebSocket / 插件链路、备份恢复与 Granian 运行时（含注册流程）验证 | 后端 CI Job 执行 |
| CI | GitHub Actions · `.github/workflows/ci.yml` | 8 个 Job | 后端 lint/format/shellcheck/覆盖率/系统测试、前端 typecheck/单测覆盖率/构建、Python 分发包构建与 wheel 冒烟、Playwright E2E + 视觉基线、Tauri fmt/clippy/test/Linux `.deb`、Android 单测 + debug APK、iOS 模拟器编译、Docker 构建与非 root 容器冒烟 |
| Release | GitHub Actions · `.github/workflows/release.yml` | 11 个 Job | tag 触发：复用 CI 门禁、PyPI Trusted Publishing/Token、多架构 GHCR、Linux / Windows / macOS 桌面安装包、Android 签名 APK/AAB、iOS 签名 IPA、GitHub Release + `SHA256SUMS.txt`；支持手动 dry-run |

- **后端测试**真实运行 ffmpeg / ffprobe 合成媒体（非 mock），并包含基础回归测试 `test_acceptance_fixes.py` 与最新版本的 `test_install_script.py`（Docker + systemd 双模式帮助 / dry-run 配置与 `solune.service` 预览 / 升级保留与重生成 / 输入校验与模式冲突 / 卸载损坏配置容忍 / 无 compose 残留容器清理 / 安全引导契约与 systemd 加固）：覆盖认证与权限、扫描 / 移动追踪 / 刮削（TMDB / 豆瓣 / Bangumi / NFO 假 HTTP）、待确认队列、播放决策与 HLS、字幕转换与内封提取、ASS 原始字幕、搜索（FTS5 / PostgreSQL 方言 / 拼音 / 繁简）、片单（含分享 / 协作 / 导入导出）、一起看 WebSocket、跳过标记 / 社区建议 / 自动探测算法、硬件编码探测（VA-API 参数与回退）、转码并发槽位与负载统计、海报四模板、远程存储插件（WebDAV / SMB / 云盘假客户端与完整远程扫描/播放链路）、插件运行时权限网关（含配置 URL 白名单）、SPA 托管与 `base_path` 子路径、CLI（含 Granian 运行时分派）、弹幕聚合、在线字幕搜索与翻译、AI 自然语言搜索与分块翻译、插件市场（签名 / 镜像 / 安装更新卸载 / 安全解压）、进程外插件 JSON-RPC 与 OS 沙箱规格、DLNA 投屏、家长分级（含继承链 / 媒体文件 / 海报 / 跳过标记 / 计数）、图形字幕过滤与 UTC 时间输出。
- 覆盖率配置为 `concurrency = ["thread", "greenlet"]`，以正确追踪 SQLAlchemy 异步会话跨越 greenlet 的代码行。
- 前端测试覆盖全部 `src/**/*.ts` 与 `.vue`（lib、stores、components、views、router、main），mock `@/lib/api`、Artplayer、hls.js、Naive UI 等外部依赖。
- E2E 使用 `e2e/scripts/start-server.mjs` 启动真实 `solune serve`（独立临时数据目录 + 已构建的两个前端），`e2e/scripts/seed.mjs` 仅通过公开 HTTP API 生成 7 个媒体库、观看进度、收藏、片单、跳过标记、第二个用户与插件配置；`prefers-reduced-motion` + 固定时钟 + 动态区域遮罩保证视觉基线稳定。
- **全页面质量巡检**（`e2e/tests/quality.spec.ts`）：中文与 English 双语言、桌面 / 平板 768×1024 / 移动端 390×844 三档视口，遍历用户侧 15 个页面与管理侧 10 个页面，并打开搜索面板、管理侧全部主要弹窗 / 配置抽屉与移动端播放器及弹幕菜单，检查运行时 `pageerror`、页面内容、横向溢出、交互控件可访问名称、图片 `alt` 与表单控件关联标签（已借此修复设置页开关、管理端搜索框、插件启停开关、播放器移动端按钮与全部管理侧弹窗表单缺失的可访问名称，以及后台任务页 6px 溢出）。
- **真实子路径部署 × E2E**（`e2e/tests/basepath.spec.ts`）：启动 `SOLUNE_BASE_PATH=/solune` 真实服务器，验证重定向、HTML `<base>` / 运行时配置注入、PWA manifest、相对化 PWA 资源链接、Cookie Path、深链接/资产加载、管理后台全部返回用户侧链接与条目链接、登录页返回链接与 WebSocket 全链路。
- **全链路验收 × E2E**（`e2e/tests/web-acceptance.spec.ts`）：新用户首次引导 / 重看引导与账号偏好跨设备同步（用户侧 + 管理侧语言 / 主题 / TV 模式）、家长控制分级设置与超龄内容过滤、片单编辑 / 队列播放 / 导出文件下载 / 文件导入 / 海报模板切换、曲目与照片独立详情、播放器画质档位与 TV 遥控器媒体键、投屏暂停 / 继续 / 停止控制、管理后台媒体库（含受限库用户多选与排除目录）/ 存储 / 用户 / 插件配置真实创建编辑删除，以及管理侧登录页版本与登录前语言切换、插件中心搜索筛选。
- **真实服务器全量系统测试**（`scripts/system_test.py`）：与 OpenAPI 自动对账实现 107/107 操作实测覆盖；完整管理操作匿名 401 / 普通用户 403 权限矩阵回放；受限媒体库、家长分级（含媒体流 / 海报 / 跳过标记 / 弹幕 / 字幕 / 一起看 / 片单与计数）、API Key、刷新令牌轮换、路径穿越；真实 WebSocket 一起看房间控制 / 聊天 / 权限；基于本地假 HTTP 服务的真实插件运行时链路（WebDAV 远程扫描与播放、Bangumi / TMDB / 豆瓣刮削与待确认、OpenAI 搜索与字幕翻译、弹弹play 弹幕、OpenSubtitles 下载、Webhook 追更通知、签名市场安装 / 更新 / 卸载 + 进程外插件）；在线备份恢复与重启；Granian 运行时实例验证（含默认关闭注册拒绝、开启注册与重复用户名冲突流程）。
- **原生壳 × E2E**（`e2e/tests/native-shell.spec.ts`）：通过真实静态服务器加载 `native/shell` 设置页并连接真实 Solune 服务器（含 `/solune` 子路径部署），覆盖地址校验 / 协议与凭据拒绝 / 归一化 / 查询串与片段拒绝 / 空格拒绝、不可达探测失败与重试、HTTP 错误 / 非 Solune 响应 / 超时 / 离线分类、成功保存与自动连接、`?setup=1` / `?url=`、清除已保存地址（含取消进行中的自动连接与原生桥 `clearLastUrl`）、已保存服务器不可达恢复、损坏本地地址回退原生桥、`SoluneNative` 原生桥接（不跳转 WebView）、Tauri 注入桥在设置页显示服务器卡片与客户端信息并触发重配置、离线错误页重试 / 切换服务器与窄屏无溢出可访问性；共 14 项。
- **原生桌面 / 移动壳构建**：Tauri 2 桌面壳通过 `cargo fmt -- --check`、`cargo clippy --all-targets -- -D warnings`、14 项 Rust 单元测试（本地壳 URL 仅接受 `tauri://localhost` 与 `http(s)://tauri.localhost` / origin 锁定 / 外部链接分类 / 重置地址 / 重配置动作 / 同源新窗口 / 注入桥脚本 / 窗口状态解析与缩放持久化 / 正常窗口尺寸占位过滤与几何回退 / 应用级菜单 / 下载命名与冲突编号 / 下载目录回退 / 文件名截断尾部清理）与 Linux `.deb` 打包校验；Capacitor 6 移动壳通过 11 项 Android JVM 单测（7 项 `ServerUrlPolicy` URL 策略含子路径 / 空白 / 控制字符 / 路径穿越边界 + 3 项 `DownloadPolicy` 文件保存 / MIME 策略（含截断代理对安全与尾部清理）+ 1 项 Capacitor 模板）、`assembleDebug` 与正式 keystore 的 `assembleRelease bundleRelease` 签名 APK / AAB（`apksigner verify` 与 `jarsigner -verify` 通过，缺签名时 release 构建快速失败）；CI 增加 iOS plist 校验与模拟器编译；发布工作流覆盖 Linux / Windows / macOS 桌面安装包与 Android / iOS 签名包。
- **发布与安装包工程**：`scripts/verify_release.py` 校验 73 个版本标记与 tag 一致，并校验 Android `versionCode` 与 iOS `CURRENT_PROJECT_VERSION` 一致，同时校验三份品牌 Logo 版本徽章、`uv.lock` / `Cargo.lock` / `package-lock.json` 版本、原生客户端安全 / 打包约束（`%BASE_URL%` PWA 资源、Tauri capability / CSP、iOS 后台音频与加密声明、Web manifest）以及一键在线安装脚本 `deploy/install.sh` 的存在性、可执行权限与安全 / 生命周期契约；单个 `solune` Python 发行包（内核 + 插件 SDK + 21 个官方插件 + 双前端）经 archive 校验、`twine check` 与干净环境真实启动冒烟；Docker 镜像改用非 root UID 10001 并带 OCI 标签与容器运行时冒烟（CI 动态校验版本标签与 `/healthz`）；`release.yml` 支持 tag 正式发布与手动 dry-run（聚合产物 + `SHA256SUMS.txt` 校验，部分 Android Secrets 明确报错），所需凭据与步骤见 [`docs/发布指南.md`](docs/发布指南.md)。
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
python3 scripts/verify_release.py --tag v0.1.25
python3 scripts/prepare_python_dist.py && uv build --package solune --out-dir dist/python
python3 scripts/verify_python_dist.py --dist dist/python --version 0.1.25
python3 scripts/smoke_python_dist.py --dist dist/python --version 0.1.25
python3 scripts/assemble_release_assets.py --input dist --output release --version 0.1.25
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

拾光仍在持续迭代，以下如实区分「已经可用」与「仍在路上」。

### ✅ 已实现（基础能力 + M2 + M3 + M4 收尾）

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
- [x] 工程化：Dockerfile/compose、反向代理示例、CI 8 个 Job（后端 lint/format/shellcheck/覆盖率/全量系统测试 + 前端 typecheck/单测覆盖率/构建 + Python 分发包构建与 wheel 冒烟 + Playwright E2E/视觉基线 + Tauri 桌面 fmt/clippy/test/build + Android 单测/debug APK + iOS 模拟器编译 + Docker 构建/非 root 容器冒烟）、tag 驱动的 Release 工作流（PyPI / GHCR / Linux·Windows·macOS 桌面安装包 / Android·iOS 签名包 / GitHub Release + 校验和）、456 项后端测试、728 项前端 Vitest、72 项 Playwright 测试与 42 张视觉基线、14 项 Rust 单测、11 项 Android JVM 单测、455 项真实服务器系统检查、品牌资产、演示媒体生成器
- [x] v0.1.25 · 安全边界、扫描 / 播放健壮性与前端轮询一致性：访问令牌密码哈希绑定、市场下载与投屏发现受限网络防护、扫描器损坏媒体拒绝与外挂字幕批量同步、`sort_title` / 审计目标截断、稳定分页排序、事件总线同步处理器线程化超时、AI 助手独立年份与「的」保留、一起看每用户配额、WebDAV 集合 URL 结尾斜杠、SDK 路径排除 / 下载锁回收、AI 编号 WebVTT 切块、OpenSubtitles JWT 缓存绑定、原生壳超时与 iOS 主线程 `WKWebView.url`；播放器错误收尾、详情页季加载不阻塞、语言 / TV 偏好跨设备同步、管理侧轮询防重入、覆盖层 Escape 防冲突、轮播焦点 / 减少动态暂停与管理端英文类型标签；新增 `test_v0125_kernel_plugin_improvements.py` 16 项与 Web 7 项、管理侧 6 项 Vitest 回归测试
- [x] v0.1.24 · 批处理、并发健壮性与前端交互一致性：扫描追更 / 相册封面 / FTS 清理 / 后台总览批量 SQL 与 ffmpeg 探测 TTL 单飞缓存、片头片尾章节优先与并发抽帧、弹幕单飞 / 字幕分文件挂载锁 / 照片变体定向清理、自助改密停会话、一起看多轮收敛补发成员与同步、115 满页重复 fail-closed / WebDAV 流式 8 MiB 上限 / AI 字幕翻译并发切块 / TMDB 多季并发、播放器投屏与放映厅竞态 / 短视频激活校验 / 管理侧分页与语言回滚 / TV 对话框作用域 / 灯箱与音乐浮层可访问性 / iOS `clearServer` 来源校验；新增 `test_v0124_kernel_plugin_improvements.py` 15 项与 Web 9 项、管理侧 5 项 Vitest 回归测试
- [x] v0.1.23 · 常规优化、提供方并发与状态一致性：用户 / 管理侧媒体库与后台总览批量查询（计数 / 封面 / 路径 / 文件数 / 活跃会话 / 扫描任务）、元数据 / 字幕 / 弹幕 / 投屏提供方并发调用与顺序保留、一起看死连接清理补发成员与房主同步、字幕翻译单飞与缓存保护、照片变体锁内源指纹重读、媒体库 / 管理侧检索大小写一致、音乐 / 相册 / 追更 / 片单删除前端竞态修复；新增 `test_v0123_kernel_plugin_improvements.py` 10 项与 Web 4 项 Vitest 回归测试
- [x] v0.1.18 · 桌面 / 移动客户端可靠性与 PWA 体验优化：Tauri 下载文件名清洗 / Windows 保留名 / 冲突自动编号、窗口状态兼容旧格式并持久化缩放与正常尺寸、窗口置顶菜单；Android `ServerUrlPolicy` 拒绝内部空白 / 控制字符 / 反斜杠 / `.` `..` 路径段与空查询 / 片段；iOS `SoluneFilePlugin` 主线程状态 / 弹窗冲突保护 / 交互取消回调与临时目录清理、`SoluneLinkPlugin` 系统外链与 Browser 失败回退、返回 / 前进滑动手势、设置页 `location.replace`；共享设置页 `no-store` 探测与错误页统一地址校验；Service Worker 独立缓存与等待中更新监听、Toast「立即刷新」动作；新增 `test_v0118_client_improvements.py` 与前端 / E2E 回归测试
- [x] v0.1.17 · 管理侧与用户侧体验优化及缺陷修复：用户侧 / 管理侧刷新令牌断网、429、5xx 瞬时失败保留会话并在线自动重试恢复、登录页状态检查内联重试与安全 redirect、Toast 上限；批量 SQL 访问过滤（受限库 / 继承年龄分级 / 匿名公开分享）接入搜索 / 联想 / 首页 / 历史 / 收藏 / 片单并在数据库层分页；`BrowseView` 元信息失败警告条、搜索加载中拒绝 loadMore、片单 5 MB 导入限制与防重、片单 / 详情跨路由旧变更丢弃与增删互斥、追更独立重试、偏好写入互斥、音乐 / 相册分页摘要、跳过标记与字幕下载互斥；系统页审计日志防乱序与双刷新、用户 / 存储 / 插件 / 编辑表单并发与提示修正、媒体库路径与排除上限、非法路径 422、个人 API 密钥上限 50；新增 `test_v0117_interface_improvements.py` 3 项与前端 / 系统页回归测试
- [x] v0.1.16 · 内核 / 插件运行时 / 一起看 / 一键安装器加固：`deploy/install.sh` 增加 `SOLUNE_BASE_PATH` 语法 / 布尔 / `SOLUNE_HWACCEL` / 转码并发校验、系统目录前缀保护、`canonical_path` 回退、外部下载 HTTPS 与重定向 HTTPS 限制、损坏配置卸载容忍与未受管 systemd 预览保留、无 Compose 文件时清理残留容器且仅接受 Compose v2、`detect_lan_ip` 保留 `172.16/12`、systemd 单元 `ProtectKernelLogs` / `ProtectClock` / `RestrictNamespaces` / `RestrictAddressFamilies` 加固与 `bubblewrap` 尝试安装；`age_condition` 递归 CTE 继承分级、图片共享引用完整检查；`PluginDB` 拦截 PostgreSQL / SQLite 危险函数、`GuardedHttp` 16 MiB 流式响应上限、`ProcessRpc` 超时终止 worker；字幕 / 弹幕 / 搜索助手 / 推荐提供方超时与字幕 5 MiB / 弹幕 8,000 条 / 市场索引 2 MiB 上限、市场拒绝非 HTTP(S) 下载；一起看自动重连与缓冲 / 时钟偏差 / 房主访客恢复同步、访客就绪不覆盖、切换条目自动离开放映厅；`ShortsView` / `CollectionDetailView` 请求竞态保护；管理侧英文词典补全、Tauri 下载目录收敛、Android 本地页面判定收紧；CI 权限、`verify_release.py` 严格 CSP / plist 校验、sdist 完整资源校验、资产聚合防目录重叠；新增 `test_v0116_kernel_plugin_improvements.py` 15 项与安装器 / 发布 / 前端回归测试
- [x] M4+ · 交互式新手引导：首次登录 4 步导览、可跳过 / 重看、完成状态同步到账号
- [x] M4+ · TV 标准遥控器键值映射：返回 / 确认 / 媒体播放暂停 / 上一首 / 下一首，播放器与音乐播放器响应媒体键
- [x] M4+ · Granian 运行时：`--server granian` / `SOLUNE_SERVER=granian`，CI 全量系统测试真实启动验证
- [x] M4+ · 全链路完整性补全：用户侧家长控制设置、受限媒体库白名单多选与用户 ID 复制、投屏暂停 / 继续 / 停止、全局裸路由 Toast、曲目 / 照片独立详情、音乐历史跳转专辑、全页面分页加载、后台会话停止与动态任务类型筛选、原生壳服务器地址配置页
- [x] M4+ · 生产级加固：字段锁 / 年份清空 / 路径排除规则与存储引用完整性、公开分享匿名媒体、字幕路径防穿越、登录失败限流与 API Key 使用时间、插件热重载 / 重定向白名单 / SQL 守卫、启动会话回收与任务启动顺序、远程存储隔离、管理侧路由与定时器清理、安全响应头
- [x] M4+ · 原生壳与媒体会话：共享原生设置 / 错误页、`/healthz` CORS 探测、Tauri 托盘 / 菜单 / 导航边界 / 品牌图标、Android 动态 `server.url` + 受限 JS 桥 + 返回键与状态栏、iOS 工程配置 / 品牌资源 / 外部链接插件、Web 端 Media Session 媒体键与锁屏元数据、离线提示条
- [x] 文档：设计方案（含 v0.1.25 附录 AA 与历史修复记录）、插件开发指南、部署指南、API 参考、43 张真实截图

### 🚧 仍未完成 / 环境待复测（如实记录）

- [ ] **实体遥控器硬件验证**：标准键盘 / HID 遥控器键值映射已实现并通过单测、E2E 与 `lib/tv` 测试，但尚未在实体电视 / 红外 / 蓝牙遥控器硬件上实测；品牌专有配对由操作系统或电视盒子完成
- [ ] **真实环境复测**：PostgreSQL 端到端、VAAPI / QSV / NVENC 硬件编码实测、bubblewrap 在目标 Linux 主机的命名空间边界在当前开发环境缺少真实服务或硬件，已通过方言/参数/命令构造单测、CI runner bwrap 路径与自动回退覆盖，部署前建议在目标环境复测
- [ ] 官方云盘 / SMB / TMDB / 豆瓣 / 在线字幕 / AI 等依赖第三方接口与部署者凭据的真实互联网服务：已通过本地假 HTTP 服务的真实插件运行时链路 + 协议级单测覆盖，部署前请用自有凭据复测；DLNA 投屏仅通过协议解析 / SOAP 构造单测与播放器面板 E2E 覆盖，未连接真实局域网设备
- [ ] **原生安装包与真机验证**：发布工作流已配置 PyPI / GHCR / Linux `.deb/.rpm/.AppImage` / Windows NSIS+MSI / macOS Universal DMG / Android 签名 APK+AAB 与 `SHA256SUMS.txt`；Android 正式签名需要仓库配置 `ANDROID_KEYSTORE_*` Secrets（配置方法见 `docs/发布指南.md`）；当前没有 Apple 账号与 Windows 代码签名证书，因此 v0.1.25 不产出 iOS 签名 IPA（仅保留 iOS 模拟器编译），Windows / macOS 桌面安装包为未签名构建；配置对应签名凭据后发布流程会自动启用签名 IPA 与桌面签名。Android / iOS 真机上的局域网连接、系统返回键、锁屏媒体键、后台音频、原生文件保存面板与托盘行为仍需在实体设备上复测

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
