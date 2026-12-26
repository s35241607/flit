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
from dataclasses import dataclass, field

# What the 翻譯 preset's System Prompt and the toolbar both ask for.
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

WORD_SYSTEM_PROMPT = "你是精簡的雙語字典，只依指定的標記格式輸出，不加任何前言或格式外的文字。"

MAX_CHARS = 40
MAX_WORDS = 4
MAX_CJK = 10

_TAGS = "WORD|MEAN|EX|SYN|ANT|FORM|USE|ITEM"
_LINE = re.compile(
    rf"^[ \t]*\[(?P<tag>{_TAGS})(?:\s+lang=[\"']?(?P<lang>[\w-]+)[\"']?)?\]"
    r"(?P<text>.*?)\[/(?P=tag)\][ \t]*(?:[—–:-]+[ \t]*(?P<note>.*))?$",
    re.IGNORECASE | re.MULTILINE,
)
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


def word_prompt(text: str) -> str:
    return (
        "請查下列文字，結果會排成字典卡片。嚴格依照標記格式，每個標記一行，標記外不寫任何字；"
        "沒有把握或不適用的行整行省略，不要硬湊。\n"
        "1. 若是非中文的單字或短片語（日文漢字詞也算），輸出：\n"
        f"{WORD_FORMAT}\n"
        "2. 若是中文的詞，列出 2～3 個最常用的英文譯詞，每行一項：\n"
        f"{ITEM_FORMAT}\n"
        "3. 若其實是句子，只輸出 [MAIN]譯文[/MAIN]：中文翻成自然的英文，其他語言翻成繁體中文（台灣用語）。\n"
        "語言代碼用 en-US、zh-TW、ja-JP、ko-KR 這類；中文一律用台灣用語。\n\n"
        f"[要查的文字]\n{text}"
    )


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
