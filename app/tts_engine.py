from __future__ import annotations

import asyncio
import base64
import os
import re
import ssl
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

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
_CACHE_MAX_ITEM_BYTES = 300_000  # longer clips are not worth pinning
PARTS_AT_ONCE = 3
_cache_lock = threading.Lock()
_AUDIO_CACHE: OrderedDict[tuple[str, str, str], bytes] = OrderedDict()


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


# How much is made at a time: little at first, so speech starts soon (a voice needs about
# a second for these, and three quarters of a minute for a page of Chinese).
PART_CHARS = (40, 120, 260)
_ASIAN_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
_SAYABLE_RE = re.compile(r"[^\W_]")
# Text without any end is cut at a space, else anywhere.
_LONG_RE = re.compile(r".{1,%d}(?:\s+|$)|.{1,%d}" % (PART_CHARS[-1], PART_CHARS[-1]))
# A sentence with its end, or what is left of the line.
_SENTENCE_RE = re.compile(r".+?(?:[。！？；!?;]+[」』”’)\]]*|[.](?=\s)|$)\s*")


def speech_parts(text: str, lang_hint: str = "") -> list[tuple[str, str]]:
    """`text` as (part, voice), in order. An English voice leaves out every Chinese,
    Japanese or Korean character it meets, so lines with any go to the voice of that
    language (which reads Latin words too) and the other lines to the English one."""
    main = detect_lang(text, lang_hint)
    other = main
    if not lang_hint.strip() and len(_ASIAN_RE.findall(text)) >= 2:
        if main == "en-us":
            main = "ko-kr" if len(_HANGUL_RE.findall(text)) >= 2 else "zh-tw"
        other = "en-us"
    parts: list[tuple[str, str]] = []
    for line in text.splitlines():
        if not _SAYABLE_RE.search(line):
            continue  # a rule or an arrow: a voice makes no sound of it and reports an error
        lang = main if _ASIAN_RE.search(line) else other
        if parts and lang != main and len(_LATIN_RE.findall(line)) < 12:
            lang = parts[-1][1]  # a word or a number on its own: no change of voice
        joint = "\n"
        for sentence in _SENTENCE_RE.findall(line.strip()):
            for piece in _LONG_RE.findall(sentence):
                room = PART_CHARS[min(len(parts), len(PART_CHARS)) - 1] if parts else 0
                if parts and parts[-1][1] == lang and len(parts[-1][0]) + len(piece) <= room:
                    parts[-1] = (parts[-1][0] + joint + piece, lang)
                elif _SAYABLE_RE.search(piece):
                    parts.append((piece, lang))
                joint = ""
    return [(part.strip(), VOICE_MAP.get(lang, "en-US-AriaNeural")) for part, lang in parts]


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


def synthesize_part(text: str, voice: str, rate: str = "+0%") -> bytes:
    """MP3 bytes of one part, b"" when the voice has nothing to say for it. Raises when
    the service cannot be reached."""
    key = (text, voice, rate)
    with _cache_lock:  # JsApi calls arrive on separate threads
        cached = _AUDIO_CACHE.get(key)
        if cached is not None:
            _AUDIO_CACHE.move_to_end(key)
            return cached
    try:
        audio = asyncio.run(_synth_async(text, voice, rate))
    except edge_tts.exceptions.NoAudioReceived:
        audio = b""
    if audio and len(audio) <= _CACHE_MAX_ITEM_BYTES:
        with _cache_lock:
            _AUDIO_CACHE[key] = audio
            while len(_AUDIO_CACHE) > _CACHE_MAX:
                _AUDIO_CACHE.popitem(last=False)
    return audio


def synthesize_data_url(text: str, lang_hint: str = "", slow: bool = False) -> dict[str, str | bool]:
    """The whole text as one clip, for the page. Its parts are made side by side; MP3
    frames of the same format play one after another when joined."""
    parts = speech_parts(text or "", lang_hint)
    if not parts:
        return {"ok": False, "error": "沒有可朗讀的文字"}
    rate = "-25%" if slow else "+0%"
    try:
        if len(parts) == 1:
            made = [synthesize_part(*parts[0], rate)]
        else:
            with ThreadPoolExecutor(max_workers=PARTS_AT_ONCE, thread_name_prefix="Speech") as pool:
                made = list(pool.map(lambda part: synthesize_part(*part, rate), parts))
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    audio = b"".join(made)
    if not audio:
        return {"ok": False, "error": "語音合成結果為空"}
    return {"ok": True, "dataUrl": "data:audio/mpeg;base64," + base64.b64encode(audio).decode("ascii"), "voice": parts[0][1]}
