"""Webhook notification channel: forwards subscribed domain events as JSON POSTs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from solune_plugin_sdk import Plugin, PluginContext

DEFAULT_EVENTS = "item.imported,library.scanned"
ALLOWED_EVENTS = {
    "item.imported",
    "item.metadata.updated",
    "library.scanned",
    "watchlist.new_episode",
    "*",
}
KNOWN_EVENTS = ("item.imported", "item.metadata.updated", "library.scanned", "watchlist.new_episode")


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
    return events or ["item.imported"]


class WebhookChannel:
    """Marker object registered for the ``notification.channel`` extension point."""

    name = "webhook"

    def __init__(self, ctx: PluginContext) -> None:
        self.ctx = ctx
        self.deliveries = 0

    async def send(self, event_type: str, payload: dict[str, Any]) -> bool:
        target = str(self.ctx.config.get("url") or "").strip()
        if not target:
            return False
        try:
            response = await self.ctx.http.post(
                target,
                json={"source": "solune", "event": event_type, "payload": payload},
                timeout=8.0,
            )
            self.deliveries += 1
            return 200 <= response.status_code < 300
        except Exception as exc:  # network errors must never break the kernel pipeline
            self.ctx.logger.warning("webhook delivery failed", event_type=event_type, error=str(exc))
            return False


class NotifyWebhookPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        channel = WebhookChannel(ctx)
        ctx.register(
            "notification.channel",
            "webhook",
            channel,
            priority=50,
            label="Webhook",
            description="向任意 URL POST JSON 事件",
        )
        for event_type in parse_events(ctx.config.get("events")):

            async def handler(payload: dict[str, Any], _event: str = event_type) -> None:
                await channel.send(_event, payload)

            ctx.subscribe(event_type, handler)


plugin = NotifyWebhookPlugin()
