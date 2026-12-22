"""Example UI plugin: a home-page section delivered as a remote ES module."""

from pathlib import Path

from solune_plugin_sdk import DeclarativePlugin

plugin = DeclarativePlugin(Path(__file__).parent / "solune-plugin.toml")
