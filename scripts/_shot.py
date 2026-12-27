"""Temporary: pictures of the native cards, for the pull request."""
import base64, ctypes, io, sys, threading, time
from pathlib import Path
sys.path.insert(0, sys.argv[1]); tag = sys.argv[2]
import hotkey
hotkey.enable_per_monitor_dpi()
import clr
clr.AddReference("System.Windows.Forms"); clr.AddReference("System.Drawing")
import System.Windows.Forms as WF
import System.Drawing as D
from System import Action
from PIL import ImageGrab
import screen_capture as sc, selection_tooltip as st
EN = ["The deployment rolled back because the health check", "timed out after 30 seconds."]
LONG = [" ".join(["deployment"] * 40)] * 29
host = WF.Form(); host.Text = "host"
label = WF.Label(); label.Dock = WF.DockStyle.Fill; label.BackColor = D.Color.White
label.Font = D.Font("Segoe UI", 17.0, D.FontStyle.Regular, D.GraphicsUnit.Pixel)
label.Text = "\n\n    " + "\n    ".join(EN)
host.Controls.Add(label); host.StartPosition = WF.FormStartPosition.Manual
host.SetBounds(0, 0, 1000, 700)
rows = EN
def reader(picture, wanted=None, *a, **k):
    out, y = [], 60
    for line in rows:
        x, words = 30, []
        for w in line.split(" "):
            words.append((w, (x, y, x + 9 * len(w), y + 20))); x += 9 * len(w) + 5
        out.append(words); y += 26
    return [[(w, (min(r[0], 500), min(r[1], 90), min(r[2], 520), min(r[3], 110))) for w, r in l] for l in out] if rows is LONG else out
def ui(fn): host.Invoke(Action(fn))
def shot(name, box):
    im = ImageGrab.grab(bbox=box); b = io.BytesIO(); im.save(b, "PNG")
    s = base64.b64encode(b.getvalue()).decode()
    for i in range(0, len(s), 4000): print(f"SHOT {tag}-{name} {s[i:i+4000]}", flush=True)
def work():
    global rows
    try:
        time.sleep(1.5)
        tip = st.FloatingSelectionTooltip(lambda: host, lambda *a: None, lambda *a: None, lambda *a: None, on_speak=lambda *a: None, get_motion=lambda: "off")
        acts = [{"id": "a", "name": "翻譯", "icon": "languages"}, {"id": "b", "name": "潤飾", "icon": "sparkles"}, {"id": "c", "name": "解釋", "icon": "book-open"}]
        for name, text in (("bar", "\n".join(EN)), ("bar-long", "\n".join(LONG))):
            tip.show(text, acts, hotkey.region_anchor((100, 100, 500, 140))); time.sleep(1.2)
            shot(name, (0, 60, 620, 330)); tip.hide(); time.sleep(.5)
        for name, r in (("panel", EN), ("panel-long", LONG)):
            rows = r
            p = sc.RegionPicker(lambda: host, read_lines=reader)
            p.open(st.SKIN_PALETTES["midnight"], lambda *a: None, lambda: None); time.sleep(1.5)
            for f, at in (("_press_at", (30, 40)), ("_move_to", (300, 100)), ("_move_to", (640, 190)), ("_release_at", (640, 190))):
                ui(lambda: getattr(p, f)(at)); time.sleep(.1)
            time.sleep(1.5); shot(name, (0, 0, 760, 420))
            ui(lambda: p._select(0, len(p._text))); time.sleep(.4); shot(name + "-selected", (0, 0, 760, 420))
            ui(p._copy_selection); time.sleep(.4); shot(name + "-copied", (0, 0, 760, 420))
            p.cancel(); time.sleep(1)
    except Exception:
        import traceback; traceback.print_exc()
    finally:
        host.BeginInvoke(Action(host.Close))
host.Shown += lambda *_: threading.Thread(target=work, daemon=True).start()
t = threading.Thread  # keep
WF.Application.Run(host)
