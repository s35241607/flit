"""Timing of the synthetic Ctrl+C in capture_selected_text, and the Alt / Win mask that
keeps a hotkey from leaving the foreground app a lone Alt press. Keyboard and clipboard
calls are faked: no keys are sent and the real clipboard is never touched."""
from __future__ import annotations

import threading
import time

import pytest

import hotkey


@pytest.fixture
def silent_ctrl_c(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Ctrl+C that copies nothing until a test bumps `state["seq"]`."""
    state = {"seq": 1}
    monkeypatch.setattr(hotkey.user32, "keybd_event", lambda *a: None)
    monkeypatch.setattr(hotkey.user32, "MapVirtualKeyW", lambda *a: 0)
    monkeypatch.setattr(hotkey.user32, "GetClipboardSequenceNumber", lambda: state["seq"])
    return state


def _timed_read(**kwargs: object) -> tuple[str, float]:
    t0 = time.monotonic()
    out = hotkey._send_ctrl_c_and_read(**kwargs)  # type: ignore[arg-type]
    return out, time.monotonic() - t0


def test_waits_full_timeout_without_a_hint(silent_ctrl_c: dict[str, int]) -> None:
    out, took = _timed_read(timeout_s=0.35)
    assert out == ""
    assert took >= 0.34


def test_stops_early_when_uia_saw_no_selection(silent_ctrl_c: dict[str, int]) -> None:
    hint = threading.Event()
    hint.set()
    out, took = _timed_read(timeout_s=0.35, give_up=hint)
    assert out == ""
    assert 0.14 <= took < 0.30


def test_hint_never_cuts_below_min_wait(
    silent_ctrl_c: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    # A slow copy that lands inside the minimum wait is still caught even with the hint.
    monkeypatch.setattr(hotkey, "get_clipboard_text", lambda: "選取的文字")
    hint = threading.Event()
    hint.set()
    threading.Timer(0.08, lambda: silent_ctrl_c.update(seq=2)).start()
    out, _ = _timed_read(timeout_s=0.35, give_up=hint)
    assert out == "選取的文字"


@pytest.fixture
def keyboard(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """Records the keys sent; `held` is the set of virtual keys reported physically down."""
    state: dict[str, object] = {"held": set(), "sent": []}
    held: set[int] = state["held"]  # type: ignore[assignment]
    sent: list[tuple[int, bool]] = state["sent"]  # type: ignore[assignment]
    monkeypatch.setattr(hotkey.user32, "GetAsyncKeyState", lambda vk: -0x8000 if vk in held else 0)
    monkeypatch.setattr(
        hotkey.user32,
        "keybd_event",
        lambda vk, _scan, flags, _extra: sent.append((vk, bool(flags & hotkey.KEYEVENTF_KEYUP))),
    )
    return state


@pytest.mark.parametrize(
    ("held", "masked"),
    [
        ({hotkey.VK_MENU}, True),  # Alt+E: a lone Alt release focuses the app's menu
        ({hotkey.VK_LWIN}, True),  # a lone Win release opens Start
        ({hotkey.VK_RWIN}, True),
        ({hotkey.VK_CONTROL, hotkey.VK_SHIFT}, False),  # lone Ctrl / Shift do nothing
        (set(), False),  # already let go: nothing left to mask
    ],
)
def test_mask_alt_win(keyboard: dict[str, object], held: set[int], masked: bool) -> None:
    keyboard["held"].update(held)  # type: ignore[attr-defined]
    assert hotkey.mask_alt_win() is masked
    expected = [(hotkey.VK_MASK, False), (hotkey.VK_MASK, True)] if masked else []
    assert keyboard["sent"] == expected


def test_held_alt_is_masked_before_flit_releases_it(keyboard: dict[str, object]) -> None:
    keyboard["held"].add(hotkey.VK_MENU)  # type: ignore[attr-defined]
    hotkey._release_modifiers()
    sent: list[tuple[int, bool]] = keyboard["sent"]  # type: ignore[assignment]
    first_alt_up = min(
        i for i, (vk, up) in enumerate(sent) if up and vk in (hotkey.VK_MENU, hotkey.VK_LMENU, hotkey.VK_RMENU)
    )
    assert sent[:2] == [(hotkey.VK_MASK, False), (hotkey.VK_MASK, True)]
    assert first_alt_up > 1


# --- select-to-start fallback -------------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "caret", "allowed"),
    [
        ("edit-no-selection", False, True),  # an input box with the caret and nothing selected
        ("editable", False, True),
        ("readonly", False, False),  # a web page / chat: Ctrl+Shift+Home grabs to the top
        ("readonly", True, False),
        ("unknown", True, True),  # no UIA answer, but a Win32 caret: editable text
        ("unknown", False, False),
    ],
)
def test_select_to_start_allowed(state: str, caret: bool, allowed: bool) -> None:
    assert hotkey.select_to_start_allowed(state, caret) is allowed


@pytest.fixture
def capture(monkeypatch: pytest.MonkeyPatch, keyboard: dict[str, object]) -> dict[str, object]:
    """capture_selected_text with no physical keys down and a fake clipboard; a copy
    after Ctrl+Shift+Home finds `after_home` (empty: still nothing)."""
    state: dict[str, object] = {"seq": 1, "after_home": "", "clip": ""}
    sent: list[tuple[int, bool]] = keyboard["sent"]  # type: ignore[assignment]
    monkeypatch.setattr(hotkey.user32, "MapVirtualKeyW", lambda *a: 0)

    def seq() -> int:
        # A Ctrl+C sent after a Home press "copies" the text before the caret: the
        # sequence number moves once per such C.
        keys = [vk for vk, up in sent if not up]
        if not state["after_home"] or hotkey.VK_HOME not in keys:
            return 1
        copies = keys[keys.index(hotkey.VK_HOME):].count(ord("C"))
        if copies:
            state["clip"] = state["after_home"]
        return 1 + copies

    monkeypatch.setattr(hotkey.user32, "GetClipboardSequenceNumber", seq)
    monkeypatch.setattr(hotkey, "get_clipboard_text", lambda: state["clip"] or None)
    monkeypatch.setattr(hotkey, "set_clipboard_text", lambda *a, **k: True)
    return state


def _homes(keyboard: dict[str, object]) -> int:
    return sum(1 for vk, up in keyboard["sent"] if vk == hotkey.VK_HOME and not up)  # type: ignore[union-attr]


def test_read_only_content_is_never_selected_to_the_start(
    capture: dict[str, object], keyboard: dict[str, object]
) -> None:
    capture["after_home"] = "a large block up to the top of the page"
    asked: list[bool] = []
    text, auto = hotkey.capture_selected_text(may_select_to_start=lambda: asked.append(True) or False)
    assert (text, auto) == ("", False)
    assert asked == [True] and _homes(keyboard) == 0


def test_a_text_box_still_selects_what_is_before_the_caret(
    capture: dict[str, object], keyboard: dict[str, object]
) -> None:
    capture["after_home"] = "寫到一半的句子"
    text, auto = hotkey.capture_selected_text(may_select_to_start=lambda: True)
    assert (text, auto) == ("寫到一半的句子", True)
    assert _homes(keyboard) == 1


def test_a_real_selection_never_asks(capture: dict[str, object], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hotkey, "_send_ctrl_c_and_read", lambda **k: "selected")
    text, auto = hotkey.capture_selected_text(may_select_to_start=lambda: pytest.fail("asked"))
    assert (text, auto) == ("selected", False)


def test_an_emptied_clipboard_is_not_the_end_of_the_copy(
    silent_ctrl_c: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The number moves when the other program empties the clipboard, before its text is there."""
    clip: dict[str, str | None] = {"text": None}
    monkeypatch.setattr(hotkey, "get_clipboard_text", lambda: clip["text"])
    silent_ctrl_c["seq"] = 1
    threading.Timer(0.03, lambda: silent_ctrl_c.update(seq=2)).start()
    threading.Timer(0.12, lambda: clip.update(text="晚一點才到")).start()
    assert _timed_read(timeout_s=0.35)[0] == "晚一點才到"


def test_a_quick_copy_is_taken_while_the_key_is_still_down(
    silent_ctrl_c: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hotkey, "COPY_HOLD_S", 5.0)
    ups: list[int] = []
    monkeypatch.setattr(hotkey, "_release_ctrl_c", lambda *_a: ups.append(1))
    monkeypatch.setattr(hotkey, "get_clipboard_text", lambda: "選取的文字")
    threading.Timer(0.03, lambda: silent_ctrl_c.update(seq=2)).start()
    text, took = _timed_read(timeout_s=0.35)
    assert text == "選取的文字" and took < 1.0 and ups == [1]


def test_the_clipboard_is_opened_only_when_something_was_written(
    silent_ctrl_c: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[int] = []
    monkeypatch.setattr(hotkey, "get_clipboard_text", lambda: opened.append(1))
    assert _timed_read(timeout_s=0.05)[0] == "" and opened == []
    threading.Timer(0.01, lambda: silent_ctrl_c.update(seq=silent_ctrl_c["seq"] + 1)).start()
    assert _timed_read(timeout_s=0.1)[0] == ""  # emptied, no text yet: not asked every 4 ms
    assert 1 <= len(opened) <= 6


def test_a_slow_probe_means_a_slow_app(silent_ctrl_c: dict[str, int]) -> None:
    hint = hotkey.NoSelection()
    hint.probe_s = 0.1
    hint.set()
    _out, took = _timed_read(timeout_s=2.0, give_up=hint)
    assert 0.29 <= took < 1.0


def test_read_only_content_gets_a_second_copy(
    monkeypatch: pytest.MonkeyPatch, keyboard: dict[str, object]
) -> None:
    """A busy app that serves only the second Ctrl+C; nothing but Ctrl+C is sent."""
    sent: list[tuple[int, bool]] = keyboard["sent"]  # type: ignore[assignment]
    copies = lambda: sum(1 for vk, up in sent if vk == ord("C") and not up)  # noqa: E731
    monkeypatch.setattr(hotkey.user32, "MapVirtualKeyW", lambda *a: 0)
    monkeypatch.setattr(hotkey.user32, "GetClipboardSequenceNumber", lambda: 2 if copies() > 1 else 1)
    monkeypatch.setattr(hotkey, "get_clipboard_text", lambda: "選取的文字" if copies() > 1 else None)
    monkeypatch.setattr(hotkey, "set_clipboard_text", lambda *a, **k: True)
    assert hotkey.capture_selected_text(may_select_to_start=lambda: False) == ("選取的文字", False)
    assert copies() == 2 and _homes(keyboard) == 0


def test_a_late_copy_is_taken_before_the_selection_is_changed(
    monkeypatch: pytest.MonkeyPatch, keyboard: dict[str, object]
) -> None:
    state = {"seq": 1}
    monkeypatch.setattr(hotkey.user32, "MapVirtualKeyW", lambda *a: 0)
    monkeypatch.setattr(hotkey.user32, "GetClipboardSequenceNumber", lambda: state["seq"])
    monkeypatch.setattr(hotkey, "get_clipboard_text", lambda: "選取的文字" if state["seq"] > 1 else None)
    monkeypatch.setattr(hotkey, "set_clipboard_text", lambda *a, **k: True)

    def asked() -> bool:  # the copy lands while the probe is waited for
        state["seq"] = 2
        return True

    assert hotkey.capture_selected_text(may_select_to_start=asked) == ("選取的文字", False)
    assert _homes(keyboard) == 0
