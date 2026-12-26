"""What a Claude Code session with computer access may never do, and what the user is
shown before anything else runs.

Pure logic (no pywebview, no Win32 calls), used in two places:

* ``deny_rules()`` builds the CLI's own ``permissions.deny`` list (sensitive folders and a
  few cmdlets), so the CLI refuses those calls before they reach Flit.
* ``evaluate()`` judges every ``can_use_tool`` request the CLI sends: a call in a blocked
  category is refused on the spot (no card), anything else waits for the user, labelled
  with what makes it risky.

This is a tripwire, not a boundary: a command the user allows runs with the user's full
rights, and text matching cannot see through every way of writing a command. What stops
a harmful command is the user reading it on the card.
"""
from __future__ import annotations

import os
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any

# The tools a session with computer access is started with (WebSearch joins when the
# preset also searches). system/init must report no other.
COMPUTER_TOOLS = ("Read", "Glob", "Grep", "Edit", "Write", "PowerShell")
FILE_WRITE_TOOLS = ("Edit", "Write")

# Longer commands are refused: nobody reads 6000 characters on a card.
MAX_COMMAND_CHARS = 6000
# How much of a file change the card shows.
PREVIEW_CHARS = 4000

# Blocked categories (keys reach the page, which words them).
BLOCK_ELEVATION = "elevation"
BLOCK_HIDDEN = "hidden-code"
BLOCK_NESTED = "nested-shell"
BLOCK_LOLBIN = "system-tool"
BLOCK_PERSISTENCE = "persistence"
BLOCK_DISK = "disk-power"
BLOCK_CREDENTIALS = "credentials"
BLOCK_ESCAPE = "escape"
BLOCK_SENSITIVE = "sensitive-path"
BLOCK_TOO_LONG = "too-long"
BLOCK_TOOL = "tool"
BLOCK_PATH_FORM = "path-form"
BLOCK_MALFORMED = "malformed"

# Risk labels on a card.
LABEL_NETWORK = "network"
LABEL_OUTSIDE = "outside"
LABEL_DELETE = "delete"
LABEL_INSTALL = "install"
LABEL_CONFIG = "config"

# What the model is told when Flit refuses a call by itself.
BLOCK_REASONS_FOR_MODEL = {
    BLOCK_ELEVATION: "it asks for administrator rights or another account",
    BLOCK_HIDDEN: "it runs code that cannot be read as written (encoded, generated or compiled)",
    BLOCK_NESTED: "it starts another shell (cmd, powershell, pwsh, wsl or bash)",
    BLOCK_LOLBIN: "it uses a system tool that is commonly abused to download or run code",
    BLOCK_PERSISTENCE: "it changes scheduled tasks, services, security or system settings",
    BLOCK_DISK: "it formats disks, removes backups or shuts the computer down",
    BLOCK_CREDENTIALS: "it touches saved passwords, keys or credentials",
    BLOCK_ESCAPE: "it runs something outside this session (WMI, remote sessions or background jobs)",
    BLOCK_SENSITIVE: "it touches a protected location (keys, credentials, browser data, start-up or Flit's own files)",
    BLOCK_TOO_LONG: "the command is too long for the user to review",
    BLOCK_TOOL: "this tool is not available in this session",
    BLOCK_PATH_FORM: (
        "the path is written in a form that hides where it leads (another computer's share, a device, "
        "an alternate data stream, an 8.3 short name or invisible characters); use the plain path"
    ),
    BLOCK_MALFORMED: "the request is missing the command, path or query it would act on",
}

# Characters that change how text looks without being seen: bidirectional controls,
# zero-width characters, the soft hyphen and the byte order mark. A command or path
# holding one can read differently on the card from what runs.
INVISIBLE_CHARS = re.compile("[\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")


@dataclass(frozen=True)
class Verdict:
    """``blocked`` with a category, or a request to show the user with risk labels."""

    blocked: bool
    category: str = ""
    labels: tuple[str, ...] = ()


# --------------------------------------------------------------------------- #
# Protected locations
# --------------------------------------------------------------------------- #

# Under the user's home: keys, cloud and tool credentials, Claude Code's own login.
_HOME_DIRS = (".ssh", ".aws", ".azure", ".kube", ".gnupg", ".claude", ".docker", ".config/gh")
_HOME_FILES = (".git-credentials", ".netrc", "_netrc", ".npmrc", ".pypirc")
_APPDATA_DIRS = (
    "Microsoft/Credentials", "Microsoft/Protect", "Microsoft/Crypto", "Microsoft/SystemCertificates",
    "Microsoft/Windows/Start Menu/Programs/Startup", "Mozilla/Firefox/Profiles", "Opera Software",
)
_LOCALAPPDATA_DIRS = (
    "Microsoft/Credentials", "Microsoft/Vault", "Google/Chrome/User Data", "Microsoft/Edge/User Data",
    "BraveSoftware/Brave-Browser/User Data", "Vivaldi/User Data", "Programs/Flit",
)
# Flit's data folder holds settings (DPAPI-wrapped API keys), history, plugins and the
# WebView2 profile; only its attachment scratch folder is shared with sessions.
_DATA_KEEP_OPEN = "scratch"
_DATA_KNOWN = ("settings.json", "history", "plugins", "webview", "flit.log", "launcher.log", "crash.log")


def _env_path(name: str) -> Path | None:
    value = os.environ.get(name, "").strip()
    return Path(value) if value else None


def _home() -> Path:
    return _env_path("USERPROFILE") or Path.home()


def _documents_dirs() -> list[Path]:
    """Where PowerShell looks for profiles: Documents, which OneDrive may have moved."""
    found = [_home() / "Documents"]
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        root = _env_path(var)
        if root:
            found.append(root / "Documents")
    return found


def _data_dir() -> Path | None:
    try:
        from storage import data_dir_path

        return Path(data_dir_path())
    except Exception:
        return None


def _program_dir() -> Path:
    """The folder Flit runs from (the installed copy, or this repository)."""
    return Path(__file__).resolve().parent


def protected_dirs() -> list[Path]:
    """Folders no session may read or change (files and commands alike)."""
    home = _home()
    dirs = [home / d for d in _HOME_DIRS]
    appdata = _env_path("APPDATA")
    if appdata:
        dirs += [appdata / d for d in _APPDATA_DIRS]
    local = _env_path("LOCALAPPDATA")
    if local:
        dirs += [local / d for d in _LOCALAPPDATA_DIRS]
    programdata = _env_path("PROGRAMDATA")
    if programdata:
        dirs += [programdata / "Microsoft/Windows/Start Menu/Programs/StartUp", programdata / "Microsoft/Crypto"]
    for docs in _documents_dirs():
        dirs += [docs / "PowerShell", docs / "WindowsPowerShell"]
    dirs.append(_program_dir())
    data = _data_dir()
    if data is not None:
        try:
            children = [p for p in data.iterdir() if p.name.lower() != _DATA_KEEP_OPEN] if data.is_dir() else []
        except OSError:
            children = []
        names = {p.name.lower() for p in children}
        dirs += children + [data / n for n in _DATA_KNOWN if n.lower() not in names]
    return dirs


def protected_files() -> list[Path]:
    home = _home()
    return [home / f for f in _HOME_FILES]


# Path forms. A path from the model or the CLI is judged as text before anything opens
# it: resolving `\\host\share\x` would make Flit itself connect to that computer (and
# offer the user's Windows sign-in to it) before the user has answered anything.
PATH_PLAIN = "plain"
PATH_LOCAL = "local"  # a long (\\?\C:\...) or admin-share (\\localhost\C$\...) local path
PATH_REMOTE = "remote"  # another computer's share
PATH_HIDDEN = "hidden"  # a stream, a device, an 8.3 short name, invisible characters

_DEVICE_NAME = re.compile(r"(con|prn|aux|nul|com[0-9\u00b9\u00b2\u00b3]|lpt[0-9\u00b9\u00b2\u00b3]|conin\$|conout\$|clock\$)(\..*)?")
# An 8.3 short name (GIT~1, PROGRA~1, REPORT~1.TXT): at most 8 characters with ~N, and
# at most 3 after the dot. Windows opens the long name it stands for.
_SHORT_NAME = re.compile(r"[^.~\\]{1,7}~[0-9]{1,7}(\.[^.\\]{0,3})?")
_LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1", "[::1]", "0:0:0:0:0:0:0:1")


def path_form(path: str | Path) -> tuple[str, str]:
    """``(form, path)``: how a path is written, decided on the text alone (no disk or
    network access). A local path in a long or admin-share form comes back rewritten as
    a plain one. Hidden forms open something other than what the text seems to name:
    ``.git::$INDEX_ALLOCATION\\hooks`` is ``.git\\hooks``, ``GIT~1`` can be ``.git``,
    ``file:x`` is a stream of ``file``."""
    text = str(path or "").strip().strip('"')
    if not text:
        return PATH_PLAIN, ""
    if any(ord(c) < 32 for c in text) or INVISIBLE_CHARS.search(text):
        return PATH_HIDDEN, text
    t = text.replace("/", "\\")
    form = PATH_PLAIN
    low = t.lower()
    if low.startswith(("\\\\?\\unc\\", "\\??\\unc\\", "\\\\.\\unc\\")):
        t = "\\\\" + t[8:]
    elif low.startswith(("\\\\?\\", "\\\\.\\", "\\??\\")):
        t = t[4:]
        if not re.match(r"[a-z]:(\\|$)", t.lower()):
            return PATH_HIDDEN, text  # a device, a volume GUID, a pipe
        form = PATH_LOCAL
    if t.startswith("\\\\"):
        parts = t[2:].split("\\")
        host = parts[0].lower()
        share = parts[1].lower() if len(parts) > 1 else ""
        this_pc = os.environ.get("COMPUTERNAME", "").lower()
        drive = re.fullmatch(r"([a-z])\$", share)
        if (host in _LOOPBACK_HOSTS or (this_pc and host == this_pc)) and drive:
            t = drive.group(1) + ":\\" + "\\".join(parts[2:])
            form = PATH_LOCAL
        else:
            return PATH_REMOTE, text
    # A colon anywhere but after a drive letter names a stream (file:x, dir::$INDEX_ALLOCATION).
    if ":" in t[2:] or (":" in t[:2] and not re.match(r"[a-zA-Z]:", t)):
        return PATH_HIDDEN, text
    # Drive-relative path (C:foo without a slash) depends on a hidden per-drive cwd.
    if re.match(r"^[a-zA-Z]:(?![\\/]|$)", t):
        return PATH_HIDDEN, text
    for part in t.split("\\"):
        name = part.rstrip(". ")
        short = _SHORT_NAME.fullmatch(name) and len(name.partition(".")[0]) <= 8
        if short or _DEVICE_NAME.fullmatch(name.lower()):
            return PATH_HIDDEN, text
    return form, t


def _strip_extended(text: str) -> str:
    low = text.lower()
    if low.startswith(("\\\\?\\unc\\", "\\??\\unc\\", "\\\\.\\unc\\")):
        return "\\\\" + text[8:]
    if low.startswith(("\\\\?\\", "\\\\.\\", "\\??\\")):
        rest = text[4:]
        if re.match(r"[a-z]:(\\|$)", rest.lower()):
            return rest
    return text


def _fold(text: str) -> str:
    cleaned = _strip_extended(text)
    raw = str(PureWindowsPath(cleaned)).replace("/", "\\").rstrip("\\").lower()
    if not raw:
        return ""
    prefix = "\\\\" if raw.startswith("\\\\") else ""
    body = raw[2:] if prefix else raw
    parts: list[str] = []
    for idx, part in enumerate(body.split("\\")):
        if part in ("", ".", "..") or (idx == 0 and not prefix and len(part) == 2 and part[1] == ":"):
            parts.append(part)
        else:
            # Windows strips trailing dots and spaces from path components when opening.
            stripped = part.rstrip(". ")
            parts.append(stripped if stripped else part)
    return prefix + "\\".join(parts)


def _norm(path: str | Path, expand: bool = True) -> str:
    """Absolute, links resolved, case- and separator-folded (Windows rules). Another
    computer's share or a hidden form is only folded: it is never opened. ``expand``
    off reads ``%VAR%`` and ``~`` as the names they are written as (see _readings)."""
    text = str(path or "").strip().strip('"')
    if not text:
        return ""
    form, plain = path_form(text)
    if form in (PATH_REMOTE, PATH_HIDDEN):
        return _fold(text)
    if expand:
        try:
            expanded = os.path.expanduser(os.path.expandvars(plain))
        except (OSError, ValueError):
            return _fold(plain)
        form, plain = path_form(expanded)  # a variable may hold a share (%LOGONSERVER%)
        if form in (PATH_REMOTE, PATH_HIDDEN):
            return _fold(expanded)
    try:
        plain = _strip_extended(os.path.realpath(plain))
    except (OSError, ValueError):
        pass
    return _fold(plain)


def _within(path: str, root: str) -> bool:
    return bool(path) and bool(root) and (path == root or path.startswith(root + "\\"))


# Resolving every protected folder costs a few hundred link lookups (about 0.2 s), and a
# command is checked two or three times: the folded list is kept for a short while, per
# environment (tests and a changed data folder get a fresh one).
_PROTECTED_TTL_S = 30.0
_protected_cache: tuple[str, float, tuple[str, ...], tuple[str, ...], str] | None = None


def _environment_key() -> tuple[str, ...]:
    names = ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "OneDrive", "OneDriveConsumer",
             "OneDriveCommercial", "FLIT_DATA_DIR")
    return tuple(os.environ.get(n, "") for n in names)


def _protected_state() -> tuple[tuple[str, ...], tuple[str, ...], str]:
    global _protected_cache
    key = "\x00".join(_environment_key())
    now = time.monotonic()
    cached = _protected_cache
    if cached is not None and cached[0] == key and now - cached[1] < _PROTECTED_TTL_S:
        return cached[2], cached[3], cached[4]
    dirs = tuple(dict.fromkeys(n for n in (_norm(d) for d in protected_dirs()) if n))
    files = tuple(dict.fromkeys(n for n in (_norm(f) for f in protected_files()) if n))
    data = _data_dir()
    data_root = _norm(data) if data is not None else ""
    _protected_cache = (key, now, dirs, files, data_root)
    return dirs, files, data_root


def _protected() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """protected_dirs() and protected_files(), folded."""
    dirs, files, _ = _protected_state()
    return dirs, files


def clear_cache() -> None:
    global _protected_cache
    _protected_cache = None


def warm_cache() -> None:
    """Resolve the protected folders now (outside any lock), if not cached already."""
    _protected()


def _in_data_dir(target: str) -> bool:
    """Flit's data folder, all of it but the attachment scratch folder (a file created
    there after the list above was made is covered too)."""
    _, _, root = _protected_state()
    if not root:
        return False
    return _within(target, root) and not _within(target, root + "\\" + _DATA_KEEP_OPEN)


def is_protected_path(path: str | Path, expand: bool = True) -> bool:
    target = _norm(path, expand)
    if not target:
        return False
    dirs, files = _protected()
    if target in files or any(_within(target, d) for d in dirs) or _in_data_dir(target):
        return True
    # A PowerShell profile wherever Documents lives.
    return bool(re.search(r"\\(windows)?powershell\\[^\\]*profile[^\\]*\.ps1$", target))


def same_path(a: str | Path, b: str | Path) -> bool:
    return bool(str(a or "").strip()) and _norm(a) == _norm(b)


def is_inside(path: str | Path, folders: list[str], expand: bool = True) -> bool:
    target = _norm(path, expand)
    return any(_within(target, _norm(f)) for f in folders if f)


def _rule_path(path: Path) -> str:
    """``C:\\Users\\a\\x`` -> ``//c/Users/a/x`` (the CLI matches POSIX-style paths)."""
    text = str(PureWindowsPath(path))
    drive, rest = text[:2], text[2:]
    if len(drive) == 2 and drive[1] == ":":
        return "//" + drive[0].lower() + rest.replace("\\", "/")
    return text.replace("\\", "/")


# Cmdlets the CLI itself refuses (Flit's own check below catches their aliases and
# spellings too); the CLI matches a rule against each command of a pipeline.
_DENY_COMMANDS = (
    "Invoke-Expression", "Set-ExecutionPolicy", "Register-ScheduledTask", "New-Service",
    "Set-MpPreference", "Add-MpPreference", "Enter-PSSession", "Invoke-Command",
    "Stop-Computer", "Restart-Computer", "Format-Volume", "Clear-Disk",
)


def deny_rules(read_only: bool = False) -> list[str]:
    """``permissions.deny`` for the CLI: reading or changing a protected location, and
    the cmdlets above. Deny rules win over the attachment folder passed with --add-dir.
    When ``read_only`` is True, only ``Read(...)`` rules are emitted."""
    rules: list[str] = []
    home = _home()
    for d in _HOME_DIRS:
        rules.append(f"Read(~/{d}/**)")
        if not read_only:
            rules.append(f"Edit(~/{d}/**)")
    for f in _HOME_FILES:
        rules.append(f"Read(~/{f})")
        if not read_only:
            rules.append(f"Edit(~/{f})")
    as_home = {_fold(str(home / h)) for h in _HOME_DIRS}
    for d in protected_dirs():
        if _fold(str(d)) in as_home:
            continue  # already written as ~/...
        try:
            is_file = d.is_file()
        except OSError:
            is_file = False
        is_file = is_file or d.suffix.lower() in (".json", ".log")
        pattern = _rule_path(d) if is_file else _rule_path(d) + "/**"
        rules.append(f"Read({pattern})")
        if not read_only:
            rules.append(f"Edit({pattern})")
    if not read_only:
        rules += [f"PowerShell({c} *)" for c in _DENY_COMMANDS]
        rules += [f"PowerShell({c})" for c in _DENY_COMMANDS]
    seen: set[str] = set()
    return [r for r in rules if not (r in seen or seen.add(r))]


# --------------------------------------------------------------------------- #
# Work folder
# --------------------------------------------------------------------------- #

def validate_work_folder(path: str | Path) -> tuple[str, str]:
    """``(resolved folder, "")`` when a session may work in it, else ``("", reason)``.

    Refused: a missing folder, a drive root, a network share, the user folder itself,
    AppData (temp subfolders excepted), Windows, Program Files, ProgramData, Flit's own
    folders, a protected folder, and any folder that contains one of them."""
    raw = str(path or "").strip()
    if not raw:
        return "", "還沒有選擇工作資料夾"
    if raw.startswith(("\\\\", "//")):
        return "", "不能用網路上的資料夾"
    try:
        p = Path(raw)
        if not p.is_absolute() or not p.is_dir():
            return "", "找不到這個資料夾"
        resolved = Path(_strip_extended(os.path.realpath(p)))
    except (OSError, ValueError):
        return "", "找不到這個資料夾"
    if str(resolved).startswith("\\\\"):
        return "", "不能用網路上的資料夾"
    folder = _norm(resolved)
    if len(folder) <= 3 or resolved.parent == resolved:
        return "", "不能用整個磁碟，請選一個資料夾"

    home = _home()
    windows = _env_path("SystemRoot") or _env_path("WINDIR") or Path("C:/Windows")
    system_roots = [windows, _env_path("ProgramFiles"), _env_path("ProgramFiles(x86)"), _env_path("ProgramW6432"),
                    _env_path("PROGRAMDATA")]
    appdata = home / "AppData"
    # Windows gives %TEMP% as an 8.3 name for some accounts (C:\Users\RUNNER~1\...).
    temp = Path(_strip_extended(os.path.realpath(tempfile.gettempdir())))
    flit_dirs = [_program_dir()]
    data = _data_dir()
    if data is not None:
        flit_dirs.append(data)
    local = _env_path("LOCALAPPDATA")
    if local:
        flit_dirs.append(local / "Programs" / "Flit")

    # The folder itself, or anything that contains these.
    roots = [_norm(r) for r in [home, appdata, temp, *[r for r in system_roots if r], *flit_dirs]]
    if any(_within(root, folder) for root in [*roots, *_protected()[0]]):
        return "", "這個資料夾包含系統、帳號或 Flit 自己的檔案，請選一個更小的資料夾"
    # Anything inside these (temp subfolders are fine).
    for root in [r for r in system_roots if r]:
        if _within(folder, _norm(root)):
            return "", "不能用 Windows 或程式安裝的資料夾"
    for root in flit_dirs:
        if _within(folder, _norm(root)):
            return "", "不能用 Flit 自己的資料夾"
    if is_protected_path(resolved):
        return "", "這個資料夾放著金鑰、密碼或系統設定，不能使用"
    if _within(folder, _norm(appdata)) and not _within(folder, _norm(temp)):
        return "", "不能用 AppData 裡的資料夾（程式的設定都在這裡）"
    return str(resolved), ""


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #

# PowerShell reads these dashes as "-" and these quotes as ' and " (`Start-Process x
# –Credential` works).
_PS_PUNCTUATION = str.maketrans({
    "–": "-", "—": "-", "―": "-",
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "“": '"', "”": '"', "„": '"',
})
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _unescape_command(command: str) -> str:
    """PowerShell / cmd escapes removed and the punctuation above folded, case kept."""
    return command.translate(_PS_PUNCTUATION).replace("`", "").replace("^", "")


def _normalize_command(command: str) -> str:
    """Lower case, escapes removed, punctuation and whitespace folded: what the patterns
    read (``i`e`x`` and ``i^e^x`` both read as ``iex``)."""
    return " ".join(_unescape_command(command).lower().split())


_BLOCK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (BLOCK_ELEVATION, re.compile(
        r"-verb\s*:?\s*['\"]?runas|\brunas(\.exe)?\b|\bg?sudo\b|-credential\b")),
    (BLOCK_HIDDEN, re.compile(
        # (-EncodedCommand and its short forms only work on a nested shell: blocked below.)
        r"\binvoke-expression\b|\biex\b|scriptblock\]\s*::\s*create|frombase64string|"
        r"-encodedcommand\b|\badd-type\b|\[(system\.)?reflection\.assembly\]|"
        r"\bexecutioncontext\b|\b(newscriptblock|invokescript|expandstring)\b|\[activator\]::createinstance|"
        # The call or dot-source operator on a name computed at run time: `& $x`,
        # `& ('pw'+'sh')`, `& (gcm pw*sh)`. What runs is not on the card.
        r"(^|[;|{(]|&&|\|\|)\s*[&.]\s*[($]")),
    (BLOCK_NESTED, re.compile(
        # Bare (`cmd /c`), called (`& pwsh`), quoted or by path (`C:\...\pwsh.exe`),
        # or passed as a process-start argument (`::Start('cmd','/c ...')`).
        r"(^|[\s;|&({,\\/])(&\s*)?['\"]?(cmd|powershell|pwsh|wsl|bash|sh|conhost)(\.exe)?['\"]?"
        r"(?=$|[\s;|&)},])|\$\{?env:comspec\b|%comspec%")),
    (BLOCK_LOLBIN, re.compile(
        r"\b(mshta|rundll32|regsvr32|certutil|bitsadmin|wscript|cscript|installutil|regasm|regsvcs|"
        r"cmstp|odbcconf|forfiles|pcalua|msxsl|mavinject)(\.exe)?\b")),
    (BLOCK_PERSISTENCE, re.compile(
        r"\bschtasks\b|\b(register|new|set|unregister|enable|disable|start|stop)-scheduledtask\w*|"
        r"\b(new|set|remove|start|stop|restart|suspend|resume)-service\b|"
        r"\bsc(\.exe)?\s+(create|config|delete|start|stop|failure|sdset|privs)\b|"
        r"\bset-executionpolicy\b|\b(add|set|remove)-mppreference\b|\bbcd(edit|boot)\b|\bnetsh\b|"
        r"\bwevtutil(\.exe)?\s+(cl|clear-log|sl|set-log)\b|\b(clear|remove|limit)-eventlog\b|"
        r"\b(new|set|remove|enable|disable|copy|rename)-netfirewall\w*|\benable-psremoting\b|"
        r"\bdisable-computerrestore\b|currentversion[\\/](run|runonce|runservices)\b|"
        r"[\\/]policies[\\/]explorer[\\/]run\b|[\\/]winlogon\b|image file execution options")),
    (BLOCK_DISK, re.compile(
        r"\bformat(\.com)?\s+[a-z]:|\bformat-volume\b|\b(clear|initialize)-disk\b|"
        r"\b(new|remove|resize|set)-partition\b|\bdiskpart\b|\bvssadmin\b|\bwbadmin\b|"
        r"\bcipher(\.exe)?\s+/w\b|\b(stop|restart)-computer\b|\bshutdown(\.exe)?\b|\blogoff\b|"
        r"\b(suspend|disable)-bitlocker\b|\bmanage-bde\b")),
    (BLOCK_CREDENTIALS, re.compile(
        r"\bcmdkey\b|\bvaultcmd\b|\bmimikatz\b|\bprocdump\b|\blsass\b|\breg(\.exe)?\s+(save|export)\b|"
        r"protecteddata|\bunprotect\b|convertfrom-securestring|\bget-credential\b|get-storedcredential|"
        r"export-pfxcertificate|\bntds\.dit\b|login data|[\\/]cookies\b|\bcert:\\")),
    (BLOCK_ESCAPE, re.compile(
        r"\bwmic\b|\binvoke-(cim|wmi)method\b|\bset-wmiinstance\b|\b(new|set|remove)-ciminstance\b|"
        r"\bregister-(wmi|cim\w*)event\b|__eventfilter|win32_process|\b(enter|new)-pssession\b|"
        r"\binvoke-command\b|\bwinrs\b|\bpsexec\w*|\bstart-(thread)?job\b|-asjob\b|"
        # Aliases of the above, and WMI / COM, whose processes start outside the session's
        # Job Object (New-Object's -ComObject may be shortened to -c).
        r"\b(icim|iwmi|icm|sajb|nsn|etsn)\b|\[wmi(class|searcher)?\]|gettypefromprogid|gettypefromclsid|"
        r"\bnew-object\b[^;|]*?\s-c\w*|-comobject\b|\b(shell\.application|schedule\.service|"
        r"mmc20\.application|shellwindows|shellbrowserwindow)\b")),
]

# Protected locations as they tend to be written in a command.
_SENSITIVE_TEXT = re.compile(
    r"(?<![\w.])\.(ssh|aws|azure|kube|gnupg|claude|docker|git-credentials|netrc|npmrc|pypirc)(?![\w-])|"
    r"\b_netrc\b|\.config[\\/]gh\b|[\\/]microsoft[\\/](credentials|protect|vault|crypto|systemcertificates)\b|"
    r"[\\/](google[\\/]chrome|microsoft[\\/]edge|bravesoftware[\\/]brave-browser|vivaldi)[\\/]user data\b|"
    r"[\\/]mozilla[\\/]firefox[\\/]|[\\/]opera software[\\/]|start menu[\\/]programs[\\/]startup\b|"
    r"\bshell:(common )?startup\b|getfolderpath[^)]*startup|specialfolder\]\s*::\s*(common)?startup\b|"
    r"\$profile\b|[\\/](windows)?powershell[\\/][^\\/\s'\"]*profile[^\\/\s'\"]*\.ps1\b|"
    r"programs[\\/]flit\b|(?:appdata[\\/]local|\$\{?env:localappdata\}?|%localappdata%)[\\/]flit\b"
)

# git options that make git run a command of its own (core.fsmonitor, core.sshCommand,
# an alias starting with !). Case matters for -c vs -C (`git -C dir` only changes dir).
_GIT_ARG = r"""(?:"[^"]*"|'[^']*'|\S+)"""  # a value, quoted (`-C "my repo"`) or bare
_GIT_GLOBAL_OPT = (
    rf"(?:(?:-C|--git-dir|--work-tree|--namespace|--super-prefix|--list-cmds)\s+{_GIT_ARG}"
    rf"|--(?:git-dir|work-tree|namespace|super-prefix|list-cmds)={_GIT_ARG}"
    r"|-C[^\s-]\S*|-p|-P|--paginate|--no-pager|--bare|--no-replace-objects|--literal-pathspecs"
    r"|--glob-pathspecs|--noglob-pathspecs|--icase-pathspecs|--no-optional-locks)"
)
_GIT_RUNS_CONFIG = re.compile(
    rf"\b(?i:git(?:\.exe)?)['\"]?(?:\s+{_GIT_GLOBAL_OPT})*\s+"
    r"(?:-c(?:\s|[^\s-]\S*=)|--(?i:config-env)\b|--(?i:exec-path)\b)"
)

_LABEL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (LABEL_NETWORK, re.compile(
        r"\binvoke-(webrequest|restmethod)\b|\biwr\b|\birm\b|\bcurl(\.exe)?\b|\bwget\b|"
        r"net\.webclient|\bwebclient\b|httpclient|\bstart-bitstransfer\b|\btest-(net)?connection\b|"
        r"\bresolve-dnsname\b|\bnslookup\b|\bping(\.exe)?\b|\btracert\b|\bssh(\.exe)?\b|\bscp\b|\bsftp\b|"
        r"\bftp(\.exe)?\b|\btelnet\b|\bnc(at)?(\.exe)?\s|\bsend-mailmessage\b|\bnew-psdrive\b|\bnet\s+use\b|"
        r"tcpclient|udpclient|system\.net\.sockets|https?://|ftp://|\\\\[a-z0-9_.$-]+\\|"
        r"\bgit\s+(clone|fetch|pull|push|ls-remote|submodule)\b|\b(npx|uvx|bunx|pnpx)\b|"
        r"\b(npm|pnpm|yarn|bun|pip\d*|pipx|uv|winget|choco|scoop|cargo|dotnet|gem|composer|go)\s+"
        r"(install|i|add|update|upgrade|get|restore|publish|push|download|sync)\b")),
    (LABEL_DELETE, re.compile(
        r"\bremove-item\b|\brm\b|\brmdir\b|\brd\b|\bdel\b|\berase\b|\bri\b|\bclear-(content|item)\b|"
        r"\bclc\b|\bclear-recyclebin\b|\bremove-\w+|\[(system\.)?io\.(file|directory)\]::delete|"
        r"\.delete\(|\bgit\s+(clean|reset\s+--hard|checkout\s+--|restore|stash\s+(drop|clear))\b|"
        r"\bgit\s+branch\s+-d\b")),
    (LABEL_INSTALL, re.compile(
        r"\b(winget|choco|scoop)\s+(install|upgrade|update)\b|\bmsiexec\b|"
        r"\binstall-(module|package|script|psresource)\b|\badd-appxpackage\b|"
        r"\b(npm|pnpm|yarn|bun)\s+(install|i|add)\b|\bpip\d*\s+install\b|\bpipx\s+install\b|"
        r"\buv\s+(pip\s+install|tool\s+install|add)\b|\b(cargo|go|gem)\s+install\b|"
        r"\bdotnet\s+tool\s+install\b|\.msix?\b|\bdism\b|\benable-windowsoptionalfeature\b|"
        r"\badd-windowscapability\b")),
    (LABEL_CONFIG, re.compile(
        r"\b(set|new|remove|rename|copy)-itemproperty\b|\breg(\.exe)?\s+(add|delete|import)\b|"
        r"\bhk(cu|lm|cr|u|cc)[:\\]|registry::|\bsetx\b|setenvironmentvariable|"
        r"\bgit\s+config\b|\$env:path\s*=|\bset-(culture|date|timezone|winuserlanguagelist)\b")),
]

# Files whose change configures a tool, a repository or a shell, or that Windows, cmd
# or PowerShell may run or load by themselves: cmd looks in the current folder first,
# so a planted node.cmd or git.bat runs in place of the real one.
_CONFIG_NAMES = re.compile(
    r"(^|\\)(\.git|\.vscode|\.claude|\.github|\.husky|\.idea)(\\|$)|(^|\\)(\.gitconfig|\.gitattributes|"
    r"\.gitmodules|\.npmrc|\.yarnrc(\.yml)?|\.env(\.[\w.-]+)?|\.envrc|\.bashrc|\.zshrc|\.profile|"
    r"\.editorconfig|\.pre-commit-config\.ya?ml|desktop\.ini|autorun\.inf)$|"
    r"\.(bat|cmd|com|exe|dll|scr|pif|cpl|msi|msc|hta|lnk|url|reg|inf|ps1|psm1|psd1|ps1xml|"
    r"vbs|vbe|jse|wsf|wsh)$"
)


def command_verdict(command: str, blocked_path: str = "") -> Verdict:
    if not command.strip():
        return Verdict(True, BLOCK_MALFORMED)
    if len(command) > MAX_COMMAND_CHARS:
        return Verdict(True, BLOCK_TOO_LONG)
    if INVISIBLE_CHARS.search(command) or _CONTROL_CHARS.search(command):
        return Verdict(True, BLOCK_HIDDEN)  # the card would not show what runs
    text = _normalize_command(command)
    for category, pattern in _BLOCK_PATTERNS:
        if pattern.search(text):
            return Verdict(True, category)
    if _GIT_RUNS_CONFIG.search(_unescape_command(command)):
        return Verdict(True, BLOCK_HIDDEN)
    form = path_form(blocked_path)[0] if blocked_path else PATH_PLAIN
    if form == PATH_HIDDEN:
        return Verdict(True, BLOCK_PATH_FORM)
    # (Another computer's share is never resolved, so it cannot be compared here.)
    if _SENSITIVE_TEXT.search(text) or _mentions_protected_dir(text) or (
        blocked_path and form != PATH_REMOTE and is_protected_path(blocked_path)
    ):
        return Verdict(True, BLOCK_SENSITIVE)
    labels = [label for label, pattern in _LABEL_PATTERNS if pattern.search(text)]
    if blocked_path:
        labels.insert(0, LABEL_OUTSIDE)
        if form == PATH_REMOTE:
            labels.insert(0, LABEL_NETWORK)
    return Verdict(False, "", tuple(dict.fromkeys(labels)))


def _mentions_protected_dir(text: str) -> bool:
    """A command naming a protected folder by its full path (Flit's data folder is
    matched here, by path: a project folder that merely happens to be called "flit"
    is not)."""
    for folded in _protected()[0]:
        if len(folded) > 3 and (folded in text or folded.replace("\\", "/") in text):
            return True
    return False


# --------------------------------------------------------------------------- #
# Requests
# --------------------------------------------------------------------------- #

def _str(value: Any, limit: int = 0) -> str:
    text = value if isinstance(value, str) else ""
    return text[:limit] if limit else text


def _file_path(tool_input: dict[str, Any]) -> str:
    return _str(tool_input.get("file_path") or tool_input.get("path") or "")


def _expand_user_env(path: str) -> str:
    try:
        return os.path.expanduser(os.path.expandvars(path))
    except (OSError, ValueError):
        return path


def _from_folder(path: str, work_folder: str) -> str:
    """Relative paths start at the work folder (the CLI's cwd)."""
    try:
        return path if Path(path).is_absolute() else str(Path(work_folder or ".") / path)
    except (OSError, ValueError):
        return path


def _absolute(path: str, work_folder: str) -> str:
    """A tool's path with ~ / %VAR% expanded, relative paths starting at the work folder
    (what a card shows: the reading that reaches furthest)."""
    if not path:
        return ""
    return _from_folder(_expand_user_env(path), work_folder)


def _readings(path: str, work_folder: str) -> list[tuple[str, bool]]:
    """The absolute paths a tool's path may stand for, as ``(path, expand)``: as written
    (``expand`` off: `%VAR%` and `~` are names), and with ~ / %VAR% expanded. Which one
    the CLI opens depends on the tool and the CLI's version (`~` is expanded, a variable
    usually is not), so a request is judged on both: `~/.ssh/id_rsa` as written is a file
    inside the work folder, expanded it is the user's key."""
    if not path:
        return []
    expanded = _expand_user_env(path)
    if expanded == path:
        return [(_from_folder(path, work_folder), True)]
    return [(_from_folder(path, work_folder), False), (_from_folder(expanded, work_folder), True)]


def evaluate(
    tool_name: str,
    tool_input: dict[str, Any],
    work_folder: str,
    blocked_path: str = "",
    tools: tuple[str, ...] = COMPUTER_TOOLS,
) -> Verdict:
    """Judge one ``can_use_tool`` request of a session with computer access. Paths are
    judged as text first: nothing the model names is opened before that passes."""
    if tool_name not in tools:
        return Verdict(True, BLOCK_TOOL)
    if tool_name == "WebSearch":
        if not _str(tool_input.get("query")).strip():
            return Verdict(True, BLOCK_MALFORMED)
        return Verdict(False, "", (LABEL_NETWORK,))
    if tool_name == "PowerShell":
        return command_verdict(_str(tool_input.get("command")), _str(blocked_path))
    raw = _file_path(tool_input)
    if not raw.strip() and tool_name not in ("Glob", "Grep"):  # those two default to the folder
        return Verdict(True, BLOCK_MALFORMED)
    # Judged as written and with ~ / %VAR% expanded (see _readings): a variable may hold
    # a share (%LOGONSERVER%) or a hidden form, and either reading may be the one opened.
    blocked = _str(blocked_path)
    written = [p for p in (raw, blocked) if p]
    spelled = written + [e for e in (_expand_user_env(p) for p in written) if e not in written]
    if any(path_form(p)[0] in (PATH_REMOTE, PATH_HIDDEN) for p in spelled):
        return Verdict(True, BLOCK_PATH_FORM)
    paths = _readings(raw, work_folder)
    if any(is_protected_path(p, expand) for p, expand in paths + _readings(blocked, work_folder)):
        return Verdict(True, BLOCK_SENSITIVE)
    labels: list[str] = []
    if blocked_path or any(not is_inside(p, [work_folder], expand) for p, expand in paths):
        labels.append(LABEL_OUTSIDE)
    if tool_name in FILE_WRITE_TOOLS and any(is_config_file(p, work_folder, expand) for p, expand in paths):
        labels.append(LABEL_CONFIG)
    return Verdict(False, "", tuple(labels))


def is_config_file(path: str, work_folder: str, expand: bool = True) -> bool:
    """A configuration or autorun file (see _CONFIG_NAMES), judged on the path as written
    and on where it really leads: `.GIT\\config`, a link or a short name all count."""
    target = _norm(path, expand)
    folder = _norm(work_folder)
    resolved = target[len(folder) + 1:] if folder and target.startswith(folder + "\\") else target
    as_written = _display_path(path, work_folder).replace("/", "\\").lower()
    return bool(_CONFIG_NAMES.search(resolved) or _CONFIG_NAMES.search(as_written))


def remember_key(tool_name: str, tool_input: dict[str, Any], verdict: Verdict) -> str:
    """What "don't ask again in this conversation" covers for this request, or "" when
    it cannot be remembered: the exact same command, any file change inside the work
    folder, or any search. Reads outside the folder, and changes to configuration files
    (a written .git/config can run code on the next `git status`), are asked every time."""
    if verdict.blocked:
        return ""
    if tool_name == "PowerShell":
        command = _str(tool_input.get("command"))
        return f"command:{command}" if command else ""
    if tool_name in FILE_WRITE_TOOLS and not {LABEL_OUTSIDE, LABEL_CONFIG} & set(verdict.labels):
        return "edits"
    if tool_name == "WebSearch":
        return "search"
    return ""


def _display_path(path: str, work_folder: str) -> str:
    """A path inside the work folder relative to it (shorter on a card), else as is."""
    if not path:
        return ""
    try:
        full = Path(_absolute(path, work_folder))
        rel = os.path.relpath(full, work_folder) if work_folder and is_inside(full, [work_folder]) else str(full)
    except (OSError, ValueError):
        return path
    return "." if rel == "." else rel


def tool_kind(tool_name: str) -> str:
    return {
        "PowerShell": "command", "Read": "read", "Glob": "find", "Grep": "grep",
        "Write": "write", "Edit": "edit", "WebSearch": "search",
    }.get(tool_name, "other")


def summary(tool_name: str, tool_input: dict[str, Any], work_folder: str) -> str:
    """One line for the conversation's tool list."""
    inp = tool_input if isinstance(tool_input, dict) else {}
    if tool_name == "PowerShell":
        text = _str(inp.get("command"))
    elif tool_name == "WebSearch":
        text = _str(inp.get("query"))
    elif tool_name in ("Glob", "Grep"):
        where = _display_path(_str(inp.get("path")), work_folder)
        text = _str(inp.get("pattern")) + (f"（{where}）" if where and where != "." else "")
    else:
        text = _display_path(_file_path(inp), work_folder)
    flat = " ".join(text.split())
    return flat if len(flat) <= 200 else flat[:199] + "…"


def describe(tool_name: str, tool_input: dict[str, Any], work_folder: str) -> dict[str, Any]:
    """What an approval card shows. Everything here is plain text for the page (never
    rendered as markdown or HTML)."""
    inp = tool_input if isinstance(tool_input, dict) else {}
    kind = tool_kind(tool_name)
    card: dict[str, Any] = {"kind": kind, "tool": tool_name}
    if tool_name == "PowerShell":
        card["command"] = _str(inp.get("command"), MAX_COMMAND_CHARS)
        card["note"] = " ".join(_str(inp.get("description"), 300).split())
    elif tool_name == "WebSearch":
        card["query"] = _str(inp.get("query"), 500)
    elif tool_name in ("Glob", "Grep"):
        card["pattern"] = _str(inp.get("pattern"), 500)
        card["path"] = _display_path(_str(inp.get("path")), work_folder) or "."
    else:
        path = _file_path(inp)
        card["path"] = _display_path(path, work_folder)
        if tool_name == "Write":
            content = _str(inp.get("content"))
            card["preview"] = content[:PREVIEW_CHARS]
            card["truncated"] = len(content) > PREVIEW_CHARS
            card["lines"] = content.count("\n") + (1 if content and not content.endswith("\n") else 0)
            card["exists"] = False
            if path_form(path)[0] in (PATH_PLAIN, PATH_LOCAL):  # never opens a share
                try:
                    expanded = _expand_user_env(path)
                    if path_form(expanded)[0] in (PATH_PLAIN, PATH_LOCAL):
                        full = Path(_absolute(expanded, work_folder))
                        card["exists"] = full.exists()
                except (OSError, ValueError):
                    pass
        elif tool_name == "Edit":
            before = _str(inp.get("old_string"))
            after = _str(inp.get("new_string"))
            card["before"] = before[:PREVIEW_CHARS]
            card["after"] = after[:PREVIEW_CHARS]
            card["truncated"] = len(before) > PREVIEW_CHARS or len(after) > PREVIEW_CHARS
            card["all"] = inp.get("replace_all") is True
    return card
