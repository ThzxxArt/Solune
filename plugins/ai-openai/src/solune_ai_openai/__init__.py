"""OpenAI-compatible AI plugin: natural-language search + subtitle translation."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from solune_plugin_sdk import Plugin, PluginContext

ALLOWED_KINDS = ["movie", "series", "variety", "short_drama", "short_video", "music", "photo"]
SEARCH_SYSTEM_PROMPT = (
    "你是 Solune 媒体库的搜索助手。把用户的中文自然语言需求转换成严格的 JSON 对象，不要输出解释或 Markdown。"
    "字段：keywords（字符串数组，片名/人名/题材等检索关键词，1-4 个）、kinds（数组，只能取 "
    + "/".join(ALLOWED_KINDS)
    + "）、genres（类型/题材标签数组，可空）、yearFrom（整数或 null）、yearTo（整数或 null）、explanation（一句中文说明）。"
)
TRANSLATE_SYSTEM_PROMPT = (
    "你是专业字幕翻译。把输入 WebVTT 字幕的正文翻译为 {language}，必须原样保留 WEBVTT 文件头、cue 序号、时间轴与空行结构，"
    "只输出翻译后的 WebVTT 内容，不要添加解释。"
)


def strip_code_fence(text: str) -> str:
    value = (text or "").strip()
    if value.startswith("```"):
        value = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", value)
        value = re.sub(r"\s*```$", "", value)
    return value.strip()


def parse_json_object(text: str) -> dict[str, Any] | None:
    cleaned = strip_code_fence(text)
    try:
        value = json.loads(cleaned)
    except ValueError:
        match = re.search(r"\{.*\}", cleaned, re.S)
        if not match:
            return None
        try:
            value = json.loads(match.group(0))
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


def normalize_interpretation(data: dict[str, Any]) -> dict[str, Any]:
    keywords = [str(item).strip() for item in (data.get("keywords") or []) if str(item).strip()][:6]
    kinds = [str(item) for item in (data.get("kinds") or []) if str(item) in ALLOWED_KINDS]
    genres = [str(item).strip() for item in (data.get("genres") or []) if str(item).strip()][:6]

    def _year(value: Any) -> int | None:
        try:
            year = int(value)
        except (TypeError, ValueError):
            return None
        return year if 1900 <= year <= 2100 else None

    return {
        "keywords": keywords,
        "kinds": kinds,
        "genres": genres,
        "yearFrom": _year(data.get("yearFrom")),
        "yearTo": _year(data.get("yearTo")),
        "explanation": str(data.get("explanation") or ""),
    }


class AiProvider:
    name = "openai"

    def __init__(self, ctx: PluginContext) -> None:
        self.ctx = ctx

    @property
    def base_url(self) -> str:
        return str(self.ctx.config.get("base_url") or "https://api.openai.com/v1").rstrip("/")

    def _ready(self) -> bool:
        return bool(self.ctx.config.get("enabled", True)) and bool(
            str(self.ctx.config.get("api_key") or "").strip()
        )

    async def _chat(self, messages: list[dict[str, str]]) -> str:
        if not self._ready():
            raise RuntimeError("AI 插件未配置 API Key")
        model = str(self.ctx.config.get("model") or "gpt-4o-mini")
        try:
            timeout = float(self.ctx.config.get("timeout_seconds") or 40)
        except (TypeError, ValueError):
            timeout = 40.0
        response = await self.ctx.http.post(
            f"{self.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.ctx.config.get('api_key')}",
                "Content-Type": "application/json",
            },
            json={"model": model, "messages": messages, "temperature": 0.2},
            timeout=timeout,
        )
        if response.status_code >= 400:
            raise RuntimeError(f"AI 接口返回 HTTP {response.status_code}")
        payload = response.json()
        choices = payload.get("choices") if isinstance(payload, dict) else None
        if not isinstance(choices, list) or not choices:
            raise RuntimeError("AI 接口未返回内容")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("AI 接口返回空内容")
        return content

    async def interpret(self, query: str) -> dict[str, Any] | None:
        if not self._ready():
            return None
        try:
            content = await self._chat(
                [
                    {"role": "system", "content": SEARCH_SYSTEM_PROMPT},
                    {"role": "user", "content": str(query)},
                ]
            )
        except Exception as exc:
            self.ctx.logger.warning("ai interpret failed", error=str(exc))
            return None
        data = parse_json_object(content)
        if data is None:
            return None
        return normalize_interpretation(data)

    async def translate_vtt(self, vtt: str, target_language: str) -> str | None:
        if not self._ready():
            return None
        system = TRANSLATE_SYSTEM_PROMPT.replace("{language}", target_language)
        text = (vtt or "").strip()
        if not text:
            return None
        # Keep the request size bounded; very large subtitle files are rejected gracefully.
        if len(text) > 120_000:
            text = text[:120_000].rsplit("\n\n", 1)[0]
        content = await self._chat(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": text},
            ]
        )
        cleaned = strip_code_fence(content).strip()
        if not cleaned:
            return None
        if not cleaned.upper().startswith("WEBVTT"):
            cleaned = "WEBVTT\n\n" + cleaned
        return cleaned


class AiOpenAiPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        provider = AiProvider(ctx)
        ctx.register(
            "search.assistant",
            "openai",
            provider,
            priority=60,
            label="OpenAI 兼容 AI",
            description="自然语言搜索理解",
        )
        ctx.register(
            "subtitle.processor",
            "openai",
            provider,
            priority=60,
            label="AI 字幕翻译",
            description="调用大模型翻译字幕",
        )


plugin = AiOpenAiPlugin()
