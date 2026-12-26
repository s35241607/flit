"""加強文字辨識: an optional second reading of a boxed picture with PP-OCRv6 (small, and
medium for the lines in doubt), which reads artistic lettering, small text and mixed
languages that Windows' own OCR gets wrong.

It is downloaded only when the user asks for it in Settings: two packages from PyPI and
the models from PaddlePaddle's own Hugging Face repositories, each pinned to one file
by its SHA-256 (`FILES`, `CAREFUL`). Reading happens on this machine, in a process of its own
(fine_text_worker.py) that starts when the picker opens and ends IDLE_S after the last
picture. Without it, or when it fails, Windows' reading stands.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, NamedTuple

from screen_text import _HANGUL, Line, OcrUnavailable, lines_text, read_lines, reading_order
from storage import TEXT_MODELS

if TYPE_CHECKING:
    from PIL import Image

log = logging.getLogger("flit.fine_text")

WORKER = Path(__file__).with_name("fine_text_worker.py")
VERSION = "ppocrv6-small-1"  # the folder; another one when FILES changes
WINDOWS, SMALL, MEDIUM = TEXT_MODELS  # the setting `textModel`
PYTHON = (3, 12)  # what the packages below are built for (install.ps1 sets it up)
READ_AREA = 9_000_000  # pixels at most (a 4K screen); how much text is read is the worker's REC_LENGTH
READ_TIMEOUT_S = 16.0  # over the worker's READ_BUDGET_S and CAREFUL_BUDGET_S
START_TIMEOUT_S = 20.0
IDLE_S = 30.0
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000


class Pinned(NamedTuple):
    name: str
    url: str
    size: int
    sha256: str


_HF = "https://huggingface.co/PaddlePaddle/PP-OCRv6_small_"
_PYPI = "https://files.pythonhosted.org/packages/"
FILES = (
    Pinned(
        "onnxruntime.whl",
        _PYPI + "a9/3e/27039badc39a1b01628b6b40b1ff1bf4a886e6dfb2f311c483606b7c86f7/onnxruntime-1.32.0-cp312-cp312-win_amd64.whl",
        16_698_767, "efe7456952c243a05a53d5b8732953625144642c2f3989094277f6217f0c0c40",
    ),
    Pinned(
        "numpy.whl",
        _PYPI + "d1/71/b1ce51834c21020d189332979d38ba7350eb6cd7ca8c8ec424a663b0ca6f/numpy-2.5.5-cp312-cp312-win_amd64.whl",
        12_580_189, "919eb420662b0b4ba34889df503f3d5329775b0c1d5f7e5f5af4fba8315b1e30",
    ),
    Pinned(
        "det.onnx", _HF + "det_onnx/resolve/28fe5895c24fd108c19eb3e8479f4ab385fbfc62/inference.onnx",
        9_880_512, "d73e0058b7a8086bbd57f3d10b8bcd4ff95363f67e06e2762b5e814fe9c9410e",
    ),
    Pinned(
        "rec.onnx", _HF + "rec_onnx/resolve/b8f84f0b80c529de40b4fbb3544b84fa7233a513/inference.onnx",
        21_159_378, "5435fd747c9e0efe15a96d0b378d5bd157e9492ed8fd80edf08f30d02fa24634",
    ),
    Pinned(
        "rec.yml", _HF + "rec_onnx/resolve/b8f84f0b80c529de40b4fbb3544b84fa7233a513/inference.yml",
        150_579, "ab078671bb49f06228eadccd34f1bb501e157f7a047095ffb943ba81512c77d1",
    ),
)
# 高精度: the larger model of the same family, for the lines the small one is not sure of
# (it takes five times as long, too long for a page). It lies beside the others.
CAREFUL = Pinned(
    "careful-1.onnx",
    "https://huggingface.co/PaddlePaddle/PP-OCRv6_medium_rec_onnx/resolve/50c7eacafc52fa7bcf4194e8cd08e46f8558504b/inference.onnx",
    76_554_979, "9c09abf0957f7968c7586464b7397b84ad2387a0497a351af40e9acc71b673ba",
)
# Parts of the packages reading needs nothing of: tests, headers, converters.
_LEFT_OUT = re.compile(
    r"/tests?/|\.(?:pyi|h|lib)$|^onnxruntime/(?:transformers|quantization|tools|datasets)/|^numpy/(?:f2py|typing)/"
)


class Cancelled(Exception):
    pass


class InstallError(Exception):
    """Its text is shown in Settings."""


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        if not newurl.lower().startswith("https://"):
            raise urllib.error.URLError("redirected away from HTTPS")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def supported() -> bool:
    return sys.platform == "win32" and sys.version_info[:2] == PYTHON and platform.machine().upper() == "AMD64"


def fetch(file: Pinned, target: Path, progress: Callable[[int], None], stop: threading.Event) -> None:
    """Download one file; it is kept only when it is, byte for byte, the pinned one."""
    digest, done = hashlib.sha256(), 0
    opener = urllib.request.build_opener(_HttpsOnly)  # with Windows' proxy and certificates
    request = urllib.request.Request(file.url, headers={"User-Agent": "Flit"})
    with opener.open(request, timeout=30) as source, target.open("wb") as out:
        while chunk := source.read(1 << 16):
            if stop.is_set():
                raise Cancelled
            done += len(chunk)
            if done > file.size:
                break
            digest.update(chunk)
            out.write(chunk)
            progress(len(chunk))
    if done != file.size or digest.hexdigest() != file.sha256:
        target.unlink(missing_ok=True)
        log.error("fine text: %s is not the expected file (%d of %d bytes)", file.name, done, file.size)
        raise InstallError("下載的檔案和預期不符，已刪除，請再試一次")


def unpack(wheel: Path, lib: Path) -> None:
    root = lib.resolve()
    with zipfile.ZipFile(wheel) as archive:
        for name in archive.namelist():
            if _LEFT_OUT.search(name):
                continue
            if not (lib / name).resolve().is_relative_to(root):
                raise InstallError("下載的套件內容不正確")
            archive.extract(name, lib)


def _remove_tree(path: Path) -> bool:
    for _ in range(10):  # a scanner or the process that just ended may still hold a file
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return True
        time.sleep(0.2)
    return False


def better_reading(windows: list[Line], fine: list[Line] | None) -> list[Line]:
    """The one to keep. The models do not know Korean, and find nothing where only a mark
    or an icon is drawn."""
    if not fine or len(_HANGUL.findall(lines_text(windows))) >= 2:
        return windows
    return fine


def read_best(image: Image.Image, fine: FineText | None) -> list[Line]:
    """Both readings of a picture, the better one kept. Raises OcrUnavailable when Windows
    cannot read and the other did not."""
    missing: OcrUnavailable | None = None
    windows: list[Line] = []
    try:
        windows = read_lines(image)
    except OcrUnavailable as exc:
        missing = exc
    lines = better_reading(windows, fine.read(image) if fine is not None else None)
    if missing is not None and not lines:
        raise missing
    return lines


class FineText:
    def __init__(self, get_base: Callable[[], Path], get_choice: Callable[[], str] = lambda: SMALL,
                 on_installed: Callable[[str], None] = lambda _name: None) -> None:
        self._get_base = get_base
        self._get_choice = get_choice  # the model picked in Settings
        self._on_installed = on_installed
        self._careful = False  # the process has the larger model too
        self._target = ""  # what is being installed
        self._total = 0
        self._lock = threading.Lock()  # the process: one picture at a time
        self._state = threading.Lock()  # the fields below: never held while waiting
        self._proc: subprocess.Popen[bytes] | None = None
        self._job: Any = None
        self._idle: threading.Timer | None = None
        self._broken = False  # it did not start: not tried again until Flit starts or it is installed
        self._closed = False
        self._installer: threading.Thread | None = None
        self._stop = threading.Event()
        self._done = 0
        self._step = ""  # "" | "download" | "install"
        self._error = ""

    # ---- installing -----------------------------------------------------------------

    @property
    def folder(self) -> Path:
        return self._get_base() / "fine_text" / VERSION

    def installed(self) -> bool:
        return supported() and (self.folder / "rec.yml").is_file()

    def careful_installed(self) -> bool:
        return self.installed() and (self.folder / CAREFUL.name).is_file()

    def _wants_careful(self) -> bool:
        return self._get_choice() == MEDIUM and self.careful_installed()

    def _needed(self, name: str) -> list[Pinned]:
        """What has to be downloaded for a model."""
        base = [] if name == MEDIUM and self.installed() else list(FILES)
        return [*base, CAREFUL] if name == MEDIUM else base

    def status(self) -> dict[str, Any]:
        with self._state:
            step, done, error, target, total = self._step, self._done, self._error, self._target, self._total
        return {
            "supported": supported(), "step": step,
            "installed": [n for n, there in ((SMALL, self.installed()), (MEDIUM, self.careful_installed())) if there],
            "sizes": {n: sum(f.size for f in self._needed(n)) for n in (SMALL, MEDIUM)},
            "target": target, "done": done, "total": total, "error": error, "chosen": self._get_choice(),
        }

    def install(self, name: str = SMALL) -> dict[str, Any]:
        with self._state:
            if name in (SMALL, MEDIUM) and supported() and not self._step and not self._closed:
                self._step, self._done, self._error = "download", 0, ""
                self._target, self._total = name, sum(f.size for f in self._needed(name))
                self._stop.clear()
                self._installer = threading.Thread(target=self._install, args=(name,), daemon=True, name="FineTextInstall")
                self._installer.start()
        return self.status()

    def cancel_install(self) -> dict[str, Any]:
        self._stop.set()
        return self.status()

    def _install(self, name: str) -> None:
        error = ""
        base = self._get_base() / "fine_text"
        part = base / f".part-{os.getpid()}"
        try:
            base.mkdir(parents=True, exist_ok=True)
            for old in base.glob(".part-*"):  # of a download that was cut off
                _remove_tree(old)
            part.mkdir()
            files = self._needed(name)
            for file in files:
                fetch(file, part / file.name, self._count, self._stop)
            with self._state:
                self._step = "install"
            for wheel in part.glob("*.whl"):
                unpack(wheel, part / "lib")
                wheel.unlink()
            if files == [CAREFUL]:
                self._add_careful(part)
                return
            self._try_out(part, careful=name == MEDIUM)
            if self._stop.is_set():
                raise Cancelled
            self.close_worker()
            if self.folder.exists() and not _remove_tree(self.folder):
                raise InstallError("舊的檔案正在使用中，請重新啟動 Flit 再試")
            for attempt in range(10):
                try:
                    part.rename(self.folder)
                    break
                except PermissionError:  # being scanned
                    if attempt == 9:
                        raise
                    time.sleep(0.3)
            for old in base.iterdir():
                if old.name != VERSION:
                    _remove_tree(old)
            self._broken = False
            log.info("fine text: installed (%s)", name)
            self._on_installed(name)
        except Cancelled:
            log.info("fine text: download cancelled")
        except InstallError as exc:
            error = str(exc)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            log.warning("fine text: download failed (%s)", getattr(exc, "reason", exc))
            error = "無法下載，請檢查網路後再試一次"
        except OSError as exc:
            log.warning("fine text: installing failed (%s)", exc.strerror or type(exc).__name__)
            error = "磁碟空間不足" if exc.errno == 28 or getattr(exc, "winerror", 0) == 112 else "無法寫入檔案，請再試一次"
        except Exception:
            log.exception("fine text: installing failed")
            error = "安裝失敗，請再試一次"
        finally:
            if part.exists():
                _remove_tree(part)
            with self._state:
                self._step, self._error = "", error

    def _count(self, size: int) -> None:
        with self._state:
            self._done += size

    def _add_careful(self, part: Path) -> None:
        """The larger model, to the ones that are installed already."""
        target = self.folder / CAREFUL.name
        self.close_worker()
        if self._stop.is_set():
            raise Cancelled
        os.replace(part / CAREFUL.name, target)
        try:
            self._try_out(self.folder, careful=True)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        log.info("fine text: installed (%s)", MEDIUM)
        self._on_installed(MEDIUM)

    def _try_out(self, folder: Path, careful: bool = False) -> None:
        """It has to run on this computer before it counts as installed."""
        with self._lock:
            self._end()
            try:
                started = self._start(folder, careful)
            finally:
                self._end()
        if not started:
            raise InstallError("這台電腦無法執行加強辨識，可能缺少 Microsoft Visual C++ 可轉散發套件")

    def remove(self, name: str = SMALL) -> dict[str, Any]:
        """MEDIUM leaves the small model; SMALL takes both, one needs the other."""
        with self._state:
            busy = bool(self._step)
            self._error = ""
        if not busy:
            self.close_worker()
            # Renamed first: half a folder would count as installed.
            gone = self.folder.with_name(f".part-{os.getpid()}")
            try:
                if name == MEDIUM:
                    (self.folder / CAREFUL.name).unlink(missing_ok=True)
                elif self.folder.exists():
                    _remove_tree(gone)
                    self.folder.rename(gone)
                    _remove_tree(gone)
                log.info("fine text: removed (%s)", name)
            except OSError as exc:
                log.warning("fine text: removing failed (%s)", exc.strerror)
                with self._state:
                    self._error = "檔案正在使用中，請稍後再試"
        return self.status()

    # ---- reading --------------------------------------------------------------------

    def takes(self, width: int, height: int) -> bool:
        return (
            self._get_choice() != WINDOWS and not self._broken and not self._closed
            and width * height <= READ_AREA and self.installed()
        )

    def warm(self) -> None:
        """Start the process ahead of the first picture (any thread, returns at once)."""
        if self.takes(1, 1):
            threading.Thread(target=self._warm, daemon=True, name="FineTextStart").start()

    def _warm(self) -> None:
        with self._lock:
            self._ensure()
            self._rest()

    def read(self, image: Image.Image) -> list[Line] | None:
        """The words in `image` by line, as screen_text.read_lines gives them; None when
        it cannot say. Never call it on the UI thread."""
        if not self.takes(*image.size):
            return None
        with self._lock:
            try:
                if not self._ensure():
                    return None
                t0 = time.perf_counter()
                proc = self._proc
                assert proc is not None and proc.stdin is not None
                raw = image.convert("RGB").tobytes()
                answer = self._ask(
                    READ_TIMEOUT_S, image.width.to_bytes(4, "little") + image.height.to_bytes(4, "little") + raw
                )
                if answer is None or "lines" not in answer:
                    log.warning("fine text: no answer (%s)", (answer or {}).get("error", "ended or too slow"))
                    if answer is None:
                        self._end()
                    return None
                log.debug("fine text: read in %.0fms", (time.perf_counter() - t0) * 1000)
                if answer["lines"] is None:
                    return None  # more text than it reads in a moment
                lines = [[(str(w), (float(r[0]), float(r[1]), float(r[2]), float(r[3]))) for w, r in line] for line in answer["lines"]]
                return reading_order(lines)
            except Exception as exc:
                log.warning("fine text: reading failed (%s)", type(exc).__name__)
                self._end()
                return None
            finally:
                self._rest()

    def _ensure(self) -> bool:
        careful = self._wants_careful()
        if self._proc is not None and self._proc.poll() is None and self._careful == careful:
            return True
        self._end()
        if self._closed or self._broken or not self.installed():
            return False
        if self._start(self.folder, careful):
            return True
        self._broken = not self._closed
        self._end()
        return False

    def _start(self, folder: Path, careful: bool = False) -> bool:
        from job_guard import SessionJob, popen_in_job  # Windows only

        t0 = time.perf_counter()
        self._careful = careful
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        exe = Path(sys.executable)
        console = exe.with_name("python.exe")  # pythonw has no streams
        self._job = SessionJob(max_processes=4)  # ends with Flit, however that ends
        self._proc = popen_in_job(
            [str(console if console.exists() else exe), "-I", "-B", str(WORKER), str(folder), *([CAREFUL.name] if careful else [])], self._job,
            creationflags=subprocess.CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS, startupinfo=info,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=str(folder),
        )
        answer = self._ask(START_TIMEOUT_S)
        if not answer or not answer.get("ready"):
            log.error("fine text: did not start (%s)", (answer or {}).get("error", "no answer"))
            return False
        log.info("fine text: started in %.2fs", time.perf_counter() - t0)
        return True

    def _ask(self, timeout: float, request: bytes = b"") -> dict[str, Any] | None:
        """Send a request and read the answer; the process is ended when it takes too long."""
        proc, job = self._proc, self._job
        assert proc is not None and proc.stdin is not None and proc.stdout is not None
        guard = threading.Timer(timeout, job.terminate)
        guard.daemon = True
        guard.start()
        try:
            if request:
                proc.stdin.write(request)
                proc.stdin.flush()
            line = proc.stdout.readline()
            answer = json.loads(line) if line else None
            return answer if isinstance(answer, dict) else None
        except (OSError, ValueError):
            return None
        finally:
            guard.cancel()

    def _rest(self) -> None:
        """Let the process go once it has had nothing to do for a while."""
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None
        if self._proc is not None:
            timer = self._idle = threading.Timer(IDLE_S, lambda: self._let_go(timer))
            timer.daemon = True
            timer.start()

    def _let_go(self, timer: threading.Timer) -> None:
        with self._lock:
            if self._idle is timer:  # else it was used again meanwhile
                self._idle = None
                self._end()

    def _end(self) -> None:
        proc, job = self._proc, self._job
        self._proc = self._job = None
        if job is not None:
            job.terminate()
            job.close()
        if proc is not None:
            for pipe in (proc.stdin, proc.stdout):
                try:
                    if pipe is not None:
                        pipe.close()
                except OSError:
                    pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass

    def close_worker(self) -> None:
        with self._lock:
            if self._idle is not None:
                self._idle.cancel()
                self._idle = None
            self._end()

    def shutdown(self) -> None:
        """Flit is leaving: never waits for a reading or a download."""
        self._closed = True
        self._stop.set()
        job = self._job
        if job is not None:
            job.terminate()
