"""Answers Alt+E gives at once for a selected timestamp, sum or colour code: worked out on
this machine, no model and no network. Pure logic; selection_tooltip.py draws the card. The
page's own tools for them are in ui_src/src/utils/localTools.ts.

Only a selection that is nothing else is taken: a phone number, a date or an issue number
opens the action bar as before."""

from __future__ import annotations

import colorsys
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone, tzinfo
from decimal import Decimal, DivisionByZero, InvalidOperation, localcontext

MAX_CHARS = 200
WEEKDAYS = "一二三四五六日"


@dataclass(frozen=True)
class QuickAnswer:
    title: str
    # (button, what the card shows and 複製 / 貼回 take, the line under it)
    forms: tuple[tuple[str, str, str], ...]
    swatch: tuple[int, int, int] | None = None


def quick_answer(text: str, zone: tzinfo | None = None) -> QuickAnswer | None:
    """`zone`: None for the computer's own."""
    said = text.strip()
    if not said or len(said) > MAX_CHARS or "\n" in said:
        return None
    return _timestamp(said, zone) or _colour(said) or _sum(said)


def _timestamp(said: str, zone: tzinfo | None) -> QuickAnswer | None:
    """Unix seconds or milliseconds from 2001 to 2038."""
    if not re.fullmatch(r"[12]\d{9}(\d{3})?", said, re.ASCII):
        return None
    millis = len(said) == 13
    seconds = int(said) // 1000 if millis else int(said)
    if seconds > 2_147_483_647:
        return None
    utc = datetime.fromtimestamp(seconds, timezone.utc)
    here = utc.astimezone(zone)
    offset = here.strftime("%z")
    offset = f"{offset[:3]}:{offset[3:5]}"
    unit = "毫秒" if millis else "秒"

    def under(at: datetime, where: str) -> str:
        return f"{where}，星期{WEEKDAYS[at.weekday()]}（原文是 Unix {unit}）"

    return QuickAnswer("時間戳記", (
        ("當地時間", here.strftime("%Y-%m-%d %H:%M:%S"), under(here, f"UTC{offset}")),
        ("UTC", utc.strftime("%Y-%m-%d %H:%M:%S"), under(utc, "UTC")),
        ("ISO 8601", here.strftime("%Y-%m-%dT%H:%M:%S") + offset, under(here, f"UTC{offset}")),
    ))


def _colour(said: str) -> QuickAnswer | None:
    alpha = 1.0
    if m := re.fullmatch(r"#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})", said):
        code = m[1]
        if len(code) == 3:
            if code.isdigit():
                return None  # #123 is an issue more often than a colour
            code = "".join(c * 2 for c in code)
        rgb = tuple(int(code[i:i + 2], 16) for i in (0, 2, 4))
        if len(code) == 8:
            byte = int(code[6:], 16)
            alpha = round(byte / 255, 2)
            if round(alpha * 255) != byte:
                alpha = round(byte / 255, 3)
    elif m := re.fullmatch(r"(rgb|hsl)a?\(\s*(\d{1,3})\s*,\s*(\d{1,3})(%?)\s*,\s*(\d{1,3})(%?)"
                           r"(?:\s*,\s*(\d*\.?\d+))?\s*\)", said, re.ASCII | re.IGNORECASE):
        one, two, three = int(m[2]), int(m[3]), int(m[5])
        alpha = min(1.0, float(m[7])) if m[7] else 1.0
        if m[1].lower() == "rgb":
            if m[4] or m[6] or max(one, two, three) > 255:
                return None
            rgb = (one, two, three)
        else:
            if not (m[4] and m[6]) or max(two, three) > 100:
                return None
            r, g, b = colorsys.hls_to_rgb(one % 360 / 360, three / 100, two / 100)
            rgb = tuple(int(c * 255 + 0.5) for c in (r, g, b))
    else:
        return None
    red, green, blue = rgb
    hue, light, sat = colorsys.rgb_to_hls(red / 255, green / 255, blue / 255)
    h, s, l = int(hue * 360 + 0.5) % 360, int(sat * 100 + 0.5), int(light * 100 + 0.5)
    see_through = f", {alpha:g}" if alpha < 1 else ""
    a = "a" if see_through else ""
    forms = {
        "HEX": f"#{red:02X}{green:02X}{blue:02X}" + (f"{int(alpha * 255 + 0.5):02X}" if a else ""),
        "RGB": f"rgb{a}({red}, {green}, {blue}{see_through})",
        "HSL": f"hsl{a}({h}, {s}%, {l}%{see_through})",
    }
    given = "HEX" if said.startswith("#") else said[:3].upper()
    order = [k for k in forms if k != given] + [given]  # first one it was not written in
    return QuickAnswer("顏色", tuple((k, forms[k], f"原文是 {said}") for k in order), (red, green, blue))


_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+", re.ASCII)
_SIGNS = {"×": "*", "✕": "*", "÷": "/", "−": "-", "–": "-"}


def _sum(said: str) -> QuickAnswer | None:
    """Plain arithmetic: + - * / and brackets."""
    plain = unicodedata.normalize("NFKC", said)
    plain = "".join(_SIGNS.get(c, c) for c in plain).strip()
    plain = plain.removesuffix("=").rstrip()
    # 12/29, 2026-12-29, (02) 1234-5678 and 10-20 are not sums: a minus on its own needs its blanks.
    if re.fullmatch(r"[\d.,]+(?:/[\d.,]+)+", plain) or (
        re.fullmatch(r"[\d().\s-]+", plain) and not re.search(r"\d\)?\s+-\s+\(?\d", plain)
    ):
        return None
    tokens: list[str] = []
    at = 0
    while at < len(plain):
        if plain[at].isspace():
            at += 1
            continue
        if m := _NUMBER.match(plain, at):
            if tokens and _NUMBER.fullmatch(tokens[-1]):
                return None  # two numbers side by side
            tokens.append(m[0])
            at = m.end()
        elif plain[at] in "+-*/()":
            tokens.append(plain[at])
            at += 1
        else:
            return None
    numbers = [t for t in tokens if _NUMBER.fullmatch(t)]
    if len(numbers) < 2:
        return None
    try:
        with localcontext() as ctx:
            ctx.prec = 40
            value = _Sum(tokens).value()
            ctx.prec = 12 if value != value.to_integral_value() else 40
            value = +value
    except (ValueError, IndexError, DivisionByZero, InvalidOperation, RecursionError):
        return None
    if abs(value) >= Decimal(10) ** 15:
        return None
    grouped = any("," in t for t in numbers)
    shown = f"{value.normalize():{',' if grouped else ''}f}"
    if shown == "-0":
        shown = "0"
    asked = said.rstrip("=＝ ").strip()
    return QuickAnswer("計算", (
        ("結果", shown, asked),
        ("算式和結果", f"{asked} = {shown}", "算式和結果"),
    ))


class _Sum:
    def __init__(self, tokens: list[str]) -> None:
        self.tokens = tokens
        self.at = 0

    def value(self) -> Decimal:
        out = self._terms()
        if self.at != len(self.tokens):
            raise ValueError("left over")
        return out

    def _peek(self) -> str:
        return self.tokens[self.at] if self.at < len(self.tokens) else ""

    def _take(self) -> str:
        self.at += 1
        return self.tokens[self.at - 1]

    def _terms(self) -> Decimal:
        out = self._factors()
        while self._peek() in ("+", "-"):
            out = out + self._factors() if self._take() == "+" else out - self._factors()
        return out

    def _factors(self) -> Decimal:
        out = self._one()
        while self._peek() in ("*", "/"):
            out = out * self._one() if self._take() == "*" else out / self._one()
        return out

    def _one(self) -> Decimal:
        token = self._take()
        if token in "+-":
            return self._one() if token == "+" else -self._one()
        if token == "(":
            out = self._terms()
            if self._take() != ")":
                raise ValueError("bracket")
            return out
        return Decimal(token.replace(",", ""))
