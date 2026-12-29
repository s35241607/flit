"""TEMP: the real Flit in front of real programs; only the model's answer is canned."""
import sys, os, time, threading, ctypes, subprocess, traceback, tempfile, shutil
sys.path.insert(0, "app")
sys.argv = ["app.py"]
import app as A, hotkey, agy_bridge
u = ctypes.WinDLL("user32"); u.GetForegroundWindow.restype = ctypes.c_void_p
OLD = "這個功能我下午會補上測試，再麻煩你看一下。"
NEW = "這項功能我會在下午補上測試，再請您協助確認。"
OLD2, NEW2 = "第一行有錯字。\r\n第二行沒問題，謝謝你。", "第一行有錯別字。\n第二行沒有問題，謝謝您。"
fail = []
def check(n, ok, extra=""): print(("OK " if ok else "BAD ") + n, extra, flush=True); ok or fail.append(n)
def fake(self, prompt_text="", on_complete=None, cancel_event=None, **k):
    ans = NEW2 if "第一行" in prompt_text else NEW
    def go():
        time.sleep(0.6)
        if not cancel_event.is_set(): on_complete(ans, None)
    threading.Thread(target=go, daemon=True).start()
agy_bridge.AgyBridge.run_inline_oneshot = fake
box = {}
init = A.FlitApp.__init__
def _i(self, *a, **k): init(self, *a, **k); box["app"] = self
A.FlitApp.__init__ = _i
def tap(*vks):
    for v in vks: u.keybd_event(v, 0, 0, 0); time.sleep(.03)
    for v in reversed(vks): u.keybd_event(v, 0, 2, 0); time.sleep(.03)
def title():
    b = ctypes.create_unicode_buffer(300); u.GetWindowTextW(ctypes.c_void_p(u.GetForegroundWindow()), b, 300); return b.value
def wait(fn, s=10):
    t = time.time()
    while time.time() - t < s:
        if fn(): return True
        time.sleep(.05)
    return False
def front(part):
    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(h, _):
        b = ctypes.create_unicode_buffer(300); u.GetWindowTextW(ctypes.c_void_p(h), b, 300)
        if part in b.value and u.IsWindowVisible(ctypes.c_void_p(h)): found.append(h)
        return True
    found = []; u.EnumWindows(cb, None)
    if found: hotkey.activate_window(found[0])
    time.sleep(.6); return part in title()
def read_all():
    tap(0x11, 0x41); time.sleep(.2); tap(0x11, 0x43); time.sleep(.4)
    return (hotkey.get_clipboard_text() or "").replace("\r\n", "\n")
def round_(name, part, old, new, back):
    tip = box["app"].selection_tooltip
    check(name + ": in front", front(part), title()); tap(0x11, 0x41); time.sleep(.3)
    hotkey.set_clipboard_text("CLIP"); tap(0x12, 0x45)
    check(name + ": toolbar on Alt+E", wait(lambda: tip._visible and tip._mode == "actions"), tip._mode)
    time.sleep(.5); tap(0x32)
    if not wait(lambda: tip._drawn is not None): check(name + ": changes shown", False, tip._mode); tap(0x1B); return
    check(name + ": changes shown", True, tip._drawn.summary()); time.sleep(.5)
    if back:
        r = next(r for r in tip._rects if r[4]["kind"] == "change"); p = r[4]["piece"]
        tip._drawn.toggle(p); keep = tip._drawn.text(); tip._drawn.toggle(p)
        x, y, w, h = tip._real_rect(); u.SetCursorPos(x + r[0] + 6, y + r[1] + r[3] // 2); time.sleep(.2)
        u.mouse_event(2, 0, 0, 0, 0); u.mouse_event(4, 0, 0, 0, 0); time.sleep(.4)
        check(name + ": a real click turns one back", tip._result_text == keep); new = keep
    tap(0x0D); check(name + ": card gone", wait(lambda: not tip._visible, 3)); time.sleep(1.2)
    check(name + ": focus back", part in title(), title())
    got = read_all(); check(name + ": text replaced", got.strip() == new.replace("\r\n", "\n"), repr(got))
    tap(0x11, 0x5A); time.sleep(.3); got = read_all(); check(name + ": Ctrl+Z brings the original", got.strip() == old.replace("\r\n", "\n"), repr(got))
def drive():
    try:
        wait(lambda: "app" in box, 30); ap = box["app"]; check("page ready", ap._page_ready.wait(90)); time.sleep(3)
        d = tempfile.mkdtemp()
        h = os.path.join(d, "e.html"); open(h, "w", encoding="utf-8").write(f"<meta charset=utf8><title>flit-edge2</title><textarea autofocus rows=8 cols=60>{OLD2}</textarea>")
        edge = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
        subprocess.Popen([edge, "--no-first-run", "--user-data-dir=" + os.path.join(d, "prof"), "file:///" + h.replace("\\", "/")]); time.sleep(8)
        ps = os.path.join(d, "f.ps1"); open(ps, "w", encoding="utf-8-sig").write("Add-Type -AssemblyName System.Windows.Forms;$f=New-Object Windows.Forms.Form;$f.Text='flit-form';$f.Width=600;$t=New-Object Windows.Forms.TextBox;$t.Dock='Top';$t.Text='" + OLD + "';$f.Controls.Add($t);[void]$f.ShowDialog()")
        subprocess.Popen(["powershell", "-ExecutionPolicy", "Bypass", "-File", ps], creationflags=0x08000000); time.sleep(5)
        round_("win32 box", "flit-form", OLD, NEW, False)
        round_("win32 box, one back", "flit-form", OLD, NEW, True)
        round_("edge, two lines", "flit-edge2", OLD2, NEW2, False)
    except Exception: traceback.print_exc(); fail.append("exception")
    finally:
        print("ALL OK" if not fail else "FAILED", fail, flush=True); os._exit(0)
threading.Thread(target=drive, daemon=True).start()
A.main()
