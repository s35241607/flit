"""The file types a reply can be saved as (app.py save_text_file): the backend's list and
the page's (utils/codeBlock.ts) agree, and neither holds a type Windows runs or merges on
a double click without an editor in between. Read from the sources: importing app.py
needs pywebview."""

from __future__ import annotations

import ast
import re
from pathlib import Path

APP = Path(__file__).resolve().parents[1]

# Run, installed or merged straight from Explorer (no editor opens first).
NEVER = {
    ".exe", ".com", ".scr", ".pif", ".cpl", ".msi", ".msc", ".lnk", ".url", ".vbs",
    ".vbe", ".jse", ".wsf", ".wsh", ".hta", ".reg", ".jar", ".chm", ".sct", ".scf",
    ".inf", ".application", ".gadget", ".psc1", ".ps1xml", ".appref-ms", ".library-ms",
}


def _code_file_types() -> dict[str, str]:
    tree = ast.parse((APP / "app.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == "CODE_FILE_TYPES":
            return ast.literal_eval(node.value)
    raise AssertionError("CODE_FILE_TYPES not found in app.py")


def _page_extensions() -> set[str]:
    source = (APP / "ui_src" / "src" / "utils" / "codeBlock.ts").read_text(encoding="utf-8")
    table = source.split("const EXTENSIONS", 1)[1].split("}", 1)[0]
    return {"." + ext for ext in re.findall(r":\s*'([a-z0-9+]+)'", table)}


# Saved by other buttons too (export, CSV), so listed apart from the code types.
OTHER_TYPES = {".md", ".json", ".csv"}


def test_page_and_backend_list_the_same_code_types():
    assert _page_extensions() == set(_code_file_types()) | OTHER_TYPES


def test_no_type_that_runs_without_an_editor():
    allowed = set(_code_file_types()) | OTHER_TYPES
    assert not allowed & NEVER
    assert all(re.fullmatch(r"\.[a-z0-9]+", ext) for ext in allowed)
