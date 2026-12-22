"""Variety, short drama & short video media kinds (declarative)."""

from pathlib import Path

from solune_plugin_sdk import DeclarativePlugin

plugin = DeclarativePlugin(Path(__file__).parent / "solune-plugin.toml")
