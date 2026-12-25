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
    assert screen_text.pick_reading(en) == en["en"]
    zh = {"en": "API timeout 30 VJ", "zh": "請把 API timeout 調成 30 秒", "ja": "請把 API timeout 調成 30 秒与"}
    assert screen_text.pick_reading(zh) == zh["zh"]
    ja = {"en": "C tzo", "zh": "口亻自動的元戻乚。", "ja": "デプロイは自動的に元に戻されました。"}
    assert screen_text.pick_reading(ja) == ja["ja"]
    icon = {"en": "Settings and more options", "zh": "口 二 Settings and more options"}
    assert screen_text.pick_reading(icon) == icon["en"]
    assert screen_text.pick_reading({"en": "", "zh": ""}) == ""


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


def _player(tmp_path: Path, play: Any, ok: bool = True) -> speech_player.SpeechPlayer:
    made = {"ok": ok, "error": "offline", "dataUrl": "data:audio/mpeg;base64," + PIXEL}
    return speech_player.SpeechPlayer(lambda: tmp_path, lambda _t: made, play)


def test_speech_reports_its_end_and_leaves_no_file(tmp_path: Path) -> None:
    ended: list[str | None] = []
    _player(tmp_path, lambda path, _stop: path.read_bytes()).speak("hi", ended.append)
    _until(lambda: ended)
    assert ended == [None] and not list(tmp_path.iterdir())
    _player(tmp_path, lambda *_a: None, ok=False).speak("hi", ended.append)
    _until(lambda: len(ended) == 2)
    assert ended[1] == "offline"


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


def test_speech_buttons_keep_their_width_and_state() -> None:
    n = lambda *_a: None  # noqa: E731
    said: list[tuple[str, str]] = []
    tip = st.FloatingSelectionTooltip(
        lambda: None, n, n, n, on_speak=lambda k, t: said.append((k, t)), on_stop_speech=lambda: said.append(("stop", ""))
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


def test_capture_hotkey_defaults_and_can_be_disabled(data_dir: Path) -> None:
    assert storage.load_settings()["captureHotkey"] == "Alt+Q"
    for saved, want in ((5, "Alt+Q"), ("", ""), (" Alt+Shift+Q ", "Alt+Shift+Q")):
        (data_dir / "settings.json").write_text(json.dumps({"captureHotkey": saved}), encoding="utf-8")
        assert storage.load_settings()["captureHotkey"] == want
