"""Default 'Aurora' theme tokens (declarative theme plugin)."""

from pathlib import Path

from solune_plugin_sdk import DeclarativePlugin

plugin = DeclarativePlugin(Path(__file__).parent / "solune-plugin.toml")
