r"""The steps of install.ps1 that need Flit's own code. Run from app\ with the venv's
python (the installer does):

    python install_support.py migrate          -> copied | none | present | failed: <reason>
    python install_support.py autostart on|off|keep -> on | off
    python install_support.py engines          -> "+ name" / "- name" per engine, then ready | none

Output is ASCII: PowerShell decodes it with the console code page.
"""

from __future__ import annotations

import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PYTHONW = APP_DIR / ".venv" / "Scripts" / "pythonw.exe"
LAUNCHER = APP_DIR / "launcher.py"


def migrate() -> str:
    import storage

    return storage.migrate_legacy_data()


def autostart(on: bool | None) -> str:
    """None keeps what the user chose (an update)."""
    import hotkey

    # The old entry starts the removed plugin copy: replace it whatever is asked for.
    hotkey.retire_legacy_startup(PYTHONW, LAUNCHER)
    if on is None:
        on = hotkey.get_startup_enabled()
    return "on" if hotkey.set_startup_enabled(on, PYTHONW, LAUNCHER) else "off"


def engines() -> list[str]:
    from agy_bridge import find_agy_executable
    from engines import find_claude_executable, find_codex_executable

    found = {
        "Antigravity CLI (agy)": find_agy_executable(),
        "Claude Code": find_claude_executable(),
        "Codex": find_codex_executable(),
    }
    lines = [f"{'+' if path else '-'} {name}" for name, path in found.items()]
    lines.append("ready" if any(found.values()) else "none")
    return lines


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "migrate":
        print(migrate())
    elif cmd == "autostart" and len(argv) > 2 and argv[2] in ("on", "off", "keep"):
        print(autostart(None if argv[2] == "keep" else argv[2] == "on"))
    elif cmd == "engines":
        print("\n".join(engines()))
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
