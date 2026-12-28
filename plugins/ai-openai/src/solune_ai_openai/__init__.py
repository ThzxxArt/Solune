"""OpenAI-compatible AI plugin: natural-language search + subtitle translation."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from solune_plugin_sdk import Plugin, PluginContext

DEFAULT_BASE_URL = "https://api.openai.com/v1"
ALLOWED_KINDS = ["movie", "series", "variety", "short_drama", "short_video", "music", "photo"]
MAX_CHUNK_CHARS = 30_000
INTERPRET_CACHE_TTL = 7 * 86400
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
    decoder = json.JSONDecoder()
    try:
        value, _end = decoder.raw_decode(cleaned)
        if isinstance(value, dict):
            return value
    except ValueError:
        pass
    # Scan candidate object starts so prose / extra JSON fragments around the answer do not break parsing.
    for match in re.finditer(r"\{", cleaned):
        try:
            value, _end = decoder.raw_decode(cleaned[match.start() :])
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _string_list(value: Any, limit: int) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (str, int, float)):
            continue
        text = str(item).strip()
        if text and text not in out:
            out.append(text)
        if len(out) >= limit:
            break
    return out


def normalize_interpretation(data: dict[str, Any]) -> dict[str, Any]:
    keywords = list(dict.fromkeys(_string_list(data.get("keywords"), 12)))[:6]
    kinds = [str(item) for item in _string_list(data.get("kinds"), 12) if str(item) in ALLOWED_KINDS]
    kinds = list(dict.fromkeys(kinds))[:6]
    genres = list(dict.fromkeys(_string_list(data.get("genres"), 12)))[:6]

    def _year(value: Any) -> int | None:
        if isinstance(value, bool):
            return None
        try:
            year = int(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return year if 1900 <= year <= 2100 else None

    year_from = _year(data.get("yearFrom"))
    year_to = _year(data.get("yearTo"))
    if year_from is not None and year_to is not None and year_from > year_to:
        year_from, year_to = year_to, year_from
    return {
        "keywords": keywords,
        "kinds": kinds,
        "genres": genres,
        "yearFrom": year_from,
        "yearTo": year_to,
        "explanation": str(data.get("explanation") or "").strip()[:500],
    }


def ensure_webvtt(text: str) -> str:
    """Normalise an LLM response into a WebVTT document with a single leading header."""

    cleaned = strip_code_fence(text or "").strip()
    if not cleaned:
        return ""
    match = re.search(r"(?im)^WEBVTT(?:\s.*)?$", cleaned)
    cleaned = cleaned[match.start() :] if match else "WEBVTT\n\n" + cleaned.lstrip()
    return cleaned.strip()


def split_vtt_chunks(vtt: str, max_chars: int | None = None) -> list[str]:
    """Split a WebVTT document on blank lines into bounded chunks that keep all cues."""

    text = (vtt or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []
    if max_chars is None:
        max_chars = MAX_CHUNK_CHARS
    max_chars = max(64, int(max_chars))
    blocks = [block.strip() for block in re.split(r"\n{2,}", text) if block.strip()]
    if not blocks:
        return []
    header = ""
    if blocks[0].lstrip().upper().startswith("WEBVTT"):
        header = blocks.pop(0)
    prefix = header or "WEBVTT"
    if not blocks:
        return [prefix]
    chunks: list[str] = []
    overhead = len(prefix) + 2
    available = max(1, max_chars - overhead)
    current: list[str] = []
    current_len = overhead

    def flush() -> None:
        nonlocal current, current_len
        if current:
            chunk = prefix + "\n\n" + "\n\n".join(current)
            chunks.append(chunk[:max_chars])
            current = []
            current_len = overhead

    def oversized_parts(block: str) -> list[str]:
        # A single cue / line can exceed the provider window (e.g. one giant WEBVTT block with no
        # blank lines). Split it on line boundaries and, if needed, hard-slice long lines so no
        # outgoing request ever exceeds ``max_chars``. Continuation pieces keep the cue timing line
        # when present so each piece remains structurally valid WebVTT for the model.
        lines = block.split("\n")
        cue_header = lines[0] if lines and "-->" in lines[0] else ""
        continuation_prefix = ""
        if cue_header and len(cue_header) + 1 <= available // 2:
            continuation_prefix = cue_header + "\n"
        budget = max(1, available - len(continuation_prefix))
        pieces: list[str] = []
        buffer: list[str] = []
        buffer_len = 0
        is_first_piece = True

        def flush_line_group() -> None:
            nonlocal buffer, buffer_len, is_first_piece
            if not buffer:
                return
            body = "\n".join(buffer)
            if not is_first_piece and continuation_prefix:
                body = continuation_prefix + body
            pieces.append(body)
            buffer = []
            buffer_len = 0
            is_first_piece = False

        for index, line in enumerate(lines):
            if index == 0 and cue_header:
                # The timing line is handled as the first line so the first piece keeps it.
                pass
            limit = budget if not is_first_piece else available
            if len(line) > limit:
                flush_line_group()
                start = 0
                while start < len(line):
                    piece_budget = budget if not is_first_piece else available
                    piece = line[start : start + piece_budget]
                    if not is_first_piece and continuation_prefix:
                        piece = continuation_prefix + piece
                    pieces.append(piece[:available])
                    is_first_piece = False
                    start += piece_budget
                continue
            extra = len(line) + (1 if buffer else 0)
            if buffer and buffer_len + extra > limit:
                flush_line_group()
                limit = budget if not is_first_piece else available
                if len(line) > limit:
                    start = 0
                    while start < len(line):
                        piece = line[start : start + limit]
                        if not is_first_piece and continuation_prefix:
                            piece = continuation_prefix + piece
                        pieces.append(piece[:available])
                        is_first_piece = False
                        start += limit
                    continue
            buffer.append(line)
            buffer_len += len(line) + (1 if len(buffer) > 1 else 0)
        flush_line_group()
        return [piece[:available] for piece in pieces if piece]

    for block in blocks:
        if len(block) > available:
            flush()
            for part in oversized_parts(block):
                chunks.append(prefix + "\n\n" + part[:available])
            continue
        extra = len(block) + 2
        if current and current_len + extra > max_chars:
            flush()
        current.append(block)
        current_len += extra
    flush()
    return chunks


def merge_vtt_chunks(chunks: list[str]) -> str:
    """Combine translated WebVTT chunks into one document without duplicate headers."""

    parts: list[str] = []
    for chunk in chunks:
        cleaned = ensure_webvtt(chunk)
        if not cleaned:
            continue
        if not parts:
            parts.append(cleaned)
            continue
        lines = cleaned.split("\n")
        if lines and lines[0].strip().upper().startswith("WEBVTT"):
            lines = lines[1:]
            while lines and not lines[0].strip():
                lines.pop(0)
        body = "\n".join(lines).strip()
        if body:
            parts.append(body)
    return "\n\n".join(parts)


class AiProvider:
    name = "openai"

    def __init__(self, ctx: PluginContext) -> None:
        self.ctx = ctx

    @property
    def base_url(self) -> str:
        return (
            str(self.ctx.config.get("base_url") or DEFAULT_BASE_URL).strip().rstrip("/") or DEFAULT_BASE_URL
        )

    @property
    def model(self) -> str:
        return str(self.ctx.config.get("model") or "gpt-4o-mini").strip() or "gpt-4o-mini"

    def _ready(self) -> bool:
        if not self.ctx.config.get("enabled", True):
            return False
        if str(self.ctx.config.get("api_key") or "").strip():
            return True
        # Self-hosted OpenAI-compatible endpoints (Ollama / LM Studio / vLLM) commonly need no key.
        return self.base_url != DEFAULT_BASE_URL

    @staticmethod
    def _content_text(content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    parts.append(part["text"])
            return "".join(parts)
        return ""

    async def _chat(self, messages: list[dict[str, str]]) -> str:
        if not self._ready():
            raise RuntimeError("AI 插件未配置 API Key")
        try:
            timeout = float(self.ctx.config.get("timeout_seconds") or 40)
        except (TypeError, ValueError):
            timeout = 40.0
        timeout = max(1.0, min(300.0, timeout))
        api_key = str(self.ctx.config.get("api_key") or "").strip()
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        response = await self.ctx.http.post(
            f"{self.base_url}/chat/completions",
            headers=headers,
            json={"model": self.model, "messages": messages, "temperature": 0.2},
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
        text = self._content_text(content)
        if not text.strip():
            raise RuntimeError("AI 接口返回空内容")
        return text

    async def interpret(self, query: str) -> dict[str, Any] | None:
        if not self._ready():
            return None
        text = str(query or "").strip()
        if not text:
            return None
        cache_key = (
            f"ai:interpret:{self.base_url}:{self.model}:"
            f"{hashlib.sha256(text.encode('utf-8')).hexdigest()[:32]}"
        )
        cached = await self.ctx.kv.get(cache_key)
        if isinstance(cached, dict) and isinstance(cached.get("keywords"), list):
            return cached
        try:
            content = await self._chat(
                [
                    {"role": "system", "content": SEARCH_SYSTEM_PROMPT},
                    {"role": "user", "content": text},
                ]
            )
        except Exception as exc:
            self.ctx.logger.warning("ai interpret failed", error=str(exc))
            return None
        data = parse_json_object(content)
        if data is None:
            return None
        normalized = normalize_interpretation(data)
        await self.ctx.kv.set(cache_key, normalized, ttl_seconds=INTERPRET_CACHE_TTL)
        return normalized

    async def translate_vtt(self, vtt: str, target_language: str) -> str | None:
        if not self._ready():
            return None
        text = (vtt or "").strip()
        if not text:
            return None
        system = TRANSLATE_SYSTEM_PROMPT.replace("{language}", target_language)
        chunks = split_vtt_chunks(text)
        semaphore = asyncio.Semaphore(3)

        async def translate_chunk(chunk: str) -> str:
            async with semaphore:
                return await self._chat(
                    [
                        {"role": "system", "content": system},
                        {"role": "user", "content": chunk},
                    ]
                )

        # Translate chunks concurrently (bounded so providers are not rate-limited) while keeping
        # merge order identical to the original subtitle timeline.
        translated = list(await asyncio.gather(*(translate_chunk(chunk) for chunk in chunks)))
        return merge_vtt_chunks(translated)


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
