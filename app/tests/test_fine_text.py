"""加強文字辨識: only the pinned files are kept, what is read keeps its places and spaces, and
Windows' reading stands whenever the other one cannot say."""
from __future__ import annotations

import hashlib
import io
import re
import threading
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import fine_text as ft
import fine_text_worker as worker
import screen_capture as sc
import screen_text


def _line(text: str, x: float = 0, y: float = 0, size: float = 20) -> list[Any]:
    return [(ch, (x + i * size, y, x + (i + 1) * size, y + size)) for i, ch in enumerate(text)]


class _Web:
    """Stands in for the network."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, answers: dict[str, bytes]) -> None:
        self.asked: list[str] = []

        class Opener:
            def open(_self, request: Any, timeout: float) -> Any:
                self.asked.append(request.full_url)
                return io.BytesIO(answers[request.full_url])

        monkeypatch.setattr(ft.urllib.request, "build_opener", lambda *_: Opener())


def _pin(name: str, body: bytes) -> ft.Pinned:
    return ft.Pinned(name, f"https://example.test/{name}", len(body), hashlib.sha256(body).hexdigest())


def test_every_file_is_pinned_to_the_official_source() -> None:
    for file in (*ft.FILES, ft.CAREFUL):
        assert re.match(r"https://(files\.pythonhosted\.org/packages/|huggingface\.co/PaddlePaddle/[\w.-]+/resolve/[0-9a-f]{40}/)", file.url)
        assert re.fullmatch(r"[0-9a-f]{64}", file.sha256) and file.size > 0


def test_a_file_that_is_not_the_pinned_one_is_not_kept(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    good = _pin("a", b"x" * 100)
    for body in (b"y" * 100, b"x" * 99, b"x" * 101):
        _Web(monkeypatch, {good.url: body})
        with pytest.raises(ft.InstallError):
            ft.fetch(good, tmp_path / "a", lambda _n: None, threading.Event())
        assert not (tmp_path / "a").exists()
    _Web(monkeypatch, {good.url: b"x" * 100})
    counted: list[int] = []
    ft.fetch(good, tmp_path / "a", counted.append, threading.Event())
    assert (tmp_path / "a").read_bytes() == b"x" * 100 and sum(counted) == 100


def test_a_download_never_leaves_https() -> None:
    request = ft.urllib.request.Request("https://example.test/a")
    with pytest.raises(ft.urllib.error.URLError):
        ft._HttpsOnly().redirect_request(request, None, 302, "", {}, "http://example.test/a")
    assert ft._HttpsOnly().redirect_request(request, None, 302, "", {}, "https://cdn.example.test/a")


def _wheel(names: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, body in names.items():
            archive.writestr(name, body)
    return out.getvalue()


def test_a_package_unpacks_into_its_folder_only(tmp_path: Path) -> None:
    (tmp_path / "ok.whl").write_bytes(_wheel({"numpy/a.py": b"1", "numpy/tests/b.py": b"2", "numpy/c.pyi": b"3"}))
    ft.unpack(tmp_path / "ok.whl", tmp_path / "lib")
    assert [p.name for p in (tmp_path / "lib").rglob("*") if p.is_file()] == ["a.py"]
    (tmp_path / "bad.whl").write_bytes(_wheel({"../out.py": b"1"}))
    with pytest.raises(ft.InstallError):
        ft.unpack(tmp_path / "bad.whl", tmp_path / "lib")
    assert not (tmp_path / "out.py").exists()


def _installer(monkeypatch: pytest.MonkeyPatch, base: Path, starts: bool = True) -> tuple[ft.FineText, _Web]:
    bodies = {
        "onnxruntime.whl": _wheel({"onnxruntime/a.py": b"1"}), "numpy.whl": _wheel({"numpy/a.py": b"1"}),
        "det.onnx": b"d", "rec.onnx": b"r", "rec.yml": b"y", ft.CAREFUL.name: b"careful",
    }
    files = tuple(_pin(name, body) for name, body in bodies.items())
    monkeypatch.setattr(ft, "FILES", files[:-1])
    monkeypatch.setattr(ft, "CAREFUL", files[-1])
    monkeypatch.setattr(ft, "supported", lambda: True)
    monkeypatch.setattr(ft.FineText, "_start", lambda self, folder, careful=False: starts)
    web = _Web(monkeypatch, {f.url: bodies[f.name] for f in files})
    chosen = ["windows"]
    return ft.FineText(lambda: base, lambda: chosen[0], lambda name: chosen.__setitem__(0, name)), web


def _finish(fine: ft.FineText) -> dict[str, Any]:
    assert fine._installer is not None
    fine._installer.join(10)
    return fine.status()


def test_installing_and_removing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fine, web = _installer(monkeypatch, tmp_path)
    assert not fine.installed() and web.asked == []  # nothing is fetched unasked
    (tmp_path / "fine_text" / ".part-1").mkdir(parents=True)  # a download that was cut off
    fine.install()
    state = _finish(fine)
    assert state["installed"] == ["small"] and not state["error"] and not state["step"]
    assert state["chosen"] == "small"  # who downloads it wants to use it
    assert [p.name for p in (tmp_path / "fine_text").iterdir()] == [ft.VERSION]
    assert (fine.folder / "lib" / "numpy" / "a.py").is_file() and not list(fine.folder.glob("*.whl"))
    assert fine.takes(3840, 2160) and not fine.takes(7680, 2160)  # a whole 4K screen, not two
    fine._get_choice = lambda: "windows"  # picked in Settings
    assert not fine.takes(100, 100) and fine.status()["chosen"] == "windows"
    fine._get_choice = lambda: ft.SMALL
    assert not fine.remove()["installed"] and list((tmp_path / "fine_text").iterdir()) == []


def test_the_larger_model_comes_on_top_of_the_small_one(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fine, web = _installer(monkeypatch, tmp_path)
    sizes = fine.status()["sizes"]
    assert sizes["medium"] == sizes["small"] + len(b"careful")
    fine.install("medium")  # with all it needs
    state = _finish(fine)
    assert state["installed"] == ["small", "medium"] and state["chosen"] == "medium" and len(web.asked) == 6
    assert fine._wants_careful()
    assert fine.remove("medium")["installed"] == ["small"] and fine.takes(10, 10) and not fine._wants_careful()
    web.asked.clear()
    assert fine.status()["sizes"]["medium"] == len(b"careful")
    fine.install("medium")
    assert _finish(fine)["installed"] == ["small", "medium"] and len(web.asked) == 1
    assert fine.remove("small")["installed"] == [] and list((tmp_path / "fine_text").iterdir()) == []
    fine.install("nonsense")
    assert not fine.status()["step"]


def test_a_larger_model_that_does_not_run_leaves_the_small_one(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fine, _web = _installer(monkeypatch, tmp_path)
    fine.install()
    _finish(fine)
    monkeypatch.setattr(ft.FineText, "_start", lambda self, folder, careful=False: not careful)
    fine.install("medium")
    state = _finish(fine)
    assert state["installed"] == ["small"] and state["error"] and state["target"] == "medium" and state["chosen"] == "small"


def test_only_lines_in_doubt_are_read_again(monkeypatch: pytest.MonkeyPatch) -> None:
    reader = object.__new__(worker.Reader)
    reader.careful, asked = object(), []

    def again(piece: Any, model: Any = None) -> Any:
        assert model is reader.careful
        asked.append(piece)
        return ([("新", 0.5)], 0.3 if piece == "icon" else 0.9)

    monkeypatch.setattr(reader, "recognize", again)
    lines = [(name, True, [("舊", 0.5)], sure, (0, 0, 1, 1)) for name, sure in (("ok", 0.99), ("b", 0.9), ("a", 0.6), ("icon", 0.7))]
    found = list(lines)
    reader.read_again(found)
    assert asked == ["a", "icon", "b"]  # the least sure first
    assert [f[2][0][0] for f in found] == ["舊", "新", "新", "舊"]
    monkeypatch.setattr(worker, "CAREFUL_BUDGET_S", -1.0)
    asked.clear()
    reader.read_again(list(lines))
    assert asked == []
    assert worker.READ_BUDGET_S + worker.CAREFUL_BUDGET_S < ft.READ_TIMEOUT_S


def test_what_does_not_run_here_is_not_installed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fine, _web = _installer(monkeypatch, tmp_path, starts=False)
    fine.install()
    state = _finish(fine)
    assert not state["installed"] and "Visual C++" in state["error"]
    assert list((tmp_path / "fine_text").iterdir()) == []


def test_a_cancelled_or_failed_download_leaves_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fine, _web = _installer(monkeypatch, tmp_path)

    def stopped(*_args: Any) -> None:
        fine._stop.set()
        raise ft.Cancelled

    monkeypatch.setattr(ft, "fetch", stopped)
    fine.install()
    assert _finish(fine)["error"] == ""

    def offline(*_args: Any) -> None:
        raise ft.urllib.error.URLError("no route")

    monkeypatch.setattr(ft, "fetch", offline)
    fine.install()
    state = _finish(fine)
    assert "網路" in state["error"] and not state["installed"]
    assert list((tmp_path / "fine_text").iterdir()) == []


def test_windows_reading_stands_when_the_other_cannot_say(monkeypatch: pytest.MonkeyPatch) -> None:
    windows, fine = [_line("我叁加过许多^")], [_line("我参加过许多人")]
    assert ft.better_reading(windows, fine) is fine
    assert ft.better_reading(windows, None) is windows and ft.better_reading(windows, []) is windows
    korean = [_line("안녕하세요")]
    assert ft.better_reading(korean, fine) is korean

    class Fine:
        def __init__(self, lines: Any) -> None:
            self.read = lambda _image: lines

    def no_language(_image: Any) -> Any:
        raise screen_text.OcrUnavailable

    monkeypatch.setattr(ft, "read_lines", no_language)
    assert ft.read_best(None, Fine(fine)) is fine  # type: ignore[arg-type]
    for other in (None, Fine(None)):
        with pytest.raises(screen_text.OcrUnavailable):
            ft.read_best(None, other)  # type: ignore[arg-type]


def test_a_page_that_takes_too_long_is_given_up_early() -> None:
    assert not worker.too_slow(0, 100_000, 5) and not worker.too_slow(9_000, 100_000, 5)
    assert worker.too_slow(10_000, 100_000, 1.0) and not worker.too_slow(10_000, 100_000, 0.5)
    # Before the caller stops waiting, and the process with it.
    assert worker.READ_BUDGET_S < ft.READ_TIMEOUT_S


def test_words_keep_their_spaces_and_places() -> None:
    chars = [(ch, 10.0 + i * 10) for i, ch in enumerate("共 10 個Save it")]
    words = worker.split_words(chars, 130, 24)
    assert [w for w, _a, _b in words] == ["共", "10", "個", "Save", "it"]
    assert all(a <= b for _w, a, b in words) and words[0][1] == 0 and words[-1][2] == 130
    line = [(w, (a, 0.0, b, 24.0)) for w, a, b in words]
    assert screen_text.join_words(line) == "共 10 個Save it"
    assert worker.split_words([], 100, 20) == []


def test_two_pieces_of_a_line_stay_one_line() -> None:
    left, right, below = (0.0, 0.0, 64.0, 24.0), (56.0, 2.0, 90.0, 25.0), (0.0, 20.0, 80.0, 44.0)
    parted = worker.part_neighbours([right, below, left])
    assert (0.0, 0.0, 60.0, 24.0) in parted and (60.0, 2.0, 90.0, 25.0) in parted and below in parted
    rows = screen_text.reading_order([[("言", parted[2])], [("选择语", parted[0])]])
    assert screen_text.lines_text(rows) == "选择语言"


def test_the_models_characters_are_read_from_its_file() -> None:
    text = "PostProcess:\n  character_dict:\n  - '!'\n  - ''''\n  - \\\n  - a\n  - \"\\u3000\"\n  - \"\\U0001F6B2\"\n  - 人\nOther: 1\n"
    assert worker.read_characters(text) == ["!", "'", "\\", "a", "\u3000", "\U0001f6b2", "人"]


def test_usage_reports_are_off_before_the_engine_loads() -> None:
    source = Path(worker.__file__).read_text(encoding="utf-8")
    assert source.index('os.environ["ORT_DISABLE_TELEMETRY"] = "1"') < source.index("import onnxruntime")
    assert "ort.disable_telemetry_events()" in source
    # Another version may report another way: look at its Privacy.md, then change this.
    assert any("/onnxruntime-1.32.0-" in f.url for f in ft.FILES)


def test_private_text_of_either_reading_counts() -> None:
    from private_text import find_private

    (phone,) = find_private([_line("0912345678", x=100)])
    (other,) = find_private([_line("a@b.tw", y=60)])
    partly = phone[2:]
    merged = sc.merge_found([partly], [phone, other])
    assert len(merged) == 2
    assert sc.private_boxes(merged, (0, 0, 500, 200), [], 0)[0][:3:2] in ((100, 300), (100, 301))
    assert sc.merge_found([], [phone]) == [phone]


class _Fine:
    def __init__(self, lines: Any) -> None:
        self.asked, self.lines = 0, lines

    def takes(self, _w: int, _h: int) -> bool:
        return True

    def read(self, _picture: Any) -> Any:
        self.asked += 1
        return self.lines


def _picker(monkeypatch: pytest.MonkeyPatch, fine: _Fine) -> sc.RegionPicker:
    picker = sc.RegionPicker(lambda: None, fine=fine)  # type: ignore[arg-type]
    picker._form = object()
    picker._box = picker._read_box = (0, 0, 400, 100)
    picker._editing = True
    picker._lines = [_line("我叁加")]
    monkeypatch.setattr(picker, "_local_bounds", lambda: (0, 0, 400, 100))
    monkeypatch.setattr(picker, "_cut_beside", lambda *_: object())
    monkeypatch.setattr(picker, "_draw_panel", lambda: None)
    monkeypatch.setattr(picker, "_invalidate", lambda _r: None)
    monkeypatch.setattr(picker, "_post", lambda fn: fn())

    class Now:
        def __init__(self, target: Any, **_kwargs: Any) -> None:
            self.start = target

    monkeypatch.setattr(sc.threading, "Thread", Now)
    return picker


def test_the_better_reading_takes_the_first_ones_place(monkeypatch: pytest.MonkeyPatch) -> None:
    fine = _Fine([_line("我参加")])
    picker = _picker(monkeypatch, fine)
    picker._mark_words()
    assert picker._text == "我叁加"
    picker._refine()
    assert picker._text == "我参加" and picker._refining is None
    picker._refine()
    assert fine.asked == 1  # once for a box

    picker = _picker(monkeypatch, _Fine(None))
    picker._mark_words()
    picker._refine()
    assert picker._text == "我叁加"


def test_a_reading_is_given_up_once_the_box_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    picker = _picker(monkeypatch, _Fine(None))
    read: list[sc.Rect] = []
    first = picker._box
    assert first is not None
    other = (first[0], first[1], first[2] + 40, first[3])

    def reading(_picture: object, wanted: Callable[[], bool]) -> list[object]:
        assert picker._box is not None and wanted()
        read.append(picker._box)
        if len(read) == 1:
            picker._box = other  # dragged on meanwhile
        if not wanted():
            raise screen_text.NotWanted
        return [_line("我参加")]

    picker._read_lines = reading
    picker._read_box = None
    picker._read_words()
    assert read == [first, other]  # the newest one is read instead
    assert picker._read_box == other and picker._reading is None


def test_a_picture_that_cannot_be_copied_leaves_the_first_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    picker = _picker(monkeypatch, _Fine([_line("我参加")]))

    def fail(*_: object) -> None:
        raise OSError("no memory")

    monkeypatch.setattr(picker, "_cut_beside", fail)
    picker._mark_words()
    picker._refine()
    assert picker._text == "我叁加" and picker._refining is None


def test_selected_words_are_not_changed_under_the_user(monkeypatch: pytest.MonkeyPatch) -> None:
    picker = _picker(monkeypatch, _Fine([_line("我参加")]))
    picker._mark_words()
    picker._selected = (0, 2)
    picker._refine()
    assert picker._text == "我叁加" and picker._selected == (0, 2)


def test_a_box_that_still_moves_is_not_read_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    fine = _Fine([_line("我参加")])
    picker = _picker(monkeypatch, fine)
    picker._drag = ("size", (0, 0), None, "e")
    picker._refine()
    picker._drag, picker._read_box = None, (0, 0, 300, 100)
    picker._refine()
    assert fine.asked == 0
