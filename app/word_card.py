"""A translated word as a dictionary entry: what the model is asked for, and its answer
read into fields (pure logic; the toolbar draws them, the page has its own reader of the
same tags in utils/translationParser.ts).

One tag a line, so an answer still streaming is read the same way: a line counts once its
closing tag is there, and the entry only ever grows.

    [WORD lang=en-US]arrogant[/WORD] — /ˈærəɡənt/
    [MEAN]傲慢的、自大的[/MEAN] — 形容詞
    [EX]He was too arrogant to listen.[/EX] — 他太傲慢，聽不進別人的話。
    [SYN]haughty、conceited[/SYN]
    [ANT]humble、modest[/ANT]
    [FORM]arrogance（名詞）、arrogantly（副詞）[/FORM]
    [USE]語氣負面；想說有自信用 confident。[/USE]

A Chinese word gets two or three [ITEM] lines instead: the words to choose from.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field, replace
from typing import Any

from inline_text import clean_result

# What the 翻譯 preset's System Prompt asks for; the toolbar shows an example instead.
WORD_FORMAT = (
    "[WORD lang=語言代碼]原文單字（原形）[/WORD] — 音標（英文用 IPA，日文用假名）\n"
    "[MEAN]繁體中文意思，只放近義的，用、隔開，最多 3 個[/MEAN] — 詞性（不同的意思分行，最常用的放第一行，最多 3 行）\n"
    "[EX]原文語言的例句[/EX] — 例句的繁體中文翻譯（1 句）\n"
    "[SYN]同義詞，用、隔開，最多 4 個[/SYN]\n"
    "[ANT]反義詞，用、隔開，最多 4 個[/ANT]\n"
    "[FORM]詞形變化，如 arrogance（名詞）、arrogantly（副詞），最多 4 個[/FORM]\n"
    "[USE]一句用法或語氣提醒[/USE]"
)
ITEM_FORMAT = "[ITEM lang=語言代碼]純譯詞（不含詞性）[/ITEM] — 詞性，與其他譯詞的差別"

# A word is asked for twice. First its translation alone: a prompt this short is answered
# in 0.6-1.0 s, mostly. A dictionary entry makes the model think for 1-4 s before its
# first word (measured; no wording and no setting stopped it), so its rows come later,
# into the card that already shows the translation.
QUICK_SYSTEM = "你是翻譯。只輸出譯詞。"
DETAIL_SYSTEM = (
    "你是雙語字典。照範例的格式直接輸出這個詞的條目，每個標記一行，標記外不寫任何字；"
    "沒有把握或不適用的行省略。中文一律用台灣用語。不要思考、不要推敲，立刻從第一行開始輸出。"
)
_WORD_EXAMPLE = """deadlock
[WORD lang=en-US]deadlock[/WORD] — /ˈdɛdlɑk/
[MEAN]僵局、僵持[/MEAN] — 名詞
[MEAN]使陷入僵局[/MEAN] — 動詞
[EX]The talks ended in deadlock.[/EX] — 談判陷入僵局。
[SYN]stalemate、impasse[/SYN]
[ANT]breakthrough、agreement[/ANT]
[FORM]deadlocked（形容詞）[/FORM]
[USE]程式中指互相等待而卡住的「死鎖」。[/USE]"""
# What the 翻譯 preset's System Prompt ends with. Seeing one entry, the model starts writing
# instead of thinking first: of ten first lookups of a conversation 3 were thought about
# (7 without it), and half of the entries were whole within 1.8 s (3.8 s without).
WORD_EXAMPLE_TURN = "例如使用者傳來「{}」，直接回覆：\n{}".format(*_WORD_EXAMPLE.split("\n", 1))
_ITEM_EXAMPLE = """謙虛
[ITEM lang=en-US]modest[/ITEM] — 形容詞，最常用，不誇耀自己
[ITEM lang=en-US]humble[/ITEM] — 形容詞，更謙卑，也可指出身低微"""

MAX_CHARS = 40
MAX_WORDS = 4
MAX_CJK = 10

_TAGS = "WORD|MEAN|EX|SYN|ANT|FORM|USE|ITEM"
_LINE = re.compile(
    rf"^[ \t]*\[(?P<tag>{_TAGS})(?:\s+lang=[\"']?(?P<lang>[\w-]+)[\"']?)?\]"
    r"(?P<text>.*?)\[/(?P=tag)\][ \t]*(?:[—–:-]+[ \t]*(?P<note>.*))?$",
    re.IGNORECASE | re.MULTILINE,
)
_HAS_TERM = re.compile(r"\[/(?:MEAN|ITEM|MAIN)\]", re.IGNORECASE)
_LIST = re.compile(r"[、,，;；]")
_ASIDE = re.compile(r"[（(][^）)]*[）)]")
_FORM_NOTE = re.compile(r"^(.*?)\s*[（(]([^）)]*)[）)]$")
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_NOT_A_WORD = re.compile(r"[\n\r\t/\\@_=<>{}()\[\]|#$%^*+~`\"“”。！？!?；;：:，,、]|\d{3}")


def looks_like_word(text: str) -> bool:
    """A word or a short phrase, not a sentence, a path or a number. Generous: the prompt
    tells the model to translate it plainly when it is a sentence after all."""
    t = (text or "").strip().rstrip(".,，。!！?？;；:：")
    if not t or len(t) > MAX_CHARS or _NOT_A_WORD.search(t) or not re.search(r"[^\W\d_]", t):
        return False
    return len(_CJK.findall(t)) <= MAX_CJK and len(t.split()) <= MAX_WORDS


def is_chinese(text: str) -> bool:
    """Chinese characters only (a Japanese word without kana counts too)."""
    return not re.search(r"[^\W\d_\u3400-\u9fff]", text)


def quick_prompt(text: str) -> str:
    into = "英文" if is_chinese(text) else "繁體中文（台灣用語）"
    return f"把下面的詞翻成{into}，只輸出一個最常用的譯詞；若它其實是句子，就輸出整句譯文：\n{text}"


def detail_prompt(text: str) -> str:
    if is_chinese(text):
        ask = "列出 2～3 個最常用的英文譯詞，最常用的放第一個。"
        example = _ITEM_EXAMPLE
    else:
        ask = "音標欄：英文用 IPA，日文用假名。最常用的意思放第一個；同義、反義、詞形各最多 4 個；詞性最多三個字。"
        example = _WORD_EXAMPLE
    return f"範例：\n{example}\n\n{ask}若它其實是句子，只輸出 [NONE]。\n\n{text}"


@dataclass
class WordCard:
    word: str = ""
    lang: str = ""
    sound: str = ""
    means: list[tuple[str, str]] = field(default_factory=list)  # (meaning, part of speech)
    examples: list[tuple[str, str]] = field(default_factory=list)  # (sentence, translation)
    synonyms: list[str] = field(default_factory=list)
    antonyms: list[str] = field(default_factory=list)
    forms: list[tuple[str, str]] = field(default_factory=list)  # (word, what it is)
    usage: str = ""
    items: list[tuple[str, str, str]] = field(default_factory=list)  # (word, note, lang)

    @property
    def paste_text(self) -> str:
        """What 複製 and 貼回 take: one translation, never the whole card."""
        if self.items:
            return self.items[0][0]
        first = self.means[0][0] if self.means else ""
        return _LIST.split(_ASIDE.sub("", first))[0].strip() or first

    @property
    def spoken(self) -> tuple[str, str]:
        """(text, language) of 朗讀: the foreign word, or each of those to choose from."""
        if self.items:
            return ", ".join(w for w, _n, _l in self.items), self.items[0][2]
        return self.word, self.lang

    def plain(self) -> str:
        """The card as ordinary text, for a follow-up question in the main window."""
        if self.items:
            return "\n".join(f"{w} — {n}" if n else w for w, n, _ in self.items)
        out = [f"{self.word} {self.sound}".strip()]
        out += [f"{pos}：{m}" if pos else m for m, pos in self.means]
        out += [f"例句：{s}" + (f"（{t}）" if t else "") for s, t in self.examples]
        for name, words in (("同義", self.synonyms), ("反義", self.antonyms),
                            ("詞形", [f"{w}（{n}）" if n else w for w, n in self.forms])):
            if words:
                out.append(f"{name}：{'、'.join(words)}")
        if self.usage:
            out.append(f"用法：{self.usage}")
        return "\n".join(out)


class WordMemory:
    """Dictionary entries the 翻譯 preset has answered since Flit started, so a word asked
    again is there at once. In memory only. `ask` notes a word on its way, `translated` and
    `observe` what comes for it, `known` is (reply, the translation shown before it)."""

    MAX_WORDS = 300

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._known: dict[tuple[str, str], tuple[str, dict[str, str] | None]] = {}
        self._asked: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _key(model: str, text: str) -> tuple[str, str]:
        return model, text.strip()  # polish is not Polish

    def known(self, model: str, text: str) -> tuple[str, dict[str, str] | None] | None:
        with self._lock:
            return self._known.get(self._key(model, text))

    def forget(self, text: str) -> None:
        """The user asks for another answer (重新生成), from whichever model."""
        with self._lock:
            for key in [k for k in self._known if k[1] == text.strip()]:
                del self._known[key]

    def ask(self, message_id: str, model: str, text: str) -> None:
        with self._lock:
            while len(self._asked) >= 20:  # stopped turns end without an event
                del self._asked[next(iter(self._asked))]
            self._asked[message_id] = {"key": self._key(model, text), "text": "", "quick": None}

    def translated(self, message_id: str, quick: dict[str, str]) -> None:
        """The quick translation reached the page; the page drops one that comes after the
        reply's own (App.vue, `word`), so it is not kept either."""
        with self._lock:
            asked = self._asked.get(message_id)
            if asked is not None and not _HAS_TERM.search(asked["text"]):
                asked["quick"] = quick

    def observe(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind not in ("delta", "done", "error"):
            return
        with self._lock:
            message_id = str(event.get("messageId") or "")
            asked = self._asked.get(message_id)
            if asked is None:
                return
            if kind == "delta":
                asked["text"] += str(event.get("text") or "")
                return
            del self._asked[message_id]
            answer = str(event.get("text") or "")
            if kind == "error" or event.get("incomplete") or parse_word(answer) is None:
                return  # a sentence after all, an answer to something else, or half an entry
            while len(self._known) >= self.MAX_WORDS:
                del self._known[next(iter(self._known))]
            self._known[asked["key"]] = (answer, asked["quick"])


def quick_card(text: str, answer: str) -> WordCard | None:
    """The card of a translation alone: what is shown until the entry comes."""
    term = clean_result(answer).split("\n")[0].strip().rstrip("。.")
    head, arrow, after = term.partition("→")  # "取り消す → 撤銷"
    if arrow and head.strip().lower() == text.strip().lower() and after.strip():
        term = after.strip()
    if not term:
        return None
    if is_chinese(text):
        return WordCard(items=[(term, "", "en-US")])
    return WordCard(word=text.strip(), means=[(term, "")])


def with_term(card: WordCard | None, quick: WordCard) -> WordCard:
    """An entry as far as it has arrived, in the card that shows `quick` already: its
    translation stays first, so what the user is reading (and copies) does not change."""
    if card is None:
        return quick
    term = quick.paste_text
    if quick.items:
        same = [i for i in card.items if i[0].lower() == term.lower()]
        rest = [i for i in card.items if i[0].lower() != term.lower()]
        return replace(card, word="", items=[*(same or quick.items), *rest]) if card.items else quick
    if not card.word:
        return quick
    if not card.means:
        return replace(card, means=quick.means)
    if term.lower() == card.word.lower():
        return card  # the quick answer only repeated the word: the entry knows better
    # The meaning the translation belongs to comes first, and begins with it: 傲慢 and
    # 傲慢的 are the same word.
    def same(word: str) -> bool:
        return re.sub(r"[（(].*", "", word).strip().rstrip("的地") == term.rstrip("的地")

    rows = [([w.strip() for w in _LIST.split(m) if w.strip()], pos) for m, pos in card.means]
    at = next((i for i, (words, _pos) in enumerate(rows) if any(map(same, words))), 0)
    words, pos = rows[at]
    first = "、".join([term, *(w for w in words if not same(w))])
    return replace(card, means=[(first, pos), *(m for i, m in enumerate(card.means) if i != at)])


def _words(text: str) -> list[str]:
    seen: list[str] = []
    for part in _LIST.split(text):
        part = part.strip()
        if part and part not in seen:
            seen.append(part)
    return seen[:4]


def _form(text: str) -> tuple[str, str]:
    m = _FORM_NOTE.match(text)
    return (m.group(1).strip(), m.group(2).strip()) if m else (text, "")


def parse_word(raw: str) -> WordCard | None:
    """The entry in an answer, as far as it has arrived; None when it is no word card."""
    card = WordCard()
    for m in _LINE.finditer((raw or "").replace("\r\n", "\n")):
        tag, text, note = m["tag"].upper(), m["text"].strip(), (m["note"] or "").strip()
        if not re.search(r"\w", text) or text in ("無", "None", "N/A"):
            continue
        if tag == "WORD" and not card.word:
            card.word, card.lang, card.sound = text, m["lang"] or "", note
        elif tag == "MEAN" and len(card.means) < 3:
            card.means.append((text, note))
        elif tag == "EX" and len(card.examples) < 2:
            card.examples.append((text, note))
        elif tag == "SYN":
            card.synonyms = card.synonyms or _words(text)
        elif tag == "ANT":
            card.antonyms = card.antonyms or _words(text)
        elif tag == "FORM":
            card.forms = card.forms or [_form(w) for w in _words(text)]
        elif tag == "USE":
            card.usage = card.usage or text
        elif tag == "ITEM" and len(card.items) < 4:
            card.items.append((text, note, m["lang"] or ""))
    if card.word:
        card.items = []
        return card
    return card if card.items else None
