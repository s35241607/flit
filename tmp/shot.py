import base64, io, logging, sys, threading, time, traceback
sys.path.insert(0, sys.argv[1])
logging.basicConfig(level=logging.DEBUG, stream=sys.stdout)
import hotkey
hotkey.enable_per_monitor_dpi()
import clr
clr.AddReference("System.Windows.Forms"); clr.AddReference("System.Drawing")
import System.Windows.Forms as WF, System.Drawing as D
from System import Action
from PIL import ImageGrab
import screen_capture as sc
from capture_answer import Desk
from selection_tooltip import SKIN_PALETTES, FloatingSelectionTooltip

host = WF.Form(); host.FormBorderStyle = getattr(WF.FormBorderStyle, "None"); host.WindowState = WF.FormWindowState.Maximized
host.BackColor = D.Color.White; host.ShowInTaskbar = False
def lab(t, x, y, size, bold=False):
    l = WF.Label(); l.Text = t; l.AutoSize = True; l.Location = D.Point(x, y); l.ForeColor = D.Color.FromArgb(40, 44, 52)
    l.Font = D.Font("Segoe UI", float(size), D.FontStyle.Bold if bold else D.FontStyle.Regular); host.Controls.Add(l)
lab("Release notes", 130, 60, 20, True)
lab("The update was installed, but it has not been pushed yet.", 130, 120, 13)
lab("Run the command below and wait until it is finished.", 130, 150, 13)
lab("Do not close the terminal while it is running.", 130, 180, 13)
shows = []; ends = []
desk = Desk(answer=lambda a, p, s: (print("ASK", a, p.size), shows.append(s)), cancel=lambda: print("CANCEL"),
    speak=lambda t, e: (print("SPEAK", len(t)), ends.append(e)), stop_speech=lambda: print("STOP"), is_engine=lambda: False)
picker = sc.RegionPicker(lambda: host)
def shot(name):
    im = ImageGrab.grab(all_screens=True).convert("RGB"); b = io.BytesIO(); im.save(b, "PNG")
    data = base64.b64encode(b.getvalue()).decode()
    for i in range(0, len(data), 8000): print("SHOT", name, data[i:i+8000])
    sys.stdout.flush()
done = threading.Event()
def ui(fn, wait=0.6):
    def go():
        try: fn()
        except Exception: traceback.print_exc()
    host.BeginInvoke(Action(go)); time.sleep(wait)
key = lambda k, c=False: ui(lambda: picker._key(k, c, False))
ANSWER = "更新已經安裝好，但還沒有推送。\n請執行下面的指令，並等到它完成。\n指令執行時，請不要關閉終端機。"
ORIG = "The update was installed, but it has not been pushed yet.\nRun the command below and wait until it is finished.\nDo not close the terminal while it is running."
picked = []
def run():
    try:
        time.sleep(1.5)
        for skin in ("midnight", "light" if "light" in SKIN_PALETTES else list(SKIN_PALETTES)[1]):
            picker.open(SKIN_PALETTES[skin], picked.append, lambda: print("CANCELLED"), desk=desk, motion="full"); time.sleep(1.2)
            print("FORM", picker._form is not None, picker._screen)
            box = ((110, 50), (700, 220))
            ui(lambda: picker._press_at(box[0]), .1); ui(lambda: picker._move_to((400, 200)), .1); ui(lambda: picker._move_to(box[1]), .1); ui(lambda: picker._release_at(box[1]), 3)
            print("TEXT", len(picker._text), picker._no_ocr)
            shot(skin + "-1panel")
            key("D2"); shot(skin + "-2speaking"); key("D2")
            key("Return"); shot(skin + "-3wait")
            shows[-1](ANSWER[:22], "", "", None); time.sleep(.5); shot(skin + "-4stream")
            shows[-1](ANSWER, ORIG, "", 1.3); time.sleep(.6); shot(skin + "-5done")
            ui(lambda: picker._command("an:speak")); shot(skin + "-6speakanswer")
            ui(lambda: picker._command("an:copy")); shot(skin + "-7copied")
            key("A"); shot(skin + "-8tool"); key("A")
            key("D4"); key("D3"); shows[-1]("- 這是終端機的說明\n" * 16, "", "回覆超過長度上限", 2.1); time.sleep(.6); shot(skin + "-9points")
            ui(lambda: picker._command("more")); shot(skin + "-10unfolded")
            ui(lambda: picker._command("an:retry")); shows[-1]("", "", "沒有連線到引擎，請檢查網路後再試一次", .4); time.sleep(.5); shot(skin + "-11failed")
            key("Escape"); shot(skin + "-12closedanswer")
            key("Escape"); key("D3"); time.sleep(.5); print("PICKED", [(p.action, len(p.text), p.spot, p.above) for p in picked])
            shot(skin + "-13after")
            if picker._form is not None: ui(lambda: picker._close(None))
        # A box low on the screen: the answer grows upwards.
        picker.open(SKIN_PALETTES["midnight"], picked.append, lambda: None, desk=desk, motion="full"); time.sleep(1)
        ui(lambda: picker._press_at((110, 560)), .1); ui(lambda: picker._move_to((300, 600)), .1); ui(lambda: picker._move_to((700, 730)), .1); ui(lambda: picker._release_at((700, 730)), 1.5)
        shot("low-1"); key("Return"); shows[-1](ANSWER * 3, ORIG, "", 1.3); time.sleep(.6); shot("low-2")
        ui(lambda: picker._close(None))
    except Exception:
        traceback.print_exc()
    finally:
        host.BeginInvoke(Action(host.Close))
host.Shown += lambda *_: threading.Thread(target=run, daemon=True).start()
threading.Timer(100, lambda: __import__("os")._exit(3)).start()
WF.Application.Run(host)
__import__("os")._exit(0)
