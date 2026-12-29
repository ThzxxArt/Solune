"""DLNA / UPnP AVTransport casting: SSDP discovery and SOAP control commands."""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import re
import socket
import time
import xml.etree.ElementTree as ET
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urljoin, urlparse

import httpx
import structlog

if TYPE_CHECKING:
    from .context import AppContext

logger = structlog.get_logger("solune.cast")

SSDP_ADDRESS = ("239.255.255.250", 1900)
SSDP_ST = "urn:schemas-upnp-org:device:MediaRenderer:1"
AVTRANSPORT_TYPE = "urn:schemas-upnp-org:service:AVTransport:1"
DEFAULT_DISCOVERY_TIMEOUT = 1.2


@dataclass(slots=True)
class CastDevice:
    id: str
    name: str
    location: str
    control_url: str
    device_type: str = "MediaRenderer"

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "name": self.name,
            "location": self.location,
            "controlUrl": self.control_url,
            "type": self.device_type,
        }


def parse_ssdp_response(data: bytes) -> dict[str, str]:
    """Parse an SSDP search response into lower-cased header → value."""

    text = data.decode("utf-8", errors="replace")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or not lines[0].upper().startswith("HTTP/"):
        return {}
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            key, value = line.split(":", 1)
            headers[key.strip().lower()] = value.strip()
    return headers


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _safe_device_host(hostname: str | None) -> bool:
    """Reject loopback/link-local/metadata targets in SSDP-provided LOCATION URLs."""

    host = str(hostname or "").strip().lower().rstrip(".")
    if not host or host == "localhost" or host.endswith(".localhost"):
        return False
    try:
        address = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return True
    if address.is_loopback or address.is_link_local or address.is_multicast or address.is_unspecified:
        return False
    return not address.is_reserved


def parse_device_description(xml_text: str, location: str) -> CastDevice | None:
    """Extract friendly name and AVTransport control URL from a UPnP description."""

    upper = (xml_text or "").upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        return None
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None
    friendly = ""
    udn = ""
    control_url = ""
    device_type = "MediaRenderer"
    for element in root.iter():
        name = _local_name(element.tag)
        text = (element.text or "").strip()
        if name == "friendlyName" and text and not friendly:
            friendly = text
        elif name == "UDN" and text and not udn:
            udn = text
        elif name == "deviceType" and text and "MediaRenderer" in text:
            device_type = "MediaRenderer"
    parsed_location = urlparse(location)
    if (
        parsed_location.scheme not in {"http", "https"}
        or not parsed_location.hostname
        or not _safe_device_host(parsed_location.hostname)
    ):
        return None
    # Find the AVTransport service block.
    for service in root.iter():
        if _local_name(service.tag) != "service":
            continue
        service_type = ""
        service_control = ""
        for child in service:
            child_name = _local_name(child.tag)
            value = (child.text or "").strip()
            if child_name == "serviceType":
                service_type = value
            elif child_name == "controlURL":
                service_control = value
        if "AVTransport" in service_type and service_control:
            candidate = urljoin(location, service_control)
            parsed_control = urlparse(candidate)
            if (
                parsed_control.scheme in {"http", "https"}
                and (parsed_control.hostname or "").lower() == (parsed_location.hostname or "").lower()
            ):
                control_url = candidate
            break
    if not friendly or not control_url:
        return None
    parsed = parsed_location
    device_id = udn.rsplit(":", 1)[-1] if udn else parsed.hostname or friendly
    return CastDevice(
        id=device_id,
        name=friendly,
        location=location,
        control_url=control_url,
        device_type=device_type,
    )


def _ssdp_discover(timeout: float) -> list[str]:
    """Send an M-SEARCH request and collect LOCATION headers (blocking)."""

    locations: list[str] = []
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    except OSError:
        return locations
    try:
        try:
            sock.settimeout(0.3)
            message = "\r\n".join(
                [
                    "M-SEARCH * HTTP/1.1",
                    f"HOST: {SSDP_ADDRESS[0]}:{SSDP_ADDRESS[1]}",
                    'MAN: "ssdp:discover"',
                    "MX: 1",
                    f"ST: {SSDP_ST}",
                    "",
                    "",
                ]
            ).encode("utf-8")
            for _ in range(2):
                sock.sendto(message, SSDP_ADDRESS)
        except OSError:
            return locations
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                data, _addr = sock.recvfrom(65535)
            except TimeoutError:
                continue
            except OSError:
                break
            headers = parse_ssdp_response(data)
            location = headers.get("location")
            if location and location not in locations:
                locations.append(location)
    finally:
        with contextlib.suppress(OSError):
            sock.close()
    return locations


def _soap_envelope(service_type: str, action: str, arguments: dict[str, str]) -> str:
    args = "".join(f"<{key}>{value}</{key}>" for key, value in arguments.items())
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
        f'<s:Body><u:{action} xmlns:u="{service_type}"><InstanceID>0</InstanceID>{args}</u:{action}></s:Body>'
        "</s:Envelope>"
    )


def _xml_text(value: Any) -> str:
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def didl_metadata(title: str, url: str, mime: str = "video/mp4") -> str:
    # Escape every DIDL text node: unescaped URL/quote characters would let a caller break out of
    # the metadata XML parsed by the renderer even though the outer SOAP envelope stays valid.
    escaped_title = _xml_text(title)
    escaped_url = _xml_text(url)
    escaped_mime = _xml_text(mime)
    return (
        '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
        '<item id="solune-cast" parentID="-1" restricted="1">'
        f"<dc:title>{escaped_title}</dc:title>"
        "<upnp:class>object.item.videoItem</upnp:class>"
        f'<res protocolInfo="http-get:*:{escaped_mime}:*">{escaped_url}</res>'
        "</item></DIDL-Lite>"
    )


class CastService:
    """Discovers DLNA renderers and sends AVTransport commands."""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self._devices: dict[str, CastDevice] = {}
        self._discovered_at = 0.0
        self._lock = asyncio.Lock()

    async def discover(
        self,
        *,
        force: bool = False,
        timeout: float = DEFAULT_DISCOVERY_TIMEOUT,  # noqa: ASYNC109
    ) -> list[CastDevice]:
        if not self.ctx.settings.cast_enabled:
            return []
        async with self._lock:
            if not force and self._devices and time.monotonic() - self._discovered_at < 15.0:
                return list(self._devices.values())
            locations = await asyncio.to_thread(_ssdp_discover, timeout)
            semaphore = asyncio.Semaphore(8)

            async def fetch_device(client: httpx.AsyncClient, location: str) -> CastDevice | None:
                parsed_location = urlparse(location)
                if (
                    parsed_location.scheme not in {"http", "https"}
                    or not parsed_location.hostname
                    or not _safe_device_host(parsed_location.hostname)
                ):
                    return None

                async def fetch() -> CastDevice | None:
                    if hasattr(client, "stream"):
                        async with client.stream("GET", location) as response:
                            if response.status_code != 200:
                                return None
                            try:
                                declared = int(response.headers.get("content-length") or 0)
                            except (TypeError, ValueError):
                                declared = 0
                            if declared > 256 * 1024:
                                return None
                            chunks: list[bytes] = []
                            size = 0
                            async for chunk in response.aiter_bytes():
                                size += len(chunk)
                                if size > 256 * 1024:
                                    raise ValueError("device description too large")
                                chunks.append(chunk)
                        text = b"".join(chunks).decode("utf-8", errors="replace")
                    else:
                        response = await client.get(location)
                        if response.status_code != 200:
                            return None
                        text = response.text
                        if len(text.encode("utf-8", errors="replace")) > 256 * 1024:
                            return None
                    return parse_device_description(text, location)

                async with semaphore:
                    try:
                        # A single overall deadline prevents a slow-trickle response from holding the
                        # discovery lock indefinitely despite per-read socket timeouts.
                        return await asyncio.wait_for(fetch(), timeout=5.0)
                    except Exception as exc:
                        logger.warning("cast device description failed", location=location, error=str(exc))
                        return None

            async with httpx.AsyncClient(timeout=httpx.Timeout(4.0), follow_redirects=False) as client:
                found_devices = await asyncio.gather(
                    *(fetch_device(client, location) for location in locations)
                )
            devices: dict[str, CastDevice] = {}
            for device in found_devices:
                if device is not None:
                    devices[device.id] = device
            self._devices = devices
            self._discovered_at = time.monotonic()
            return list(devices.values())

    def find_device(self, device_id: str) -> CastDevice | None:
        return self._devices.get(device_id)

    async def _post_soap(self, device: CastDevice, action: str, arguments: dict[str, str]) -> bool:
        body = _soap_envelope(AVTRANSPORT_TYPE, action, arguments)
        headers = {
            "Content-Type": 'text/xml; charset="utf-8"',
            "SOAPACTION": f'"{AVTRANSPORT_TYPE}#{action}"',
        }
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(6.0), follow_redirects=False) as client:
                if hasattr(client, "stream"):
                    async with client.stream(
                        "POST", device.control_url, content=body.encode("utf-8"), headers=headers
                    ) as response:
                        return 200 <= response.status_code < 300
                response = await client.post(
                    device.control_url, content=body.encode("utf-8"), headers=headers
                )
                return 200 <= response.status_code < 300
        except Exception as exc:
            logger.warning("cast command failed", device=device.name, action=action, error=str(exc))
            return False

    async def play(self, device_id: str, *, url: str, title: str, mime: str = "video/mp4") -> dict[str, Any]:
        device = self.find_device(device_id)
        if device is None:
            devices = await self.discover()
            device = next((entry for entry in devices if entry.id == device_id), None)
        if device is None:
            raise LookupError("投屏设备不存在或已离线")
        metadata = didl_metadata(title, url, mime)
        ok_uri = await self._post_soap(
            device,
            "SetAVTransportURI",
            {
                "CurrentURI": _xml_escape(url),
                "CurrentURIMetaData": _xml_escape(metadata),
            },
        )
        if not ok_uri:
            return {"ok": False, "device": device.to_dict(), "action": "SetAVTransportURI"}
        ok_play = await self._post_soap(device, "Play", {"Speed": "1"})
        return {"ok": ok_play, "device": device.to_dict(), "action": "Play"}

    async def control(self, device_id: str, action: str) -> dict[str, Any]:
        device = self.find_device(device_id)
        if device is None:
            raise LookupError("投屏设备不存在或已离线")
        if action not in {"play", "pause", "stop"}:
            raise ValueError("不支持的投屏控制指令")
        arguments = {"Speed": "1"} if action == "play" else {}
        ok = await self._post_soap(device, action.capitalize(), arguments)
        return {"ok": ok, "device": device.to_dict(), "action": action}


def _xml_escape(value: str) -> str:
    return (
        re.sub(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9A-Fa-f]+);)", "&amp;", str(value))
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


# Type alias kept for tests that inject a custom fetcher.
DescriptionFetcher = Callable[[str], Awaitable[str | None]]
