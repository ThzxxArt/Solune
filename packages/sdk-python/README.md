# Solune Plugin SDK

`solune-plugin-sdk` 是 Solune（拾光）内核与插件之间的稳定契约。插件只依赖本包，不导入内核私有模块。

```python
from pathlib import Path
from solune_plugin_sdk import Plugin, PluginContext


class MyPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        ctx.register("metadata.provider", "my-source", MyProvider(ctx), priority=60, kinds=["movie"])
```

详见仓库根目录 `docs/插件开发指南.md`。
