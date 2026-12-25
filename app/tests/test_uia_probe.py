"""The selection hotkey's UI Automation probe runs beside the Ctrl+C capture. pythonnet
keeps the GIL for the whole of a .NET property get (a 200 ms property held another
thread for 192 ms; the same read through PropertyInfo.GetValue, a method, for 6 ms), so
a property that crosses into the target app froze the capture until the app answered.
These tests keep every such read a method call."""
from __future__ import annotations

import ast
import inspect
import textwrap

import hotkey

# Properties that ask the target app (UIA client properties): read them through
# GetCurrentPropertyValue or PropertyInfo.GetValue instead.
CROSS_PROCESS = {"Current", "Cached", "FocusedElement", "CachedParent", "CachedChildren"}


def _attribute_reads(fn: object) -> set[str]:
    tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))  # comments are not in the tree
    return {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}


def test_focus_probe_reads_nothing_across_processes_as_a_property() -> None:
    assert not (_attribute_reads(hotkey._uia_focus_probe) & CROSS_PROCESS)


def test_focus_probe_reads_the_focused_element_through_a_method() -> None:
    reads = _attribute_reads(hotkey._uia_focus_probe)
    assert {"GetProperty", "GetValue", "GetCurrentPropertyValue"} <= reads
