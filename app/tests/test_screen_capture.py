"""Boxing a part of the screen: the box, what is painted again, the toolbar's place for it,
what reaches each engine, and the text read from a picture."""
from __future__ import annotations

import base64
import io
import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest

import agy_bridge
import hotkey
import screen_capture as sc
import screen_text
import selection_tooltip as st
import speech_player
import storage
from agy_bridge import AgyBridge
from engines import claude_code_user_envelope
from inline_text import split_picture_answer

PIXEL = base64.b64encode(b"\x89PNG fake").decode()
PICTURE = [{"dataUrl": f"data:image/png;base64,{PIXEL}", "name": "screen.png", "kind": "image"}]


@pytest.mark.parametrize(
    ("a", "b", "box"),
    [
        ((10, 20), (110, 80), (10, 20, 110, 80)),
        ((110, 80), (10, 20), (10, 20, 110, 80)),  # dragged up and to the left
        ((110, 20), (10, 80), (10, 20, 110, 80)),
        ((50, 50), (900, -40), (50, 0, 800, 50)),  # past the edges
    ],
)
def test_box_of(a: tuple[int, int], b: tuple[int, int], box: sc.Rect) -> None:
    assert sc.box_of(a, b, (0, 0, 800, 600)) == box


def test_a_click_is_no_box() -> None:
    assert not sc.is_box((5, 5, 7, 6))
    assert not sc.is_box((5, 5, 300, 7))
    assert sc.is_box((5, 5, 30, 20))


def test_only_what_changed_is_painted_again() -> None:
    assert sc.dirty_rect(None, None, 2) is None
    assert sc.dirty_rect(None, (10, 10, 20, 20), 2) == (8, 8, 22, 22)
    assert sc.dirty_rect((10, 10, 20, 20), (10, 10, 40, 15), 2) == (8, 8, 42, 22)


def test_encode_image_keeps_within_what_engines_take() -> None:
    image = pytest.importorskip("PIL.Image")
    small = sc.encode_image(image.new("RGB", (40, 20), "white"))
    assert small.startswith("data:image/png;base64,")
    wide = sc.encode_image(image.new("RGB", (5000, 100), "white"))
    assert image.open(io.BytesIO(base64.b64decode(wide.split(",")[1]))).size == (2400, 48)
    noise = image.effect_noise((2400, 1600), 120).convert("RGB")
    assert sc.encode_image(noise).startswith("data:image/jpeg;base64,")


def test_the_toolbar_goes_to_the_monitor_of_the_box(monkeypatch: pytest.MonkeyPatch) -> None:
    works = {1: (0, 0, 2560, 1392), 2: (-1920, 200, 0, 1240)}

    def info(hmon: int, ref: Any) -> int:
        for rect in (ref._obj.rcMonitor, ref._obj.rcWork):
            rect.left, rect.top, rect.right, rect.bottom = works[hmon]
        return 1

    monkeypatch.setattr(hotkey.user32, "MonitorFromPoint", lambda pt, _f: 2 if pt.x < 0 else 1)
    monkeypatch.setattr(hotkey.user32, "GetMonitorInfoW", info)
    monkeypatch.setattr(hotkey, "clear_autohide_taskbars", lambda mon, work: work)
    monkeypatch.setattr(hotkey, "get_monitor_dpi", lambda hmon: 96 if hmon == 2 else 144)
    left = hotkey.region_anchor((-900, 300, 100, 500))  # crosses: its middle is on the left one
    assert (left["workLeft"], left["workRight"], left["dpi"]) == (-1920, 0, 96)
    assert (left["x"], left["top"], left["bottom"], left["monX"], left["monY"]) == (-400, 300, 500, -400, 400)
    assert hotkey.region_anchor((100, 300, 300, 500))["dpi"] == 144


# ---- text in the picture ------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "tidy"),
    [
        ("部 署 在 健 康 檢 查 失 敗 後 , 請 稍 後 再 試 。", "部署在健康檢查失敗後，請稍後再試。"),
        ("請 把 API timeout 調 成 30 秒 ,", "請把 API timeout 調成 30 秒，"),
        ("自 動 的 に 元 に 戻 さ れ ま し た 。", "自動的に元に戻されました。"),
        ("Later, try again.", "Later, try again."),
    ],
)
def test_tidy_line(line: str, tidy: str) -> None:
    assert screen_text.tidy_line(line) == tidy


def test_the_reading_of_the_right_language_is_kept() -> None:
    # As Windows' engines answered for the same pictures.
    en = {"en": "The deployment rolled back", "zh": "The deployment rolled back", "ja": "The deployment r0lled back"}
    assert screen_text.pick_language(en) == "en"
    zh = {"en": "API timeout 30 VJ", "zh": "請把 API timeout 調成 30 秒", "ja": "請把 API timeout 調成 30 秒与"}
    assert screen_text.pick_language(zh) == "zh"
    ja = {"en": "C tzo", "zh": "口亻自動的元戻乚。", "ja": "デプロイは自動的に元に戻されました。"}
    assert screen_text.pick_language(ja) == "ja"
    icon = {"en": "Settings and more options", "zh": "口 二 Settings and more options"}
    assert screen_text.pick_language(icon) == "en"
    assert screen_text.pick_language({"en": "", "zh": ""}) == "en"


def test_simplified_and_traditional_go_to_their_own_engine() -> None:
    # As Windows' engines answered: the Traditional one was the only one asked before.
    simplified = {"zh": "氵殳票不许卖肉\n那就卖骨矢", "cn": "没票不许卖肉\n那就卖骨头", "ja": "没票不洋奕肉\n那就奕骨去"}
    assert screen_text.pick_language(simplified) == "cn"
    traditional = {"zh": "沒有網路連線", "cn": "没有網路連腺", "ja": "沒有路連線"}
    assert screen_text.pick_language(traditional) == "zh"
    assert screen_text.pick_language({"zh": "", "cn": "保存设置"}) == "cn"
    assert screen_text.pick_language({"zh": "没票不许卖肉"}) == "zh"  # Simplified is not installed
    # One and the same kana for characters it does not know is not Japanese.
    assert screen_text.pick_language({"zh": "没票不许卖肉", "cn": "没票不许卖肉", "ja": "没票不許ま内就ま骨"}) == "cn"
    assert screen_text.pick_language({"zh": "東京Ø天気", "cn": "東京刃天氦", "ja": "東京の天気"}) == "ja"


def _row(text: str, y: float, size: float = 20) -> screen_text.Line:
    return [(ch, (i * size, y, (i + 1) * size, y + size)) for i, ch in enumerate(text)]


def test_every_line_is_kept_as_its_own_engine_read_it() -> None:
    zh = [_row("請把會議改到下午", 0), _row("没票不讠午卖肉", 40)]
    cn = [_row("请把會議改到下午", 0), _row("没票不许卖肉", 40, 140 / 6)]
    lines = screen_text.with_own_language(zh, "zh", {"cn": cn})
    assert ["".join(w for w, _r in line) for line in lines] == ["請把會議改到下午", "没票不许卖肉"]
    ja = [_row("設定を変更しました", 0), _row("東京都新宿区", 40), _row("清把会改到下午吧", 80)]
    cn = [_row("設定朰变更C求C化", 0), _row("東京都新宿区", 40), _row("请把会议改到这吧", 80)]
    lines = screen_text.with_own_language(ja, "ja", {"cn": cn})
    assert ["".join(w for w, _r in line) for line in lines] == ["設定を変更しました", "東京都新宿区", "请把会议改到这吧"]


def test_engines_that_disagree_ask_for_another_reading() -> None:
    assert screen_text.agreement({"zh": "選擇語言", "cn": "選擇語言", "ja": ""}, "zh") == 1.0
    assert screen_text.agreement({"zh": "", "cn": "選擇語言", "ja": "五口"}, "cn") == 0.0
    assert screen_text.agreement({"en": "Save"}, "en") == 1.0
    good, bad = [_row("没票不许", 0)], [_row("氵殳票不许", 0, 16)]
    assert screen_text.covers(good, bad)
    assert not screen_text.covers(good, [*bad, _row("小字在下面", 60)])


def test_a_picture_read_beside_itself_gives_its_text_once() -> None:
    both = [_row("選擇語", 0) + [(w, (r[0] + 100, r[1], r[2] + 100, r[3])) for w, r in _row("選擇語言", 0)]]
    (line,) = screen_text.fold_twice(both, 100)
    assert "".join(w for w, _r in line) in ("選擇語", "選擇語言")
    only_right = [[(w, (r[0] + 100, r[1], r[2] + 100, r[3])) for w, r in _row("語言", 0)]]
    assert screen_text.fold_twice(only_right, 100) == [_row("語言", 0)]


def test_the_height_of_a_line_comes_from_what_is_drawn() -> None:
    pytest.importorskip("PIL")
    from PIL import Image, ImageDraw

    picture = Image.new("L", (200, 120), 0)
    assert screen_text.ink_height(picture) == 0
    draw = ImageDraw.Draw(picture)
    for y in (10, 60):
        draw.rectangle((20, y, 150, y + 29), fill=255)
    assert screen_text.ink_height(picture) == 30


def test_split_picture_answer() -> None:
    raw = "[MAIN]部署已還原。\n請稍後再試。[/MAIN]\n[ORIG]Rolled back.\nTry later.[/ORIG]"
    assert split_picture_answer(raw, done=True) == ("部署已還原。\n請稍後再試。", "Rolled back.\nTry later.")
    other = "[ORIG]Rolled back.[/ORIG]\n[MAIN]部署已還原。[/MAIN]"
    assert split_picture_answer(other, done=True) == ("部署已還原。", "Rolled back.")
    assert split_picture_answer("沒有照格式回答", done=True) == ("沒有照格式回答", "")
    for text in (raw, other):  # no tag and no original ever shows as the translation
        final = split_picture_answer(text, done=True)[0]
        for end in range(len(text)):
            partial, orig = split_picture_answer(text[:end], done=False)
            assert final.startswith(partial), (text[:end], partial)
            assert orig in ("", split_picture_answer(text, done=True)[1])


# ---- the picture on its way to the engines ------------------------------------------


def test_claude_code_gets_the_picture_in_the_message() -> None:
    content = json.loads(claude_code_user_envelope("譯", [("image/png", PIXEL)]))["message"]["content"]
    assert [c["type"] for c in content] == ["image", "text"]
    assert content[0]["source"] == {"type": "base64", "media_type": "image/png", "data": PIXEL}
    assert json.loads(claude_code_user_envelope("譯"))["message"]["content"] == [{"type": "text", "text": "譯"}]


def _until(check: Any) -> None:
    deadline = time.monotonic() + 5
    while not check():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def _run(bridge: AgyBridge, model: str, **kw: Any) -> None:
    bridge.run_inline_oneshot(
        "翻譯", "", model, "key", threading.Event(), lambda *_a: None, keep_standby=False, images=PICTURE, **kw
    )


@pytest.fixture
def bridge(monkeypatch: pytest.MonkeyPatch) -> AgyBridge:
    b = AgyBridge(emit_event=lambda _e: None, auto_clean=False)
    b._stop_reaper.set()
    return b


@pytest.mark.parametrize("model", ["cc:some-model", "some-agy-model"])
def test_cli_engines_get_the_picture(bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch, model: str) -> None:
    from test_bridge_dispatch import _new

    session = _new("__inline_run__", model)
    session.engine = agy_bridge.split_engine(model)[0]
    monkeypatch.setattr(bridge, "_start_session", lambda *_a, **_k: session)
    _run(bridge, model)
    _until(lambda: session.proc.stdin.getvalue())  # type: ignore[attr-defined]
    line = json.loads(session.proc.stdin.getvalue())  # type: ignore[attr-defined]
    if model.startswith("cc:"):
        assert line["message"]["content"][0]["type"] == "image"
        assert not session.temp_files
    else:
        assert len(session.temp_files) == 1 and str(session.temp_files[0]) in line["message"]["content"]


def test_api_engines_get_the_picture(bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch) -> None:
    got: dict[str, Any] = {}
    monkeypatch.setattr(bridge, "_run_claude_api", lambda _m, _s, _h, content, *_a, **_k: got.update(api=content))

    def codex(_key: str, _model: str, _prompt: str, paths: list[str], *_a: Any) -> None:
        got["codex"] = [Path(p).read_bytes() for p in paths]
        got["paths"] = paths

    monkeypatch.setattr(bridge, "_run_codex", codex)
    _run(bridge, "capi:some-model")
    _run(bridge, "codex:some-model")
    _until(lambda: "api" in got and "paths" in got)
    assert got["api"][0]["type"] == "image"
    assert got["codex"] == [b"\x89PNG fake"]
    _until(lambda: not Path(got["paths"][0]).exists())
    assert agy_bridge._gemini_images(PICTURE) == [{"inlineData": {"mimeType": "image/png", "data": PIXEL}}]


# ---- speech -------------------------------------------------------------------------


def _player(tmp_path: Path, play: Any, make: Any = lambda _part, _voice: b"mp3") -> speech_player.SpeechPlayer:
    return speech_player.SpeechPlayer(lambda: tmp_path, lambda t: [(p, "v") for p in t.split()], make, play)


def test_speech_reports_its_end_and_leaves_no_file(tmp_path: Path) -> None:
    ended: list[str | None] = []
    _player(tmp_path, lambda path, _stop: path.read_bytes()).speak("hi", ended.append)
    _until(lambda: ended)
    assert ended == [None] and not list(tmp_path.iterdir())

    def offline(_part: str, _voice: str) -> bytes:
        raise OSError("offline")

    _player(tmp_path, lambda *_a: None, offline).speak("hi", ended.append)
    _until(lambda: len(ended) == 2)
    assert ended[1] == "offline"
    _player(tmp_path, lambda *_a: None, lambda _p, _v: b"").speak("--", ended.append)
    _until(lambda: len(ended) == 3)
    assert ended[2]  # nothing could be said: the button says so


def test_speech_starts_before_all_of_it_is_made(tmp_path: Path) -> None:
    heard: list[bytes] = []
    last_may_go = threading.Event()

    def make(part: str, _voice: str) -> bytes:
        if part == "d":
            last_may_go.wait(5)
        return b"" if part == "b" else part.encode()  # a part without a sound is passed over

    ended: list[str | None] = []
    _player(tmp_path, lambda path, _stop: heard.append(path.read_bytes()), make).speak("a b c d", ended.append)
    _until(lambda: len(heard) == 2)
    assert heard == [b"a", b"c"] and not ended
    last_may_go.set()
    _until(lambda: ended)
    assert heard == [b"a", b"c", b"d"] and ended == [None]


def test_every_line_goes_to_a_voice_that_can_say_it() -> None:
    tts = pytest.importorskip("tts_engine")
    path = "C:\\\\Users\\\\Test\\\\AppData\\\\Local\\\\Programs\\\\Flit\\\\app stopping pythonw.exe"
    parts = tts.speech_parts(f"還沒推送，請執行：\n{path}\n{path}\n---\n已變更 9 個檔案")
    assert [v[:2] for _p, v in parts] == ["zh", *["en"] * (len(parts) - 2), "zh"]
    assert "".join(p for p, _v in parts).count("pythonw") == 2 and "---" not in str(parts)
    assert tts.speech_parts("Say 你好 when you meet them in the morning")[0][1].startswith("zh")
    assert {v[:2] for _p, v in tts.speech_parts("東京は晴れです。\n明日天気")} == {"ja"}
    assert tts.speech_parts("... ---") == []
    long = tts.speech_parts("目前本機有四個提交還沒上傳。" * 60)
    assert len(long[0][0]) <= 40 and max(len(p) for p, _v in long) <= 260
    assert "".join(p for p, _v in long) == "目前本機有四個提交還沒上傳。" * 60


def test_the_page_gets_speech_part_by_part(monkeypatch: pytest.MonkeyPatch) -> None:
    tts = pytest.importorskip("tts_engine")
    made: list[tuple[str, str]] = []

    def make(part: str, _voice: str, rate: str) -> bytes:
        made.append((part, rate))
        return b"" if len(made) == 3 else b"mp3"

    monkeypatch.setattr(tts, "synthesize_part", make)
    text = "目前本機有四個提交還沒上傳。" * 60
    parts = [p for p, _v in tts.speech_parts(text)]
    first, second = tts.speech_clip(text), tts.speech_clip(text, slow=True, index=1)
    assert first == {"ok": True, "dataUrl": "data:audio/mpeg;base64,bXAz", "parts": parts}
    assert made == [(parts[0], "+0%"), (parts[1], "-25%")] and second["ok"]  # one part a call
    assert tts.speech_clip(text, index=2)["dataUrl"] == ""  # a part without a sound is no error
    for bad in (tts.speech_clip(text, index=len(parts)), tts.speech_clip(text, index=-1), tts.speech_clip("---")):
        assert bad["ok"] is False
    monkeypatch.setattr(tts, "synthesize_part", lambda *_a: 1 / 0)
    assert tts.speech_clip(text)["ok"] is False


def _line(y: float, *words: tuple[str, float, float], h: float = 20) -> screen_text.Line:
    return [(w, (x0, y, x1, y + h)) for w, x0, x1 in words]


def test_the_pieces_of_a_line_are_read_together() -> None:
    # As the engine returned them: the start of each line first, then their ends.
    lines = [
        _line(0, ("main", 0, 50)), _line(40, ("看", 0, 20), ("到", 21, 41)), _line(80, ("stopping", 0, 80)),
        _line(2, ("還", 90, 110), ("沒", 111, 131)), _line(82, ("PID", 300, 330)),
    ]
    assert screen_text.lines_text(screen_text.reading_order(lines)) == "main 還沒\n看到\nstopping PID"


def test_columns_of_text_are_read_one_at_a_time() -> None:
    title = [_line(0, ("Title", 0, 900))]
    left = [_line(40 + i * 30, (f"L{i}", 0, 400)) for i in range(4)]
    right = [_line(45 + i * 30, (f"R{i}", 460, 860)) for i in range(4)]
    text = screen_text.lines_text(screen_text.reading_order(title + right + left))
    assert text.split() == ["Title", "L0", "L1", "L2", "L3", "R0", "R1", "R2", "R3"]


def test_the_english_reading_never_loses_part_of_a_line() -> None:
    whole = _line(0, ("Syncing", 0, 70), ("C:\\Users\\Test", 80, 220))
    half = [_line(0, ("Syncing", 0, 70), ("C:", 80, 100))]
    assert screen_text.with_english_lines([whole], half) == [whole]
    assert screen_text.with_english_lines([_line(0, ("PIease", 0, 60))], [_line(0, ("Please", 0, 60))]) == [
        _line(0, ("Please", 0, 60))
    ]


def test_a_word_one_engine_left_out_comes_from_another() -> None:
    chinese = [_line(0, ("還", 0, 20), ("推", 42, 62), ("；", 90, 95))]
    japanese = [_line(0, ("還", 0, 20), ("推", 42, 62), ("送", 64, 84)), _line(200, ("口", 0, 20))]
    filled = screen_text.with_missing_words(chinese, japanese, cjk=True)
    assert [[w for w, _r in line] for line in filled] == [["還", "推", "送", "；"]]


def test_words_that_touch_are_joined() -> None:
    assert screen_text.join_words(_line(0, ("1", 0, 9), ("0", 10, 19), ("fps", 26, 60))) == "10 fps"


def test_a_new_clip_or_stop_ends_the_old_one_silently(tmp_path: Path) -> None:
    ended: list[str] = []
    playing: list[threading.Event] = []

    def play(_path: Path, stop: threading.Event) -> None:
        playing.append(stop)
        stop.wait(5)

    player = _player(tmp_path, play)
    player.speak("one", lambda _e: ended.append("one"))
    _until(lambda: len(playing) == 1)
    player.speak("two", lambda _e: ended.append("two"))
    _until(lambda: len(playing) == 2)
    assert playing[0].is_set() and not playing[1].is_set()
    player.stop()
    _until(lambda: not list(tmp_path.iterdir()))
    assert ended == []


def test_the_player_passes_on_slow_speech_and_the_language(tmp_path: Path) -> None:
    import threading

    made, ended = [], threading.Event()
    player = speech_player.SpeechPlayer(
        lambda: tmp_path,
        lambda text, lang="": [(text, lang or "auto")],
        lambda text, voice, slow=False: made.append((text, voice, slow)) or b"x",
        lambda _path, _stop: None,
    )
    player.speak("arrogant", lambda _error: ended.set(), lang="en-US", slow=True)
    assert ended.wait(5) and made == [("arrogant", "en-US", True)]


def test_speech_buttons_keep_their_width_and_state() -> None:
    n = lambda *_a: None  # noqa: E731
    said: list[tuple[str, str]] = []
    tip = st.FloatingSelectionTooltip(
        lambda: None, n, n, n, on_speak=lambda k, t, _lang: said.append((k, t)), on_stop_speech=lambda: said.append(("stop", ""))
    )
    tip._text, tip._result_text = "source", "result"
    rest = tip._speak_look("speak")["label"]
    tip._toggle_speech("speak")
    assert said == [("speak", "result")]
    assert len(tip._speak_look("speak")["label"]) == len(rest)
    tip._toggle_speech("speak_orig")  # the other text takes over
    assert said[-1] == ("speak_orig", "source") and tip._speak_look("speak")["label"] == rest
    tip._toggle_speech("speak_orig")
    assert said[-1] == ("stop", "") and tip._speaking == ""
    tip._speak_failed = "speak"
    assert len(tip._speak_look("speak")["label"]) == len(rest)
    tip._toggle_speech("speak_sel")  # the action bar's 朗讀: the selected text itself
    assert said[-1] == ("speak_sel", "source")


def test_capture_hotkey_defaults_and_can_be_disabled(data_dir: Path) -> None:
    assert storage.load_settings()["captureHotkey"] == "Alt+Q"
    for saved, want in ((5, "Alt+Q"), ("", ""), (" Alt+Shift+Q ", "Alt+Shift+Q")):
        (data_dir / "settings.json").write_text(json.dumps({"captureHotkey": saved}), encoding="utf-8")
        assert storage.load_settings()["captureHotkey"] == want


def test_words_near_a_line_are_found_as_among_all_of_them() -> None:
    """with_missing_words looks only at the words at the height of a line: the same words
    must come out as when each is compared with every other."""
    import random

    import screen_text as st

    rng = random.Random(7)

    def some_lines() -> list[st.Line]:
        out = []
        for _ in range(rng.randint(0, 10)):
            x, y, h = rng.uniform(0, 200), rng.uniform(0, 200), rng.uniform(5, 25)
            line = []
            for _ in range(rng.randint(1, 6)):
                w, dy = rng.uniform(3, 50), rng.uniform(-5, 5)
                line.append((rng.choice(["main", "還", "字", "PID"]), (x, y + dy, x + w, y + h + dy)))
                x += w + rng.uniform(-2, 15)
            out.append(line)
        return out

    def overlaps(r: tuple[float, ...], t: tuple[float, ...]) -> bool:
        return min(r[2], t[2]) - max(r[0], t[0]) > 0.2 * (r[2] - r[0]) and min(r[3], t[3]) > max(r[1], t[1])

    for _ in range(300):
        lines, other = some_lines(), some_lines()
        taken = [r for line in lines for _w, r in line]
        missing = sorted(
            (w, r) for line in other for w, r in line
            if len(w) >= 3 and not any(overlaps(r, t) for t in taken)
        )
        got = sorted(w for line in st.with_missing_words(lines, other, cjk=False) for w in line)
        assert got == sorted([w for line in lines for w in line] + missing)


def test_a_maximized_window_dims_like_the_rest() -> None:
    """Lit, it would leave the screen as it was when the picker opens and turn it dark at
    once with the drag."""
    screen = (0, 0, 3840, 2160)
    assert sc.fills((0, 0, 3840, 2088), screen) and sc.fills(screen, screen)
    assert sc.fills((-8, -8, 3848, 2096), screen)  # as Windows gives a maximized window
    assert not sc.fills((600, 300, 2000, 1200), screen) and not sc.fills((0, 0, 1920, 2088), screen)
    assert not sc.fills((3840, 0, 7680, 2160), screen)  # on the next monitor

    picker = sc.RegionPicker(lambda: None)
    small, big = (600, 300, 2000, 1200), (0, 0, 3840, 2088)
    picker._window = small
    assert picker._lit_part(small) == small and picker._lit_part((500, 200, 1900, 1100)) == (500, 200, 1900, 1100)
    picker._window, picker._window_fills, picker._light_stays = big, True, True
    assert picker._lit_part(small) is None and picker._lit_part(big) is None
    # Gliding back: only the small window lights up, not all the outline still goes round.
    picker._window, picker._window_fills = small, False
    assert picker._lit_part(big) == small and picker._lit_part((2100, 0, 3000, 90)) is None


def _cjk_line(text: str, x: float = 0, width: float = 20) -> list:
    """Characters side by side, each in its own box; a space is one that was not read."""
    return [(ch, (x + i * width, 0, x + (i + 1) * width - 2, 20)) for i, ch in enumerate(text) if ch != " "]


def test_ink_no_word_covers_is_a_gap():
    line = _cjk_line("真的 好")  # nothing was read at 40-60
    row = [0] * 140
    for x in (*range(0, 38), *range(48, 53), *range(60, 78)):
        row[x] = 255
    assert screen_text.ink_between(row, 0, line) == [(0, 1, [(48, 53)])]
    row[90:94] = [255] * 4  # a mark after the last word
    row[130:138] = [255] * 8  # an icon further off
    assert screen_text.ink_between(row, 0, line)[1:] == [(0, 2, [(90, 94)])]


def test_what_the_second_reading_finds_fills_the_gaps():
    line = _cjk_line("真的 好")
    middle, end = (0, 1, [(48.0, 53.0)]), (0, 2, [(90.0, 94.0)])
    # Each gap has a strip of its own, here at the size of the picture, 100 below the other.
    places = [(middle, 1.0, 0, 100, 0, 0, 120), (end, 1.0, 0, 200, 0, 0, 220)]

    def fill(*words: tuple) -> str:
        placed = [(w, (x0, top + y0, x1, top + y1)) for w, top, (x0, y0, x1, y1) in words]
        return "".join(w for w, _r in screen_text.fill_gaps([line], places, placed)[0])

    comma, dot = (48, 12, 53, 18), (89, 13, 95, 19)
    assert fill(("，", 100, comma)) == "真的，好"
    assert fill(("亅", 100, comma)) == "真的」好"
    assert fill(("是", 100, (41, 0, 59, 20))) == "真的是好"
    assert fill(("0", 200, dot)) == "真的好。"  # a small round mark that ends a line
    assert fill(("0", 200, (84, 0, 96, 20))) == "真的好"  # as tall as the line: an icon
    assert fill(("回", 200, (84, 0, 98, 20))) == "真的好"
    assert fill(("好", 100, (60, 0, 78, 20))) == "真的好"  # read already
    # The first of two readings of a gap is kept.
    twice = [*places, (middle, 1.0, 0, 300, 0, 0, 320)]
    words = [("，", (48, 112, 53, 118)), ("、", (48, 312, 53, 318))]
    assert "".join(w for w, _r in screen_text.fill_gaps([line], twice, words)[0]) == "真的，好"
    assert line == _cjk_line("真的 好")


def test_the_gaps_are_put_together_in_one_picture():
    image = pytest.importorskip("PIL.Image")
    gray = image.new("L", (400, 40), 30)
    line = _cjk_line("真的 好")
    for x0, x1 in ((0, 38), (48, 53), (60, 78)):
        gray.paste(230, (x0, 2, x1, 18))
    gaps = screen_text.find_gaps(gray, [line])
    assert [(n, i) for n, i, _ink in gaps] == [(0, 1)]
    sheet, places = screen_text.gap_sheet(gray, [line], gaps)
    assert len(places) == len(screen_text.GAP_READINGS)
    for (_gap, scale, left, top, x0, y0, bottom) in places:  # the mark is where its place says
        x, y = left + (50 - x0) * scale, top + (10 - y0) * scale
        assert top < y < bottom and sheet.getpixel((int(x), int(y))) > 200
    # English lines are left alone, and so is a line that was read whole.
    assert screen_text.find_gaps(gray, [[("ab", (0, 0, 38, 20)), ("c", (60, 0, 78, 20))]]) == []
    assert screen_text.find_gaps(gray, [_cjk_line("真的，好")]) == []


def test_the_second_picture_stays_small():
    image = pytest.importorskip("PIL.Image")
    gray = image.new("L", (4000, 4000), 30)
    line = _cjk_line("真" * 190)
    sheet, places = screen_text.gap_sheet(gray, [line], [(0, i % 189, [(5.0, 9.0)]) for i in range(4000)])
    assert 0 < len(places) < 8000
    assert sheet.width * sheet.height < 1.3 * screen_text.GAP_AREA and max(sheet.size) <= screen_text.OCR_MAX_SIDE


@pytest.mark.parametrize("own_words", [True, False])
def test_a_failed_run_is_logged_without_the_models_words(
    bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, own_words: bool
) -> None:
    from test_bridge_dispatch import _new

    session = _new("__inline_run__", "cc:some-model")
    session.engine = agy_bridge.split_engine("cc:some-model")[0]
    monkeypatch.setattr(bridge, "_start_session", lambda *_a, **_k: session)
    monkeypatch.setattr(bridge, "_retire_inline_run", lambda _s: None)
    errors: list[str | None] = []
    bridge.run_inline_oneshot(
        "翻譯", "", "cc:some-model", "", threading.Event(), lambda _t, e: errors.append(e), keep_standby=False
    )
    _until(lambda: session.proc.stdin.getvalue())  # type: ignore[attr-defined]
    session.last_assistant_text = "秘密譯文" if own_words else ""
    result = "" if own_words else "Overloaded"
    bridge._handle_claude_code_event(session, {"type": "result", "subtype": "error", "is_error": True, "result": result})
    assert len(errors) == 1 and errors[0]
    assert "inline run failed" in caplog.text
    assert ("not logged" in caplog.text) is own_words and "秘密" not in caplog.text
