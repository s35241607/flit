"""Runs one external Python plugin in a separate process (see plugin_loader.py).

Usage: python -I plugin_runner.py meta <plugin.py>
       python -I plugin_runner.py run  <plugin.py> <arg>

Writes a single JSON object to stdout. Anything the plugin itself prints goes to
stderr, so it can never corrupt that result.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import traceback


def _load(path: str):  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("qc_external_plugin", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("無法建立 Python 模組規格")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    real_stdout = sys.stdout
    sys.stdout = sys.stderr
    try:
        mode, path = sys.argv[1], sys.argv[2]
        mod = _load(path)
        meta = getattr(mod, "PLUGIN", None)
        if not isinstance(meta, dict) or not callable(getattr(mod, "run", None)):
            raise ValueError("需定義 PLUGIN dict 與 run(arg) 函式")
        if mode == "meta":
            result: dict = {"ok": True, "meta": {k: ("" if v is None else str(v)) for k, v in meta.items()}}
        else:
            out = mod.run(sys.argv[3] if len(sys.argv) > 3 else "")
            result = {"ok": True, "name": str(meta.get("name") or ""), "out": out}
        # ASCII-only JSON: under `python -I` this pipe uses the ANSI code page (cp950 on
        # zh-TW Windows), not UTF-8, and the parent reads it as UTF-8.
        payload = json.dumps(result, ensure_ascii=True, default=str)
    except BaseException as exc:  # noqa: BLE001 - report everything, incl. SystemExit
        payload = json.dumps(
            {"ok": False, "error": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc(limit=4)},
            ensure_ascii=True,
        )
    real_stdout.write(payload)
    real_stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
