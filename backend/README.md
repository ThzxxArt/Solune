# Solune（拾光）

Solune 是一款面向中文用户、**一切皆插件**的现代化自托管媒体中心：电影、电视剧、综艺、短剧、短视频、音乐与图片统一管理，提供中文命名解析、NFO / TMDB / 豆瓣 / Bangumi 刮削、直链与 HLS 硬件加速转码、字幕、弹幕、片单、一起看、插件市场、多用户与家长分级等能力。

本 PyPI 包提供内核、FastAPI 服务端与 `solune` CLI，并内置构建好的用户侧 Web 与管理后台前端（`solune._static`），安装后无需 Node.js 即可直接启动：

```bash
# Python 3.13+；转码/探测需要系统安装 ffmpeg / ffprobe
pip install "solune[official]"     # 同时安装 21 个官方插件；只装内核用 pip install solune
solune serve --host 0.0.0.0 --port 8000 --data-dir ~/.solune
```

启动后访问：

- 用户侧：<http://127.0.0.1:8000>
- 管理侧：<http://127.0.0.1:8000/admin/>
- API 文档：<http://127.0.0.1:8000/api/docs>
- 健康检查：<http://127.0.0.1:8000/healthz>

首次打开会进入初始化向导创建管理员；忘记密码时可执行：

```bash
solune create-admin --username admin --data-dir ~/.solune
```

## 相关链接

- [项目主页与完整文档](https://github.com/ThzxxArt/Solune)
- [部署指南](https://github.com/ThzxxArt/Solune/blob/main/docs/部署指南.md)
- [插件开发指南](https://github.com/ThzxxArt/Solune/blob/main/docs/插件开发指南.md)
- [API 参考](https://github.com/ThzxxArt/Solune/blob/main/docs/API.md)
- [问题反馈](https://github.com/ThzxxArt/Solune/issues)

本项目基于 [MIT License](https://github.com/ThzxxArt/Solune/blob/main/LICENSE) 开源。Solune 只管理用户合法拥有或有权访问的媒体，不提供、不托管、不下载任何影视或音乐资源。
