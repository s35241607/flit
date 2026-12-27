from __future__ import annotations

import json
import random
import threading
import time

import pytest

import history


def _rec(conv: str, user: str, assistant: str, ts: int | None = None, **extra: object) -> dict:
    return {"conv": conv, "preset": "casual", "presetName": "閒聊", "user": user, "assistant": assistant, "ts": ts, **extra}


def test_append_search_and_open() -> None:
    now = int(time.time() * 1000)
    assert history.append(_rec("a", "Hello world", "你好世界", now - 1000))
    assert history.append(_rec("a", "second", "**第二**", now))
    assert history.append(_rec("b", "other", "別的", now - 5000))

    rows = history.search("")
    assert [r["conv"] for r in rows] == ["a", "b"]  # newest conversation first, one row each
    assert rows[0]["snippet"] == "第二"  # markdown stripped

    assert [r["conv"] for r in history.search("WORLD")] == ["a"]  # case-insensitive
    assert [t["user"] for t in history.get_conversation("a")] == ["Hello world", "second"]


def test_empty_answers_and_missing_conv_are_not_saved() -> None:
    assert not history.append(_rec("a", "q", "   "))
    assert not history.append(_rec("", "q", "answer"))
    assert history.search("") == []


def test_attachments_are_names_only_and_fields_are_clipped() -> None:
    history.append(_rec("a", "x" * 200_000, "y", attachments=["a.png", {"data": "zzz"}]))
    turn = history.get_conversation("a")[0]
    assert len(turn["user"]) == history.MAX_FIELD_CHARS
    assert all(isinstance(a, str) for a in turn["attachments"])


def test_tool_calls_are_kept_cleaned() -> None:
    tools = [
        {"kind": "command", "tool": "PowerShell", "summary": "npm test", "status": "done"},
        {"kind": "<script>", "tool": "Write", "summary": "x" * 500, "status": "weird"},
        "not a record",
    ]
    history.append(_rec("a", "q", "ok", tools=tools))
    history.append(_rec("a", "q2", "ok2", tools=[]))
    first, second = history.get_conversation("a")
    assert first["tools"][0] == tools[0]
    assert first["tools"][1]["kind"] == "other" and first["tools"][1]["status"] == "done"
    assert len(first["tools"][1]["summary"]) == 200 and len(first["tools"]) == 2
    assert "tools" not in second


def test_torn_line_does_not_hide_other_records() -> None:
    history.append(_rec("a", "q", "ok"))
    path = next(history.history_dir().glob("*.jsonl"))
    with path.open("a", encoding="utf-8") as fh:
        fh.write('{"conv": "b", "assist')
    assert [r["conv"] for r in history.search("")] == ["a"]


def test_purge_and_delete() -> None:
    now = int(time.time() * 1000)
    history.append(_rec("old", "q", "a", now - 40 * 86_400_000))
    history.append(_rec("new", "q", "a", now))
    assert history.purge_older_than(0) == 0  # 0 keeps everything
    assert history.purge_older_than(30) == 1
    assert [r["conv"] for r in history.search("")] == ["new"]
    assert history.delete("all") == 1
    assert list(history.history_dir().glob("*.jsonl")) == []


def test_size_cap_drops_oldest_turns_first() -> None:
    now = int(time.time() * 1000)
    big = "x" * 5_000
    for i in range(40):  # ~200 KB, spread over two months
        history.append(_rec(f"c{i}", f"q{i}", big, now - (40 - i) * 86_400_000))
    total = sum(p.stat().st_size for p in history.history_dir().glob("*.jsonl"))
    removed = history.enforce_size_cap(max_bytes=total // 2, trim_to=total // 4)
    assert removed > 0
    left = sum(p.stat().st_size for p in history.history_dir().glob("*.jsonl"))
    assert left <= total // 4
    convs = {r["conv"] for r in history.search("", 200)}
    assert "c39" in convs and "c0" not in convs  # newest kept, oldest gone


def test_maintenance_is_throttled(monkeypatch) -> None:
    calls: list[int] = []
    monkeypatch.setattr(history, "purge_older_than", lambda d: calls.append(d) or 0)
    monkeypatch.setattr(history, "enforce_size_cap", lambda *a, **k: 0)
    monkeypatch.setattr(history, "_last_maintenance", 0.0)
    history.maintain(30)
    history.maintain(30)  # within the interval: skipped
    history.maintain(30, force=True)
    assert calls == [30, 30]


def _ts(year: int, month: int, day: int = 15) -> int:
    from datetime import datetime

    return int(datetime(year, month, day, 12).timestamp() * 1000)


def test_query_with_quotes_and_backslashes_still_matches() -> None:
    history.append(_rec("q", 'say "hi"', r"C:\Users\x"))
    assert [r["conv"] for r in history.search('"hi"')] == ["q"]
    assert [r["conv"] for r in history.search("c:\\users")] == ["q"]


def test_multiline_and_markdown_hits_are_found() -> None:
    history.append(_rec("m", "line one\nline two", "a"))
    assert [r["conv"] for r in history.search("one\nline")] == ["m"]
    assert [r["conv"] for r in history.search("line two")] == ["m"]


def test_continued_conversation_spans_months() -> None:
    history.append(_rec("c", "old q", "old a", _ts(2025, 1)))
    history.append(_rec("other", "x", "y", _ts(2025, 2)))
    history.append(_rec("c", "new q", "new a", _ts(2025, 3)))
    assert [t["user"] for t in history.get_conversation("c")] == ["old q", "new q"]
    rows = history.search("")
    assert [r["conv"] for r in rows] == ["c", "other"]
    assert rows[0]["ts"] == _ts(2025, 3)


def test_limit_stops_early_without_changing_order() -> None:
    for i in range(6):
        history.append(_rec(f"c{i}", f"q{i}", f"a{i}", _ts(2025, i + 1)))
    assert [r["conv"] for r in history.search("", limit=3)] == ["c5", "c4", "c3"]
    assert [r["conv"] for r in history.search("q", limit=2)] == ["c5", "c4"]
    assert [r["conv"] for r in history.search("")] == [f"c{i}" for i in range(5, -1, -1)]


def _old_search(query: str = "", limit: int = 50) -> list[dict]:
    """history.search as it was before the faster scan, to check identical results."""
    unsafe = set('"\\\u03a3\u03c3\u03c2') | {chr(c) for c in range(0x20)}
    q = (query or "").strip().lower()
    limit = max(1, min(int(limit or 50), 200))
    prefilter = bool(q) and not (set(q) & unsafe)
    best: dict[str, dict] = {}
    first_user: dict[str, tuple[int, str]] = {}
    all_files = sorted(history.history_dir().glob("*.jsonl"), reverse=True)
    for path in all_files:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                rec = history._parse(line)
                if rec is None:
                    continue
                c = rec["conv"]
                ts = int(rec.get("ts") or 0)
                cur = first_user.get(c)
                if cur is None or ts < cur[0]:
                    first_user[c] = (ts, str(rec.get("user") or ""))
    for path in all_files:
        with path.open(encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()[::-1]
        for line in lines:
            if prefilter and q not in line.lower():
                continue
            rec = history._parse(line)
            if rec is None:
                continue
            user = str(rec.get("user") or "")
            assistant = str(rec.get("assistant") or "")
            if q and q not in user.lower() and q not in assistant.lower() and q not in str(rec.get("presetName") or "").lower():
                continue
            prev = best.get(rec["conv"])
            if prev is None or int(rec.get("ts") or 0) > int(prev.get("ts") or 0):
                best[rec["conv"]] = rec
        if len(best) >= limit:
            break
    rows = []
    for rec in sorted(best.values(), key=lambda r: int(r.get("ts") or 0), reverse=True)[:limit]:
        user = str(rec.get("user") or "")
        title_src = first_user[rec["conv"]][1] if rec["conv"] in first_user else user
        hit_in_user = bool(q) and q in user.lower()
        rows.append(
            {
                "conv": rec["conv"],
                "preset": rec.get("preset", ""),
                "presetName": rec.get("presetName", ""),
                "model": rec.get("model", ""),
                "ts": rec.get("ts", 0),
                "title": history._snippet(title_src, "")[:80] or "（附件）",
                "snippet": history._snippet(user if hit_in_user else str(rec.get("assistant") or ""), q),
            }
        )
    return rows


_TEXTS = [
    "Hello world",
    'say "hi" to C:\\Users\\x',
    "line one\nline two",
    "tab\there",
    "ctrl\x01char",
    "\u0130stanbul",  # lowercases to i + U+0307 + stanbul
    "\u212aelvin scale",  # KELVIN SIGN lowercases to an ASCII k
    "ΟΔΟΣ and σοφία",
    "x\tΣ",  # final sigma in the field, but "\\t" puts a cased t before it in the line
    "café au lait",
    "CAFÉ NOIR",
    "設定 Windows 的方法",
    "**粗體** `code` [link](http://x)",
    "[MAIN]翻譯[/MAIN]",
    "Zzqx",
    "",
]
_QUERIES = [
    "", "hello", "WORLD", "設定", "windows 設定", "設定 windows", "zzqx", "nothing-matches",
    '"', '"hi"', "\\", "c:\\users", "one\nline", "\t", "\x01", "i", "k", "kelvin", "\u212a",
    "istanbul", "\u0130stanbul".lower(), "i\u0307", "café", "CAFÉ", "é", "σ", "ς", "Σ", "οδος", "x\tσ",
    "閒聊", "翻譯", "translate", "**", "link", "main", "x", "  Hello  ",
]


def _fill_varied_history() -> None:
    # Three months, append order not always ts order, every text in user, answer and preset name.
    n = 0
    for month in (1, 2, 3):
        for i in range(40):
            user = _TEXTS[(i + month) % len(_TEXTS)]
            assistant = _TEXTS[(i * 3 + 1) % len(_TEXTS)] or "ok"
            day = 1 + (i * 7) % 27
            history.append(
                _rec(f"c{(i * 5 + month) % 17}", user, assistant, _ts(2025, month, day), presetName=["閒聊", "Translate Σ", "翻譯"][i % 3])
            )
            n += 1
    newest = history.history_dir() / "2025-03.jsonl"
    with newest.open("a", encoding="utf-8") as fh:
        fh.write("\n\n")  # blank lines
    history.append(_rec("late", "after the blanks", "Hello again", _ts(2025, 3, 28)))
    with newest.open("a", encoding="utf-8") as fh:
        fh.write('{"conv": "torn", "user": "Hello')  # torn last line


@pytest.mark.parametrize("limit", [50, 3])
def test_search_results_match_the_old_scan(limit: int) -> None:
    _fill_varied_history()
    for query in _QUERIES:
        assert history.search(query, limit) == _old_search(query, limit), repr(query)


def test_search_matching_nonmatching_quote_and_empty() -> None:
    _fill_varied_history()
    assert history.search("hello") and history.search("hello") == _old_search("hello")
    assert history.search("nothing-matches") == [] == _old_search("nothing-matches")
    assert history.search('"hi"') and history.search('"hi"') == _old_search('"hi"')
    assert history.search("kelvin") and history.search("kelvin") == _old_search("kelvin")
    assert history.search("") == _old_search("") != []


def test_byte_prefilter_unicode_assumptions() -> None:
    """The raw-bytes month test relies on how str.lower() maps characters in this
    Python's Unicode version: check it over every code point."""
    ascii_from: dict[str, set[str]] = {}
    for cp in range(0x110000):
        ch = chr(cp)
        low = ch.lower()
        if low == ch:
            continue
        for c in low:
            if c < "\x80":
                if cp >= 0x80:
                    ascii_from.setdefault(c, set()).add(ch)
            else:
                assert not history._caseless(c), (hex(cp), hex(ord(c)))
    expected: dict[str, set[str]] = {}
    for c, seq in history._ASCII_FROM_NON_ASCII:
        expected.setdefault(c, set()).add(seq.decode("utf-8"))
    assert ascii_from == expected


@pytest.mark.parametrize("query", ["needle", "", "no such words"])
def test_newer_search_stops_an_older_one(monkeypatch: pytest.MonkeyPatch, query: str) -> None:
    for month in (1, 2, 3):
        history.append(_rec(f"c{month}", "a needle here", "a", _ts(2025, month)))
    real = history._read_bytes
    read: list[str] = []

    def newer_search_starts_meanwhile(path):
        read.append(path.stem)
        if len(read) == 1:
            history._next_search()  # what search() does before it waits for _lock
        return real(path)

    monkeypatch.setattr(history, "_read_bytes", newer_search_starts_meanwhile)
    assert history.search(query) == []
    assert read == ["2025-03"]  # older months are never read
    monkeypatch.setattr(history, "_read_bytes", real)
    assert history.search(query) == _old_search(query)


def test_superseded_search_stops_inside_a_long_month(monkeypatch: pytest.MonkeyPatch) -> None:
    n = 5000
    path = history.history_dir() / "2025-01.jsonl"
    with path.open("w", encoding="utf-8") as fh:
        for i in range(n):
            rec = {"conv": f"c{i}", "preset": "p", "presetName": "P", "model": "m", "ts": _ts(2025, 1) + i, "user": "same words", "assistant": "a", "attachments": []}
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    parsed = 0
    real = history._parse

    def counting(line):
        nonlocal parsed
        parsed += 1
        if parsed == 1:
            history._next_search()
        return real(line)

    monkeypatch.setattr(history, "_parse", counting)
    assert history.search("same") == []
    assert parsed <= history._CHECK_EVERY + 1 < n


def _wait_for(cond) -> None:
    deadline = time.monotonic() + 5
    while not cond():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.001)


def test_queued_searches_only_the_newest_scans() -> None:
    history.append(_rec("a", "Hello world", "x"))
    results: dict[str, list] = {}
    start = history._search_gen

    def run(name: str) -> None:
        results[name] = history.search("hello")

    with history._lock:  # a scan in progress: both searches queue behind it
        older = threading.Thread(target=run, args=("older",))
        older.start()
        _wait_for(lambda: history._search_gen == start + 1)
        newer = threading.Thread(target=run, args=("newer",))
        newer.start()
        _wait_for(lambda: history._search_gen == start + 2)
    older.join(5)
    newer.join(5)
    assert results["older"] == []
    assert [r["conv"] for r in results["newer"]] == ["a"]


def _b36(n: int) -> str:
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    while n:
        n, r = divmod(n, 36)
        out = digits[r] + out
    return out or "0"


def _conv_id(ts: int) -> str:
    """Like App.vue newConversationId: Date.now() in base 36, "-", random."""
    return f"{_b36(ts)}-k3j9xq"


def test_oldest_month_comes_from_the_id() -> None:
    assert history._oldest_month(_conv_id(_ts(2025, 3, 10))) == "2025-02"
    assert history._oldest_month(_conv_id(_ts(2025, 1, 10))) == "2024-12"
    for conv in ("untimed", "legacy-id", "zzzzzzzzzz-x", "ABC-x", "-x", "1_0-x", " k-x"):
        assert history._oldest_month(conv) is None, conv


def test_get_conversation_spans_two_months_with_a_timed_id() -> None:
    conv = _conv_id(_ts(2025, 1, 28))
    history.append(_rec(conv, "jan q", "a", _ts(2025, 1, 28)))
    history.append(_rec("other", "x", "y", _ts(2025, 2, 1)))
    history.append(_rec(conv, "feb q", "b", _ts(2025, 2, 2)))
    assert [t["user"] for t in history.get_conversation(conv)] == ["jan q", "feb q"]


def test_get_conversation_skips_months_before_its_id(monkeypatch: pytest.MonkeyPatch) -> None:
    timed = _conv_id(_ts(2025, 3, 10))
    untimed = ["untimed", "legacy-id", "zzzzzzzzzz-x"]
    for month in (1, 2, 3, 4):
        # A January turn of `timed` cannot really exist; here it shows January is not read.
        for conv in [timed, *untimed]:
            history.append(_rec(conv, f"q{month}", "a", _ts(2025, month)))
    real = history._read_bytes
    read: list[str] = []
    monkeypatch.setattr(history, "_read_bytes", lambda p: read.append(p.stem) or real(p))

    assert [t["user"] for t in history.get_conversation(timed)] == ["q2", "q3", "q4"]  # February: margin
    assert read == ["2025-04", "2025-03", "2025-02"]
    for conv in untimed:
        read.clear()
        assert [t["user"] for t in history.get_conversation(conv)] == ["q1", "q2", "q3", "q4"], conv
        assert read == ["2025-04", "2025-03", "2025-02", "2025-01"]


def test_resume_list_neither_stops_nor_is_stopped_by_a_search(monkeypatch) -> None:
    """The "resume" card's listing (supersede=False) runs beside panel searches: a
    search started during it does not empty it, and it does not empty that search."""
    history.append({"conv": "c1", "preset": "p", "presetName": "P", "user": "hello", "assistant": "a", "ts": 1})
    real_read = history._read_bytes
    started: list[list] = []

    def read_and_search(path):
        if not started:
            # What a panel search does first, before it waits for the lock this
            # listing holds: a superseding search would now give up.
            started.append(history._next_search())
        return real_read(path)

    monkeypatch.setattr(history, "_read_bytes", read_and_search)
    rows = history.search("", 50, supersede=False)
    assert [r["conv"] for r in rows] == ["c1"]
    gen = history._search_gen
    monkeypatch.setattr(history, "_read_bytes", real_read)
    history.search("", 50, supersede=False)
    assert history._search_gen == gen  # and it did not supersede anything itself


def _month_ms(year: int, month: int, day: int = 10) -> int:
    from datetime import datetime

    return int(datetime(year, month, day, 12).timestamp() * 1000)


def test_turns_saved_in_the_same_millisecond_keep_their_order() -> None:
    now = int(time.time() * 1000)
    for i in range(4):
        history.append(_rec("a", f"q{i}", f"a{i}", now))
    assert [t["user"] for t in history.get_conversation("a")] == ["q0", "q1", "q2", "q3"]


def test_rows_are_titled_by_the_first_question() -> None:
    history.append(_rec("a", "**第一題** 怎麼開始", "答一", _month_ms(2026, 3)))
    history.append(_rec("a", "後續問題", "答二 含有 needle", _month_ms(2026, 5)))
    history.append(_rec("b", "", "只有附件的回答", _month_ms(2026, 4)))
    history.append(_rec("b", "第二輪", "b 的 needle", _month_ms(2026, 4) + 1))

    recent = {r["conv"]: r for r in history.search("")}
    assert recent["a"]["title"] == "第一題 怎麼開始" and recent["a"]["snippet"] == "答二 含有 needle"
    assert recent["b"]["title"] == "（附件）"  # its first turn had no text

    # The first question does not match the query, and for "a" sits in an older month.
    hits = {r["conv"]: r for r in history.search("needle")}
    assert hits["a"]["title"] == "第一題 怎麼開始" and "needle" in hits["a"]["snippet"]
    assert hits["b"]["title"] == "（附件）"

    # The list stopped at the newest month; the title still comes from the oldest.
    assert history.search("", limit=1)[0]["title"] == "第一題 怎麼開始"


def test_the_recent_list_reads_an_unchanged_month_once(monkeypatch: pytest.MonkeyPatch) -> None:
    history._month_summary_cache.clear()  # (other tests' months: kept by path, harmless here)
    history.append(_rec("a", "問題 SECRET-QUESTION " + "x" * 5000, "回答 SECRET-ANSWER " + "y" * 5000, _month_ms(2026, 5)))
    history.append(_rec("b", "另一題", "另一答", _month_ms(2026, 4)))
    reads: list[str] = []
    real = history._read_bytes
    monkeypatch.setattr(history, "_read_bytes", lambda path: (reads.append(path.stem), real(path))[1])

    first = history.search("")
    assert sorted(reads) == ["2026-04", "2026-05"]
    reads.clear()
    assert history.search("") == first and reads == []  # from the kept summaries
    # A search for a word uses the summaries for its titles (one read per month, not two).
    assert [r["conv"] for r in history.search("另一答")] == ["b"]
    assert reads == ["2026-05", "2026-04"]

    # What is kept is one short row per conversation, never a turn's text.
    kept = json.dumps(list(history._month_summary_cache.values()), ensure_ascii=False)
    assert len(history._month_summary_cache) == 2 and len(kept) < 2000
    assert "x" * 100 not in kept and "y" * 200 not in kept

    # A new turn is added to its month's summary: nothing is read again.
    reads.clear()
    history.append(_rec("b", "追問", "新的回答", _month_ms(2026, 4) + 5))
    rows = {r["conv"]: r for r in history.search("")}
    assert rows["b"]["snippet"] == "新的回答" and rows["b"]["title"] == "另一題"
    assert reads == []
    history.delete("a")
    assert [r["conv"] for r in history.search("")] == ["b"]


def test_an_added_turn_leaves_the_summary_a_new_scan_gives() -> None:
    history._invalidate_cache()  # (other tests' months)
    rng = random.Random(7)
    base = _month_ms(2026, 5)
    history.append(_rec("seed", "q", "a", base))
    history.search("")
    for i in range(300):
        # Few conversations and few times: ties, and turns dated before earlier ones.
        user = rng.choice(["", f"問題 {i}", "**粗體** [MAIN]x[/MAIN]", "看\ud83d", "a\u2028b\r\nc"])
        history.append(_rec(f"c{rng.randrange(12)}", user, f"答案 {i}", base + rng.randrange(20)))
        (kept,) = history._month_summary_cache.values()
        rows = history.search("")
        history._invalidate_cache()
        assert rows == history.search("")
        (scanned,) = history._month_summary_cache.values()
        assert kept == scanned and list(kept[0]) == list(scanned[0])


def test_a_month_changed_by_someone_else_is_read_again() -> None:
    base = _month_ms(2026, 5)
    history.append(_rec("a", "q", "a", base))
    history.search("")
    path = next(history.history_dir().glob("*.jsonl"))
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(_rec("other", "別處寫的", "x", base + 1)) + "\n")
    history.append(_rec("b", "q", "b", base + 2))
    assert [r["conv"] for r in history.search("")] == ["b", "other", "a"]


def test_a_turn_after_a_torn_line_is_kept() -> None:
    base = _month_ms(2026, 5)
    history.append(_rec("a", "q", "a", base))
    path = next(history.history_dir().glob("*.jsonl"))
    with path.open("a", encoding="utf-8") as fh:
        fh.write('{"conv": "torn", "us')  # Flit was killed while writing
    history.search("")
    history.append(_rec("b", "q", "b", base + 1))
    assert [r["conv"] for r in history.search("")] == ["b", "a"]
    history._invalidate_cache()
    assert [r["conv"] for r in history.search("")] == ["b", "a"]
    assert history.get_conversation("b")


def test_a_newer_search_stops_the_title_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    history.append(_rec("a", "第一題", "答", _month_ms(2026, 3)))
    history.append(_rec("a", "第二題", "needle", _month_ms(2026, 5)))
    real = history._first_turns

    def _superseded_meanwhile(*args: object) -> bool:
        history._next_search()  # a keystroke arrives while the titles are looked up
        return real(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(history, "_first_turns", _superseded_meanwhile)
    assert history.search("needle") == []


def test_half_an_emoji_does_not_lose_the_turn() -> None:
    assert history.append({"conv": "half", "user": "看\ud83d", "assistant": "好"})
    assert history.get_conversation("half")[0]["user"] == "看?"


def test_a_damaged_record_does_not_stop_search_or_retention() -> None:
    history.append({"conv": "good", "user": "晴天", "assistant": "好"})
    path = next(history.history_dir().glob("*.jsonl"))
    odd = [{"conv": ["x"]}, {"conv": True, "ts": 1}, {"conv": "odd", "ts": "晴", "user": 5, "assistant": {}, "tools": 1},
           {"conv": "odd", "ts": float("inf"), "user": "晴", "assistant": "a"}, {"conv": "good", "ts": 10**40}]
    with path.open("a", encoding="utf-8") as fh:
        fh.writelines(json.dumps(rec) + "\n" for rec in odd)
    history._invalidate_cache()
    assert "good" in [row["conv"] for row in history.search("")]
    assert "good" in [row["conv"] for row in history.search("晴")]
    assert history.get_conversation("good")
    old = path.with_name("2020-01.jsonl")
    old.write_text("".join(json.dumps(rec) + "\n" for rec in odd), encoding="utf-8")
    history.purge_older_than(30)
    assert path.exists() and not old.exists()
    assert history.append({"conv": "late", "ts": float("inf"), "assistant": "a"})
