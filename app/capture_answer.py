"""The answer in the capture panel (screen_capture.py, Alt+Q): what the model says about the
boxed picture, under the actions that asked for it. Its state, its words (selected and
scrolled like the boxed ones) and where its buttons are; what a button does is
screen_capture.py's, and asking the model is app.py's."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from capture_look import Look, TextLayout, round_fill
from selection_tooltip import (
    DT_END_ELLIPSIS,
    DT_LABEL,
    DT_LABEL_CENTER,
    ICON_GLYPHS,
    mix_rgb,
    skeleton_lines,
    skeleton_pulse,
)

Rect = tuple[int, int, int, int]

# What each question's answer is called, and its line when there is none.
NAMES = {"translate": ("譯文", "翻譯失敗"), "explain": ("解釋畫面", "解釋畫面失敗"), "points": ("抓重點", "抓重點失敗")}
# (name, the widest label it has, its icon), left to right at the right end of the header.
BUTTONS = (
    ("an:speak", "朗讀", "speak"), ("an:copy", "已複製", "copy"), ("an:paste", "貼回", "paste"),
    ("an:retry", "", "retry"), ("an:continue", "", "continue"),
)
HINTS = {
    "an:speak": ("朗讀這段結果", ""), "an:copy": ("複製這段結果", ""), "an:paste": ("貼到原本的視窗並關閉", ""),
    "an:retry": ("重新生成", ""), "an:continue": ("在主視窗繼續", ""),
}
# From the hairline over the answer to the one under it, but for its lines of text, in DIPs:
# 5 + header 26 + 4 + the field's own 2 x 8 + 8.
CHROME_DIP = 59.0
LEAST_LINES = 2
MOST_LINES = 14  # more of them scroll
MAX_PX = 24000


@dataclass
class Desk:
    """What the panel needs from the app while it stays open. Called on the UI thread, but for
    `is_engine`, and back at once; answers come through what they were given, on any thread."""

    # (action, picture, show): show(text, original, error, elapsed), elapsed None while it streams.
    answer: Callable[[str, Any, Callable[[str, str, str, float | None], None]], None]
    cancel: Callable[[], None]
    # (text, on_end): on_end(error or None), not called when it was stopped or replaced.
    speak: Callable[[str, Callable[[str | None], None]], None]
    stop_speech: Callable[[], None]
    # Whether the window in front belongs to an engine that is just starting.
    is_engine: Callable[[], bool]


def share_room(extra: int, words: int, answer: int, least: int) -> tuple[int, int]:
    """How `extra` pixels of the panel go to the unfolded words and to the answer, which want
    `words` and `answer` of them. The answer always gets `least`."""
    given = min(answer, max(least, extra - min(words, extra // 2)))
    return max(0, min(words, extra - given)), given


class Answer:
    def __init__(self, action: str, asked_about: str = "") -> None:
        self.action = action
        self.asked_about = asked_about
        self.state = "wait"  # then stream, then done or failed
        self.text = self.error = ""
        self.elapsed: float | None = None
        self.copied = False
        self.since = 0.0  # when it was asked for (the placeholder's pulse)
        self.lines = LEAST_LINES  # the panel has room for: more as they come, never fewer
        self.scroll = 0
        self.selected: tuple[int, int] | None = None
        self.selecting: tuple[int, int, int] | None = None  # as RegionPicker._selecting
        self._clicked: tuple[float, tuple[int, int], int] | None = None
        self._layout: TextLayout | None = None
        self._pages: dict[bool, Any] = {}

    @property
    def running(self) -> bool:
        return self.state in ("wait", "stream")

    @property
    def usable(self) -> bool:
        """There is a whole answer, or all of one that was cut short."""
        return self.state == "done"

    def put(self, text: str, error: str, elapsed: float | None) -> None:
        """What has come so far (`elapsed` None), or the end of it. Text with an error is
        an answer the model did not finish."""
        if not text.startswith(self.text):
            self.clear()
        self.text, self.error, self.elapsed = text, error, elapsed
        self.state = "stream" if elapsed is None else "done" if text else "failed"

    @property
    def words(self) -> str:
        return (self.error or "模型沒有回傳內容") if self.state == "failed" else self.text

    # ---- its words --------------------------------------------------------------------

    def layout(self, look: Look, width: int) -> TextLayout:
        old = self._layout
        if old is None or old.text != self.words or old.width != width or old.line_h != look.measure("字")[1]:
            self.dispose()
            old = self._layout = TextLayout(look, self.words, width)
        return old

    def wants_more(self, look: Look, width: int) -> bool:
        """Make room for the lines there are now, two at a time: a new panel is not made for
        each. True when the panel has to grow."""
        before = self.lines
        if self.state == "wait":
            text_w = look.measure(self.asked_about.replace("\n", " ")[:400])[0]
            count = len(skeleton_lines(float(text_w), float(width)))
        else:
            count = len(self.layout(look, width).lines)
        while self.lines < min(count, MOST_LINES):
            self.lines += 2
        return self.lines > before

    def height(self, look: Look, sc: Callable[[float], int]) -> int:
        return sc(CHROME_DIP) + self.lines * look.measure("字")[1]

    def overflow(self, look: Look, field: Rect, width: int, sc: Callable[[float], int]) -> int:
        return max(0, self.layout(look, width).height - self._shown(look, field, sc)) if self.state != "wait" else 0

    @staticmethod
    def _shown(look: Look, field: Rect, sc: Callable[[float], int]) -> int:
        one = look.measure("字")[1]
        return max(1, (field[3] - field[1] - sc(16) + one // 4) // one) * one  # a pixel may be lost in rounding

    def scroll_to(self, y: int, most: int) -> bool:
        y = max(0, min(most, y))
        changed, self.scroll = y != self.scroll, y
        return changed

    def clear(self) -> bool:
        had, self.selected, self.selecting = self.selected is not None, None, None
        return had

    def chosen(self) -> str:
        """The selected part, else all of it."""
        return self.text[min(self.selected):max(self.selected)] if self.selected else self.text

    def _index(self, p: tuple[int, int]) -> int:
        """`p` from the first line that shows."""
        assert self._layout is not None
        return self._layout.index_at(p[0], p[1] + self.scroll)

    def press(self, p: tuple[int, int], extend: bool, now: float, double_s: float, near: int) -> None:
        """A click among the words: two take a word, three a paragraph, Shift goes on."""
        words = self._layout
        if words is None or not self.text:
            return
        at, last = self._index(p), self._clicked
        again = last is not None and now - last[0] <= double_s and abs(p[0] - last[1][0]) + abs(p[1] - last[1][1]) <= near
        count = last[2] % 3 + 1 if again and last is not None else 1
        self._clicked = (now, p, count)
        if extend and self.selected is not None:
            start = (self.selected[0], self.selected[0])
        else:
            start = words.word_at(at) if count == 2 else words.paragraph_at(at) if count == 3 else (at, at)
        self.selecting = (*start, count)
        self._select(start[0], at if extend else start[1])

    def drag(self, p: tuple[int, int], look: Look, field: Rect, most: int, sc: Callable[[float], int]) -> None:
        """The selection grows by what it started with. Held past an edge it scrolls a line."""
        words, shown = self._layout, self._shown(look, field, sc)
        if words is None or self.selecting is None:
            return
        if p[1] < 0 or p[1] >= shown:
            self.scroll_to(self.scroll + (words.line_h if p[1] > 0 else -words.line_h), most)
        a, b, count = self.selecting
        at = self._index((p[0], max(0, min(shown - 1, p[1]))))
        s, e = words.word_at(at) if count == 2 else words.paragraph_at(at) if count == 3 else (at, at)
        self._select(*((b, s) if s < a else (a, max(b, e))))

    def _select(self, a: int, b: int) -> None:
        self.selected, self.copied = ((a, b) if a != b else None), False

    # ---- drawing ----------------------------------------------------------------------

    def title(self) -> tuple[str, str, str, str]:
        """(its name, the colour of that, what is going on, the colour of that)."""
        name, failed = NAMES[self.action]
        if self.state == "failed":
            return failed, "danger", "", "muted"
        if self.running:
            return name, "text", "思考中" if self.state == "wait" else "回覆中", "muted"
        if self.error:  # it says why itself; the text is all there is
            return name, "text", self.error, "warning"
        return name, "text", f"{self.elapsed:.1f}s", "muted"

    def draw(
        self, g: Any, texts: list[tuple[Any, ...]], look: Look, field: Rect, head: tuple[int, int, int, int],
        width: int, sc: Callable[[float], int], line: float, now: float, pulses: bool,
    ) -> None:
        """The field and its header; the words themselves are copied in by `show`."""
        rgb = look.rgb
        name, ink, state, tone = self.title()
        left, top, right, bottom = head
        name_w = look.measure(name)[0]
        texts.append(("label", name, left, top, right, bottom, rgb[ink], DT_LABEL, None))
        texts.append(("label", state, left + name_w + sc(8), top, right, bottom, rgb[tone], DT_LABEL | DT_END_ELLIPSIS, None))
        round_fill(g, field, sc(7), rgb["elev"], rgb["border"], line)
        x, y, one = field[0] + sc(9), field[1] + sc(8), look.measure("字")[1]
        if self.state == "wait":
            fill = mix_rgb(rgb["elev"], rgb["skeleton"], skeleton_pulse(now - self.since) if pulses else 0.8)
            text_w = look.measure(self.asked_about.replace("\n", " ")[:400])[0]
            for i, part in enumerate(skeleton_lines(float(text_w), float(width))):
                mid = y + i * one + one // 2
                round_fill(g, (x, mid - sc(4), x + int(width * part), mid + sc(4)), sc(4), fill)
            return
        most = self.overflow(look, field, width, sc)
        self.scroll = min(self.scroll, most)
        if most:
            track = field[1] + sc(6), field[3] - sc(6)
            room, shown = track[1] - track[0], self._shown(look, field, sc)
            thumb = max(sc(18), room * shown // (shown + most))
            at = track[0] + (room - thumb) * self.scroll // most
            round_fill(g, (field[2] - sc(12), at, field[2] - sc(8), at + thumb), sc(2), mix_rgb(rgb["border"], rgb["muted"], 0.5))

    def parts(self, look: Look, field: Rect, width: int, sc: Callable[[float], int]) -> list[tuple[Any, int, int, int, int, int, int]]:
        """What of the drawn words goes where: (page, x, y, w, h, from x, from y)."""
        if self.state == "wait" or not self.words:
            return []
        words, shown = self.layout(look, width), self._shown(look, field, sc)
        x, y = field[0] + sc(9), field[1] + sc(8)
        page = self._page(look, False)
        out = [(page, x, y, page.w, min(shown, page.h - self.scroll), 0, self.scroll)]
        if self.selected:
            page = self._page(look, True)
            for l, t, r, b in words.rects(min(self.selected), max(self.selected)):
                t, b = max(t, self.scroll), min(b, self.scroll + shown, page.h)
                if t < b:
                    out.append((page, x + l, y + t - self.scroll, r - l, b - t, l, t))
        return out

    def _page(self, look: Look, selected: bool) -> Any:
        if selected not in self._pages:
            assert self._layout is not None
            rgb = look.rgb
            ground = mix_rgb(rgb["elev"], rgb["accent"], 0.42) if selected else rgb["elev"]
            self._pages[selected] = self._layout.page(look, rgb["text"], ground, MAX_PX)
        return self._pages[selected]

    def dispose(self) -> None:
        for page in self._pages.values():
            page.dispose()
        self._pages, self._layout = {}, None


def lay_out(measure: Callable[[str], tuple[int, int]], sc: Callable[[float], int], right: int, top: int) -> list[tuple[Rect, str]]:
    """The header's buttons, against its right end. Each is as wide as its widest label."""
    out: list[tuple[Rect, str]] = []
    x = right
    for name, label, _icon in reversed(BUTTONS):
        w = sc(9) + sc(12) + sc(5) + measure(label)[0] + sc(9) if label else sc(26)
        out.append(((x - w, top, x, top + sc(26)), name))
        x -= w + sc(2)
    return out[::-1]


def draw_button(
    texts: list[tuple[Any, ...]], name: str, r: Rect, ink: tuple[int, int, int], answer: Answer, speaking: bool,
    measure: Callable[[str], tuple[int, int]], sc: Callable[[float], int],
) -> None:
    label, icon = next((label, icon) for n, label, icon in BUTTONS if n == name)
    if name == "an:copy":
        label, icon = ("已複製", "check") if answer.copied else ("複製", "copy")
    elif name == "an:speak" and speaking:
        label, icon = "停止", "stop"
    glyph = ICON_GLYPHS[icon]
    if not label:
        texts.append(("icon", glyph, *r, ink, DT_LABEL_CENTER, None))
        return
    w = sc(12) + sc(5) + measure(label)[0]
    x = (r[0] + r[2] - w) // 2
    texts.append(("icon", glyph, x, r[1], x + sc(12), r[3], ink, DT_LABEL_CENTER, None))
    texts.append(("label", label, x + sc(17), r[1], r[2], r[3], ink, DT_LABEL, None))
