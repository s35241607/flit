"""The documents keep up with the code: every module is in the file trees, and every key of
the capture panel is where users look for it. Read from the sources (importing app.py needs
pywebview)."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

import screen_capture as sc

APP = Path(__file__).resolve().parents[1]
ROOT = APP.parent
SRC = APP / "ui_src" / "src"

pytestmark = pytest.mark.skipif(not (ROOT / "AGENTS.md").exists(), reason="an installed copy has no documents")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_every_module_is_in_the_file_trees() -> None:
    modules = [f.name for f in APP.glob("*.py")]
    agents, readme = _read(ROOT / "AGENTS.md"), _read(ROOT / "README.md")
    assert [m for m in modules if f"── {m} " not in readme] == []
    assert [m for m in modules if f"── {m} " not in agents] == []
    compiled = re.search(r"python -m py_compile (.+)", agents)
    assert compiled and sorted(compiled.group(1).split()) == sorted(modules)
    parts = [f for d in ("components", "utils") for f in (SRC / d).glob("*.*")]
    assert [f.name for f in parts if f.name not in agents] == []
    assert [f.stem for f in (SRC / "composables").glob("*.ts") if f.stem not in agents] == []


def test_the_capture_panels_keys_are_documented() -> None:
    source = _read(APP / "screen_capture.py")
    keys = {k for k, _name in re.findall(r'"([A-Z])": "(\w+)"', source.split("command = {", 2)[-1].split("}.get(key)")[0])}
    assert {"R", "L", "N", "H", "C"} <= keys
    readme = _read(ROOT / "README.md").split("**框選畫面**", 1)[1].split("\n**", 1)[0]
    shown = _read(SRC / "components" / "ShortcutsHelp.vue").split("title: '框選畫面'", 1)[1].split("title: '切換視窗'", 1)[0]
    assert [k for k in sorted(keys) if f"`{k}`" not in readme] == []
    assert [k for k in sorted(keys) if f"['{k}']" not in shown] == []


def test_everything_the_panel_offers_is_handled() -> None:
    """app.py answers each action and question; the last one of each opens another row or
    the main window."""
    tree = ast.parse(_read(APP / "app.py"))
    run = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_run_capture_action")
    prompts = next(
        n.value for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "CAPTURE_CARD_PROMPTS"
    )
    assert isinstance(prompts, ast.Dict)
    handled = {n.value for part in (run, *prompts.keys) if part for n in ast.walk(part) if isinstance(n, ast.Constant)}
    offered = {name for name, _label, _icon in (*sc.ACTIONS, *sc.QUESTIONS)} - {"own", "speak", "copy"}
    assert {f"__cap_{name}__" for name in offered} <= handled
    assert all(name in sc.TOOL_HINTS for name, _label, _icon in (*sc.ACTIONS, *sc.QUESTIONS))
    assert all(tool in sc.TOOL_HINTS and tool in sc.TOOL_HINT_ON for tool in sc.TOOLS)


def test_every_global_hotkey_is_introduced() -> None:
    """The README's table, F1 and what install.ps1 prints name the same hotkeys."""
    import storage

    keys = [storage.DEFAULT_SETTINGS[k] for k in ("hotkey", "translateHotkey", "captureHotkey", "switchHotkey")]
    installer, readme = _read(ROOT / "install.ps1"), _read(ROOT / "README.md")
    assert [k for k in keys if f"'  {k} " not in installer] == []
    assert [k for k in keys if f"| `{k.replace('+', ' + ')}` |" not in readme] == []
