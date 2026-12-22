"""Declarative Chinese filename parsing rules pack."""

from pathlib import Path

from solune_plugin_sdk import DeclarativePlugin

plugin = DeclarativePlugin(Path(__file__).parent / "solune-plugin.toml")
