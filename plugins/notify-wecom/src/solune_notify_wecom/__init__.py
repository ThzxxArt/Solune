"""WeCom (企业微信) group robot notification channel."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from solune_plugin_sdk import Plugin, PluginContext

DEFAULT_EVENTS = "watchlist.new_episode,library.scanned"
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


def _truncate_utf8(text: str, limit: int = 3800) -> str:
    data = text.encode("utf-8")
    if len(data) <= limit:
        return text
    return data[: limit - 3].decode("utf-8", errors="ignore") + "…"


def format_markdown(event_type: str, payload: dict[str, Any]) -> str:
    if event_type == "watchlist.new_episode":
        series = str(payload.get("seriesTitle") or "追更剧集")
        episode = str(payload.get("episodeTitle") or "新一集")
        return f"### 📺 追更更新\n> **{series}** 更新了 **{episode}**\n> 来自 Solune · 拾光"
    if event_type == "item.imported":
        return f"### ✨ 新作品入库\n> 条目 `{payload.get('itemId') or ''}` 已入库\n> 来自 Solune · 拾光"
    if event_type == "library.scanned":
        return f"### 🔍 媒体库扫描完成\n> 媒体库 `{payload.get('libraryId') or ''}` 扫描完成\n> 来自 Solune · 拾光"
    if event_type == "item.metadata.updated":
        return f"### 🏷️ 元数据已更新\n> {payload.get('title') or payload.get('itemId') or '条目'}\n> 来自 Solune · 拾光"
    return f"### 🔔 Solune 通知\n> 事件：{event_type}"


class WecomChannel:
    name = "wecom"

    def __init__(self, ctx: PluginContext) -> None:
        self.ctx = ctx
        self.deliveries = 0

    async def send(self, event_type: str, payload: dict[str, Any]) -> bool:
        url = str(self.ctx.config.get("webhook_url") or "").strip()
        if not url:
            return False
        body = {
            "msgtype": "markdown",
            "markdown": {"content": _truncate_utf8(format_markdown(event_type, payload))},
        }
        try:
            response = await self.ctx.http.post(url, json=body, timeout=8.0)
            if not 200 <= response.status_code < 300:
                self.deliveries += 1
                return False
            try:
                data = response.json()
            except Exception:
                data = None
            self.deliveries += 1
            if not isinstance(data, dict) or data.get("errcode") not in {0, "0"}:
                self.ctx.logger.warning(
                    "wecom delivery rejected",
                    errcode=data.get("errcode") if isinstance(data, dict) else None,
                    errmsg=data.get("errmsg") if isinstance(data, dict) else None,
                )
                return False
            return True
        except Exception as exc:
            self.ctx.logger.warning("wecom delivery failed", event_type=event_type, error=str(exc))
            return False


class NotifyWecomPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        channel = WecomChannel(ctx)
        ctx.register(
            "notification.channel",
            "wecom",
            channel,
            priority=50,
            label="企业微信机器人",
            description="向企业微信群推送 Markdown 消息",
        )
        for event_type in parse_events(ctx.config.get("events")):

            async def handler(payload: dict[str, Any], _event: str = event_type) -> None:
                await channel.send(_event, payload)

            ctx.subscribe(event_type, handler)


plugin = NotifyWecomPlugin()
