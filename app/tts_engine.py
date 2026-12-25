from __future__ import annotations

import asyncio
import base64
import os
import re
import ssl
import threading
from collections import OrderedDict

import aiohttp
import edge_tts

VOICE_MAP: dict[str, str] = {
    "en": "en-US-AriaNeural",
    "en-us": "en-US-AriaNeural",
    "en-gb": "en-GB-SoniaNeural",
    "zh": "zh-TW-HsiaoChenNeural",
    "zh-tw": "zh-TW-HsiaoChenNeural",
    "zh-cn": "zh-CN-XiaoxiaoNeural",
    "ja": "ja-JP-NanamiNeural",
    "ja-jp": "ja-JP-NanamiNeural",
    "ko": "ko-KR-SunHiNeural",
    "ko-kr": "ko-KR-SunHiNeural",
    "fr": "fr-FR-DeniseNeural",
    "de": "de-DE-KatjaNeural",
    "es": "es-ES-ElviraNeural",
}

_CACHE_MAX = 64
_CACHE_MAX_ITEM_CHARS = 400_000  # ~300 KB of MP3; longer clips are not worth pinning
_cache_lock = threading.Lock()
_AUDIO_CACHE: OrderedDict[tuple[str, str, str], str] = OrderedDict()


_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_RE = re.compile(r"[A-Za-z]")


def detect_lang(text: str, hint: str = "") -> str:
    h = (hint or "").strip().lower().replace("_", "-")
    if h in VOICE_MAP:
        return h
    if h.startswith("zh-hans") or h in ("zh-sg", "zh-my"):
        return "zh-cn"
    if h.startswith("zh-hant") or h in ("zh-hk", "zh-mo"):
        return "zh-tw"
    if h and "-" in h and h.split("-", 1)[0] in VOICE_MAP:
        return h.split("-", 1)[0]

    # Auto-detect script without allocating per-character lists.
    kana = sum(1 for _ in _KANA_RE.finditer(text))
    hangul = sum(1 for _ in _HANGUL_RE.finditer(text))
    cjk = sum(1 for _ in _CJK_RE.finditer(text))
    latin = sum(1 for _ in _LATIN_RE.finditer(text))

    # Avoid a single stray kana (e.g. Taiwan colloquial "の") hijacking a Chinese paragraph.
    if kana >= 2 or (kana == 1 and cjk < 4 and latin < 8):
        return "ja-jp"
    if hangul >= 2 or (hangul == 1 and cjk < 4 and latin < 8):
        return "ko-kr"
    # Chinese characters carry much more lexical weight per char than Latin letters:
    # "請幫我檢查 TypeScript 的 async/await 錯誤" is Chinese despite more Latin chars.
    if cjk > 0 and cjk * 3 >= latin:
        return "zh-tw"
    return "en-us"


def pick_voice(text: str, lang_hint: str = "") -> str:
    lang = detect_lang(text, lang_hint)
    return VOICE_MAP.get(lang, "en-US-AriaNeural")


_ssl_lock = threading.Lock()
_CACHED_SSL_CTX: ssl.SSLContext | None = None
_SYSTEM_CERTS_LOADED = False


def _get_proxy_url() -> str | None:
    no_proxy = (os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or "").strip().lower()
    if no_proxy == "*":
        return None
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        val = (os.environ.get(key) or "").strip()
        if val:
            if "://" not in val:
                val = "http://" + val
            return val
    return None


def _build_ssl_context() -> ssl.SSLContext:
    """Cached SSLContext with Windows root CAs + certifi CAs (~400 ms saved per call)."""
    global _CACHED_SSL_CTX
    with _ssl_lock:
        if _CACHED_SSL_CTX is not None:
            return _CACHED_SSL_CTX
        ctx = ssl.create_default_context()
        try:
            import certifi

            ctx.load_verify_locations(cafile=certifi.where())
        except Exception:
            pass
        _CACHED_SSL_CTX = ctx
        return ctx


def _ensure_edge_tts_system_certs() -> None:
    """edge-tts >= 7.4 passes a module-level SSL_CTX (certifi-only) directly to
    ws_connect, which overrides connector ssl in aiohttp. Load OS default root
    certs into it as well so corporate/proxy root CAs in Windows trust store work."""
    global _SYSTEM_CERTS_LOADED
    if _SYSTEM_CERTS_LOADED:
        return
    with _ssl_lock:
        if _SYSTEM_CERTS_LOADED:
            return
        try:
            from edge_tts import network as _edge_network

            edge_ctx = getattr(_edge_network, "SSL_CTX", None)
            if isinstance(edge_ctx, ssl.SSLContext):
                edge_ctx.load_default_certs()
        except Exception:
            pass
        _SYSTEM_CERTS_LOADED = True


async def _synth_async(text: str, voice: str, rate: str) -> bytes:
    _ensure_edge_tts_system_certs()
    proxy = _get_proxy_url()
    ssl_ctx = _build_ssl_context()
    async with aiohttp.TCPConnector(ssl=ssl_ctx) as connector:
        comm = edge_tts.Communicate(
            text=text,
            voice=voice,
            rate=rate,
            proxy=proxy,
            connector=connector,
        )
        buf = bytearray()
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                buf.extend(chunk["data"])
        return bytes(buf)


def synthesize_data_url(text: str, lang_hint: str = "", slow: bool = False) -> dict[str, str | bool]:
    cleaned = (text or "").strip()
    if not cleaned:
        return {"ok": False, "error": "沒有可朗讀的文字"}

    voice = pick_voice(cleaned, lang_hint)
    rate = "-25%" if slow else "+0%"
    cache_key = (cleaned, voice, rate)

    with _cache_lock:  # JsApi calls arrive on separate threads
        cached = _AUDIO_CACHE.get(cache_key)
        if cached is not None:
            _AUDIO_CACHE.move_to_end(cache_key)
            return {"ok": True, "dataUrl": cached, "voice": voice}

    try:
        audio_bytes = asyncio.run(_synth_async(cleaned, voice, rate))
        if not audio_bytes:
            return {"ok": False, "error": "語音合成結果為空"}
        b64 = base64.b64encode(audio_bytes).decode("ascii")
        data_url = f"data:audio/mpeg;base64,{b64}"
        if len(data_url) <= _CACHE_MAX_ITEM_CHARS:
            with _cache_lock:
                _AUDIO_CACHE[cache_key] = data_url
                while len(_AUDIO_CACHE) > _CACHE_MAX:
                    _AUDIO_CACHE.popitem(last=False)
        return {"ok": True, "dataUrl": data_url, "voice": voice}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
