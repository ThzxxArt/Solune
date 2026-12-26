"""Bark notification channel (iOS push via HTTP)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from solune_plugin_sdk import Plugin, PluginContext

DEFAULT_EVENTS = "watchlist.new_episode"
ALLOWED_EVENTS = {"watchlist.new_episode", "item.imported", "library.scanned", "item.metadata.updated", "*"}
KNOWN_EVENTS = ("watchlist.new_episode", "item.imported", "library.scanned", "item.metadata.updated")


def parse_events(value: Any) -> list[str]:
    if isinstance(value, (list, tuple)):
        parts = [str(part) for part in value]
    else:
        parts = str(value or DEFAULT_EVENTS).split(",")
    events: list[str] = []
    for part in parts:
        name = part.strip()
        if name == "*":
            return list(KNOWN_EVENTS)
        if name in ALLOWED_EVENTS and name not in events:
            events.append(name)
    return events or ["watchlist.new_episode"]


def summarize(event_type: str, payload: dict[str, Any]) -> tuple[str, str]:
    if event_type == "watchlist.new_episode":
        series = str(payload.get("seriesTitle") or "追更剧集")
        episode = str(payload.get("episodeTitle") or "新一集")
        return f"追更更新 · {series}", f"{series} 更新了 {episode}"
    if event_type == "item.imported":
        return "新作品入库", f"条目 {payload.get('itemId') or ''} 已入库"
    if event_type == "library.scanned":
        return "媒体库扫描完成", f"扫描完成：{payload.get('libraryId') or ''}"
    if event_type == "item.metadata.updated":
        title = str(payload.get("title") or payload.get("itemId") or "条目")
        return "元数据已更新", f"{title} 的元数据已更新"
    return "Solune 通知", f"{event_type}"


class BarkChannel:
    name = "bark"

    def __init__(self, ctx: PluginContext) -> None:
        self.ctx = ctx
        self.deliveries = 0

    async def send(self, event_type: str, payload: dict[str, Any]) -> bool:
        server = str(self.ctx.config.get("server") or "https://api.day.app").strip().rstrip("/")
        key = str(self.ctx.config.get("device_key") or "").strip()
        if not key:
            return False
        title, body = summarize(event_type, payload)
        try:
            response = await self.ctx.http.post(
                f"{server}/{quote(key, safe='')}",
                json={
                    "title": title[:120],
                    "body": body[:1000],
                    "group": str(self.ctx.config.get("group") or "Solune")[:80],
                },
                timeout=8.0,
            )
            if not 200 <= response.status_code < 300:
                self.deliveries += 1
                return False
            try:
                data = response.json()
                if not isinstance(data, dict) or data.get("code") is None:
                    raise ValueError("missing bark code")
                code = int(data["code"])
            except Exception:
                self.deliveries += 1
                self.ctx.logger.warning("bark delivery returned an invalid response")
                return False
            self.deliveries += 1
            if code not in (0, 200):
                self.ctx.logger.warning("bark delivery rejected", code=code)
                return False
            return True
        except Exception as exc:
            self.ctx.logger.warning("bark delivery failed", event_type=event_type, error=str(exc))
            return False


class NotifyBarkPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        channel = BarkChannel(ctx)
        ctx.register(
            "notification.channel",
            "bark",
            channel,
            priority=50,
            label="Bark",
            description="向 iOS 设备推送通知",
        )
        for event_type in parse_events(ctx.config.get("events")):

            async def handler(payload: dict[str, Any], _event: str = event_type) -> None:
                await channel.send(_event, payload)

            ctx.subscribe(event_type, handler)


plugin = NotifyBarkPlugin()
