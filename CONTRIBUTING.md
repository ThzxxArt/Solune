# 贡献指南 · Contributing to Solune

欢迎来到拾光！无论是修一个错别字、补充解析规则，还是写一个全新的插件，都非常感谢。

## 开发环境

| 工具 | 版本 | 用途 |
|---|---|---|
| Python | 3.13+ | 后端内核、插件、SDK |
| uv | 最新稳定版 | Python 依赖与 workspace 管理 |
| Node.js | 22+ | 前端构建 |
| pnpm | 10+（`corepack enable`，`packageManager: pnpm@10.0.0`） | 前端 monorepo |
| ffmpeg / ffprobe | 6+ | 媒体探测、抽帧、转码（测试需要） |

```bash
# 1. Python 侧：安装整个 workspace（内核 + SDK + 官方插件 + 开发依赖）
uv sync --all-packages

# 2. 前端依赖并构建
cd frontend
pnpm install
pnpm build          # 产出 frontend/web/dist 与 frontend/admin/dist

# 3. 生成一份演示媒体（可选，需要 Pillow 与 ffmpeg，约 20 秒）
cd ..
uv run python scripts/seed_demo.py --out demo-media

# 4. 启动（会自动托管两个前端）
uv run solune serve --host 127.0.0.1 --port 8000 --data-dir ./.solune-data
```

- 用户侧：<http://127.0.0.1:8000>　管理侧：<http://127.0.0.1:8000/admin/>　API 文档：<http://127.0.0.1:8000/api/docs>
- 首次打开会进入初始化向导，创建第一个管理员账号。

### 前端热更新开发

```bash
# 终端 A：后端
uv run solune serve --host 127.0.0.1 --port 8000 --data-dir ./.solune-data
# 终端 B：用户侧（http://localhost:5173）
pnpm --dir frontend --filter @solune/web dev
# 终端 C：管理侧（http://localhost:5174/admin/）
pnpm --dir frontend --filter @solune/admin dev
```

Vite 开发服务器会把 `/api` 代理到 `127.0.0.1:8000`。

## 提交前自检

```bash
uv run ruff check backend packages plugins scripts
uv run ruff format --check backend packages plugins scripts
uv run pytest
pnpm --dir frontend -r typecheck
pnpm --dir frontend build
```

## 代码约定

- **Python**：3.13 语法，4 空格缩进，行宽 110，`ruff` 统一格式；所有 I/O 使用 `async`。
- **插件边界**：插件只能依赖 `solune-plugin-sdk`，**禁止**导入 `solune.*` 内核私有模块。
- **接口契约**：破坏 `solune-plugin-sdk` 或 `/api/v1` 兼容性的改动必须提升主版本号，并在 PR 中说明迁移方式。
- **版本号**：遵循语义化版本，当前所有包统一为 `0.1.11`（单包 `solune` 发行，内核、SDK 与 21 个官方插件版本由 `scripts/verify_release.py` 的 73 个版本标记共同校验，并校验 Android `versionCode` 与 iOS `CURRENT_PROJECT_VERSION` 一致）；升级时同步更新全部版本标记。
- **中文文案**：用户可见文案使用简体中文，风格自然、克制，避免直译腔。
- **前端**：Vue 3 `<script setup lang="ts">`；设计令牌统一来自 `frontend/tokens/tokens.css`，不要在组件里硬编码新的品牌色。
- **提交信息**：建议 Conventional Commits，例如 `feat(plugin): add bangumi metadata provider`、`fix(player): resume position on ready`。

## 添加一个官方插件

1. 在 `plugins/` 下新建目录（参考 `plugins/metadata-nfo` 或纯声明式的 `plugins/parser-zh`）；
2. 编写 `pyproject.toml` 并声明 entry point `solune.plugins`；
3. 编写 `solune-plugin.toml` 清单（id、name、version、`solune_api = ">=1.0,<2.0"`、权限、能力）；
4. 在 `README.md` 的插件表与 `docs/插件开发指南.md` 中登记；
5. 运行 `uv sync --all-packages` 让新包进入 workspace，并补充测试。

详见 [`docs/插件开发指南.md`](docs/插件开发指南.md)。

## 报告问题

提交 Issue 时请附上：Solune 版本、操作系统与部署方式、复现步骤、期望与实际结果，以及相关日志（终端输出、`docker compose logs solune` 或 `journalctl -u solune`；`<数据目录>/logs/` 为预留目录，当前日志默认输出到标准输出）。安全问题请不要公开提交 Issue，参见 [SECURITY.md](SECURITY.md)。
