from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable

from engines import _no_window_kwargs
from storage import get_plugins_dir

log = logging.getLogger("flit")

EXAMPLE_PLUGIN_FILENAME = "sysinfo_plugin.py"
EXAMPLE_PLUGIN_SOURCE = '''"""Flit 外部 Python Plugin 範例。

將任意 .py 檔案放進此 plugins/ 資料夾（檔名勿以 _ 開頭），於設定點「重新載入」即可用 /指令 呼叫。
也支援放入 .json 檔案定義 prompt / snippet 擴充包。

必要介面：
- PLUGIN: dict，包含 cmd、name、description、usage（選填 id）
- run(arg: str) -> dict | str:
    回傳 str 或結構化 dict：
    {
        "title": "標題",
        "subtitle": "副標（選填）",
        "items": [
            {"label": "欄位", "value": "內容", "mono": True, "copyable": True}
        ],
        "primaryCopy": "自動 / 主要複製值（選填）",
    }
"""

from __future__ import annotations

import os
import platform
import socket

PLUGIN = {
    "id": "ext-sysinfo",
    "cmd": "sys",
    "name": "本機環境資訊",
    "description": "查詢主機名稱、區網 IP 與系統 Proxy 設定",
    "usage": "/sys",
}


def _get_local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return socket.gethostbyname(socket.gethostname())


def run(arg: str) -> dict:
    host = socket.gethostname()
    ip = _get_local_ip()
    proxy = (
        os.environ.get("HTTPS_PROXY")
        or os.environ.get("https_proxy")
        or os.environ.get("HTTP_PROXY")
        or os.environ.get("http_proxy")
        or "未設定"
    )
    items = [
        {"label": "主機名稱 (Hostname)", "value": host, "mono": True},
        {"label": "區網 IPv4", "value": ip, "mono": True},
        {"label": "HTTP(S) Proxy", "value": proxy, "mono": True},
        {"label": "作業系統 / Python", "value": f"{platform.system()} {platform.release()} / Python {platform.python_version()}", "mono": True},
    ]
    if arg.strip():
        items.append({"label": "傳入參數", "value": arg.strip(), "mono": True})
    return {
        "title": "本機環境資訊（Python Plugin）",
        "subtitle": host,
        "kind": "plugin",
        "items": items,
        "primaryCopy": ip,
    }
'''


RUNNER = Path(__file__).with_name("plugin_runner.py")
META_TIMEOUT_S = 8
RUN_TIMEOUT_S = 15


def _python_exe() -> str:
    # pythonw has no console streams; prefer the console python next to it for pipes.
    exe = Path(sys.executable)
    console = exe.with_name("python.exe")
    return str(console if console.exists() else exe)


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _command(raw: Any) -> str:
    """What is typed after "/": one word, since a space starts the argument."""
    return "-".join(str(raw or "").strip().lstrip("/").lower().split())


def _result_items(raw: Any) -> list[dict[str, Any]]:
    """A plugin's result rows as the page draws them: it calls string methods on every
    value, and a plugin may well return a number or a bare list of lines."""
    items: list[dict[str, Any]] = []
    for item in raw if isinstance(raw, list) else []:
        row = dict(item) if isinstance(item, dict) else {"value": item}
        value = row.get("value")
        if isinstance(value, (dict, list)):
            row["value"] = json.dumps(value, ensure_ascii=False, indent=2)
        else:
            row["value"] = "" if value is None else str(value)
        row["label"] = "" if row.get("label") is None else str(row["label"])
        for key in ("codeLang", "badge", "badgeTone", "swatch"):
            if row.get(key) is not None:
                row[key] = str(row[key])
        items.append(row)
    return items


class PluginManager:
    """Discovers and executes user-installed external plugins from <data_dir>/plugins/.

    Python plugins never run inside this process: each metadata read and each run is a
    separate `python -I plugin_runner.py` with a timeout, and only files whose SHA-256
    the user trusted (Settings → 斜線指令 → 外掛) are executed at all.
    """

    def __init__(
        self,
        get_trusted: Callable[[], dict[str, str]],
        set_trusted: Callable[[dict[str, str]], None],
    ) -> None:
        self._get_trusted = get_trusted
        self._set_trusted = set_trusted
        self._lock = threading.Lock()
        self._py_entries: dict[str, tuple[Path, str]] = {}  # id -> (path, trusted sha256)
        self._meta_cache: dict[tuple[str, str], dict[str, Any]] = {}  # (path, sha256) -> meta

    def _runner(self, args: list[str], timeout: float) -> dict[str, Any]:
        try:
            proc = subprocess.run(
                [_python_exe(), "-I", str(RUNNER), *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                cwd=str(get_plugins_dir()),
                **_no_window_kwargs(),
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": f"外掛執行超過 {timeout:g} 秒，已中止"}
        except (OSError, ValueError) as exc:  # ValueError: a NUL character in the argument
            return {"ok": False, "error": f"無法啟動外掛程序：{exc}"}
        try:
            data = json.loads(proc.stdout or "")
            return data if isinstance(data, dict) else {"ok": False, "error": "外掛回傳格式錯誤"}
        except ValueError:
            tail = (proc.stderr or "").strip().splitlines()[-3:]
            return {"ok": False, "error": "外掛沒有回傳結果" + (f"：{' / '.join(tail)}" if tail else "")}

    def discover(self) -> list[dict[str, Any]]:
        plugins_dir = get_plugins_dir()
        new_entries: dict[str, tuple[Path, str]] = {}
        found: list[dict[str, Any]] = []
        used: set[str] = set()

        for path in sorted(plugins_dir.iterdir()):
            if not path.is_file() or path.name.startswith(("_", ".")):
                continue
            if path.suffix.lower() == ".py":
                entries = [self._load_python_plugin(path)]
            elif path.suffix.lower() == ".json":
                entries = self._load_json_plugin(path)
            else:
                continue
            for i, entry in enumerate(entries):
                # A plugin made from a copy of another often keeps its id: the command of
                # one then ran the other.
                if entry["id"] in used:
                    entry["id"] = f"ext-{path.name}-{i}"
                used.add(entry["id"])
                if entry["runtime"] == "python" and not entry["error"]:
                    new_entries[entry["id"]] = (path, entry["sha256"])
            found.extend(entries)

        with self._lock:
            self._py_entries = new_entries
        return found

    def _load_python_plugin(self, path: Path) -> dict[str, Any]:
        stem = path.stem
        entry: dict[str, Any] = {
            "id": f"ext-py-{stem}",
            "cmd": stem.lower(),
            "name": path.name,
            "description": "",
            "usage": f"/{stem.lower()}",
            "runtime": "python",
            "fileName": path.name,
            "filePath": str(path),
            "error": None,
        }
        try:
            sha = file_sha256(path)
        except OSError as exc:
            entry["error"] = f"無法讀取：{exc}"
            return entry
        entry["sha256"] = sha
        trusted_map = self._get_trusted()
        try:
            resolved_key = str(path.resolve())
        except OSError:
            resolved_key = str(path)
        if trusted_map.get(str(path)) != sha and trusted_map.get(resolved_key) != sha:
            # Never import an untrusted file, not even to read its PLUGIN metadata.
            entry["untrusted"] = True
            entry["error"] = "尚未信任：確認來源後按「信任」才會執行（檔案內容變更後需重新信任）"
            return entry

        cache_key = (resolved_key, sha)
        with self._lock:
            meta = self._meta_cache.get(cache_key)
        if meta is None:
            res = self._runner(["meta", str(path)], META_TIMEOUT_S)
            meta = res.get("meta") if res.get("ok") else None
            if not isinstance(meta, dict):
                entry["error"] = f"載入失敗：{res.get('error') or '未知錯誤'}"
                log.warning("Failed to load plugin %s: %s", path.name, entry["error"])
                return entry
            with self._lock:
                if len(self._meta_cache) > 128:
                    self._meta_cache.clear()
                self._meta_cache[cache_key] = meta
        cmd = _command(meta.get("cmd"))
        if not cmd:
            entry["error"] = "載入失敗：PLUGIN['cmd'] 不可為空"
            return entry
        pid = str(meta.get("id") or "").strip() or entry["id"]
        entry.update(
            {
                "id": pid,
                "cmd": cmd,
                "name": str(meta.get("name") or cmd).replace("／", " / ").strip(),
                "description": str(meta.get("description") or "").replace("／", " / ").strip(),
                "usage": str(meta.get("usage") or f"/{cmd}").strip(),
            }
        )
        return entry

    def trust(self, file_path: str) -> dict[str, Any]:
        """Trust the current contents of one .py file inside the plugins folder."""
        plugins_dir = get_plugins_dir().resolve()
        try:
            path = Path(file_path).resolve()
        except OSError:
            return {"ok": False, "error": "路徑無效"}
        if path.parent != plugins_dir or path.suffix.lower() != ".py" or not path.is_file():
            return {"ok": False, "error": "只能信任外掛資料夾內的 .py 檔案"}
        trusted = dict(self._get_trusted())
        trusted[str(path)] = file_sha256(path)
        self._set_trusted(trusted)
        log.info("plugin trusted: %s", path.name)
        return {"ok": True, "plugins": self.discover()}

    def _load_json_plugin(self, path: Path) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))  # (Notepad may add a BOM)
            entries = raw if isinstance(raw, list) else [raw]
            for idx, entry in enumerate(entries):
                if not isinstance(entry, dict):
                    continue
                cmd = _command(entry.get("cmd"))
                if not cmd:
                    continue
                kind = str(entry.get("kind", "snippet")).strip().lower()
                if kind not in ("prompt", "snippet"):
                    kind = "snippet"
                results.append(
                    {
                        "id": str(entry.get("id") or f"ext-json-{path.stem}-{idx}"),
                        "cmd": cmd,
                        "name": str(entry.get("name") or cmd).replace("／", " / ").strip(),
                        "description": str(entry.get("description") or "").replace("／", " / ").strip(),
                        "usage": str(entry.get("usage") or f"/{cmd}").strip(),
                        "runtime": "json",
                        "kind": kind,
                        "presetId": str(entry.get("presetId") or "casual").strip(),
                        "template": str(entry.get("template") or ""),
                        "autoCopy": bool(entry.get("autoCopy", True)),
                        "fileName": path.name,
                        "filePath": str(path),
                        "error": None,
                    }
                )
        except Exception as exc:
            log.warning("Failed to load JSON plugin %s: %s", path.name, exc)
            results.append(
                {
                    "id": f"ext-json-{path.stem}",
                    "cmd": path.stem.lower(),
                    "name": path.name,
                    "description": f"JSON 格式錯誤：{exc}",
                    "usage": f"/{path.stem.lower()}",
                    "runtime": "json",
                    "fileName": path.name,
                    "filePath": str(path),
                    "error": str(exc),
                }
            )
        return results

    def run_python_plugin(self, plugin_id: str, arg: str = "") -> dict[str, Any]:
        with self._lock:
            entry = self._py_entries.get(plugin_id)
        if entry is None:
            self.discover()
            with self._lock:
                entry = self._py_entries.get(plugin_id)
        if entry is None:
            return {"ok": False, "error": f"找不到外掛或尚未信任：{plugin_id}"}
        path, sha = entry
        try:
            if file_sha256(path) != sha:
                return {"ok": False, "error": f"「{path.name}」內容已變更，請到設定重新信任"}
        except OSError as exc:
            return {"ok": False, "error": f"無法讀取外掛：{exc}"}

        res = self._runner(["run", str(path), arg or ""], RUN_TIMEOUT_S)
        if not res.get("ok"):
            # The kind of error only: its message may quote what the user typed.
            log.warning("Plugin %s failed: %s", path.name, re.split("[:：]", str(res.get("error")))[0][:80])
            return {
                "ok": False,
                "error": str(res.get("error") or "外掛執行失敗"),
                "result": {
                    "title": f"外掛執行錯誤：{path.name}",
                    "kind": "plugin",
                    "items": [
                        {
                            "label": "錯誤",
                            "value": str(res.get("trace") or res.get("error") or "").strip(),
                            "mono": True,
                            "codeLang": "text",
                            "badge": "錯誤",
                            "badgeTone": "danger",
                        }
                    ],
                },
            }
        out = res.get("out")
        name = str(res.get("name") or path.stem)
        if isinstance(out, dict):
            result = {
                "title": str(out.get("title") or name),
                "subtitle": str(out.get("subtitle") or ""),
                "kind": str(out.get("kind") or "plugin"),
                "items": _result_items(out.get("items")),
                "primaryCopy": "" if out.get("primaryCopy") is None else str(out["primaryCopy"]),
            }
        else:
            text_val = "" if out is None else str(out)
            result = {
                "title": name,
                "kind": "plugin",
                "items": [{"label": "輸出結果", "value": text_val, "mono": True}],
                "primaryCopy": text_val,
            }
        return {"ok": True, "result": result}

    def create_example_plugin(self) -> dict[str, Any]:
        plugins_dir = get_plugins_dir()
        target = plugins_dir / EXAMPLE_PLUGIN_FILENAME
        if not target.exists():
            target.write_text(EXAMPLE_PLUGIN_SOURCE, encoding="utf-8")
        if target.read_text(encoding="utf-8") == EXAMPLE_PLUGIN_SOURCE:
            # Our own unmodified example: trusted on creation.
            trusted = dict(self._get_trusted())
            trusted[str(target)] = file_sha256(target)
            self._set_trusted(trusted)
        plugins = self.discover()
        return {"ok": True, "path": str(target), "plugins": plugins}

    def open_plugins_folder(self) -> dict[str, Any]:
        plugins_dir = get_plugins_dir()
        try:
            os.startfile(str(plugins_dir))
            return {"ok": True, "path": str(plugins_dir)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
