import sys, time, io, base64, threading, ctypes
sys.path.insert(0, "app")
import hotkey; hotkey.enable_per_monitor_dpi()
import clr
clr.AddReference("System.Windows.Forms"); clr.AddReference("System.Drawing")
import System.Windows.Forms as WF, System.Drawing as D
from System import Action
from PIL import ImageGrab
import selection_tooltip as st
from text_diff import compare
from quick_answer import quick_answer
u = ctypes.WinDLL("user32")
OLD = "Hi Anna, I want to ask about the report, can you send me it before Friday? If have any problem please tell me, thanks."
NEW = "Hi Anna, I'd like to ask about the report. Could you send it to me by Friday? If there are any problems, please let me know. Thanks."
ACTS = [{"id": "t", "name": "翻譯", "icon": "languages"}, {"id": "p", "name": "中文潤飾", "icon": "feather"}]
host = WF.Form(); host.Text = "host"; host.BackColor = D.Color.White; host.Width = 900; host.Height = 700
host.StartPosition = WF.FormStartPosition.Manual; host.Left = 0; host.Top = 0
got = []; ran = []; motion = ["off"]
tip = st.FloatingSelectionTooltip(get_host_form=lambda: host, on_select_action=lambda i, t: ran.append(i), on_custom=lambda t: None,
    on_dismiss=lambda r: got.append("dismiss"), on_copy_result=lambda t: got.append(("copy", t)), on_paste_result=lambda t: got.append(("paste", t)),
    get_motion=lambda: motion[0], on_speak=lambda *a: None)
A = {"x": 450, "y": 330, "top": 320, "bottom": 345, "workLeft": 0, "workTop": 0, "workRight": 1024, "workBottom": 740, "dpi": 96}
fail = []
def ui(fn):
    out = []
    def f():
        try: out.append(fn())
        except Exception as e:
            import traceback; traceback.print_exc(); fail.append(repr(e))
    host.Invoke(Action(f)); return out[0] if out else None
def shot(name, wait=0.5):
    time.sleep(wait); x, y, w, h = ui(tip._real_rect)
    im = ImageGrab.grab((max(0, x - 12), max(0, y - 12), x + w + 12, y + h + 12)); b = io.BytesIO(); im.save(b, "PNG", optimize=True)
    d = base64.b64encode(b.getvalue()).decode()
    print(f"SHOT {name} {w}x{h}")
    for i in range(0, len(d), 4000): print(f"B64 {name} {d[i:i+4000]}")
def check(n, ok): print(("OK " if ok else "BAD ") + n, flush=True); ok or fail.append(n)
def key(vk): u.PostMessageW(ctypes.c_void_p(tip._form_hwnd), 0x100, vk, 0); time.sleep(0.25)
def find(kind, **k): return next(r for r in tip._rects if r[4]["kind"] == kind and all(r[4].get(a) == b for a, b in k.items()))
def click(r): u.PostMessageW(ctypes.c_void_p(tip._form_hwnd), 0x201, 1, (r[1] + r[3] // 2) << 16 | (r[0] + min(r[2] // 2, 8))); u.PostMessageW(ctypes.c_void_p(tip._form_hwnd), 0x202, 0, 0); time.sleep(0.25)
def diffcard(skin, old=OLD, new=NEW, zoom=100, dpi=96):
    tip.show(old, ACTS, {**A, "dpi": dpi}, skin_id=skin, ui_zoom=zoom); time.sleep(.2); tip.show_busy("商務英文潤飾", card=True); time.sleep(.3)
    tip.show_changes("商務英文潤飾", compare(old, new), 1.4); time.sleep(.3)
def run():
    try:
        for skin in ("sakura-night", "nordic"):
            diffcard(skin); shot("diff-" + skin)
        before = [r[:4] for r in tip._rects]
        click(find("change", piece=1)); check("click turns a change back", tip._drawn.pieces[1].off and "I want to ask" in tip._result_text)
        check("nothing moved", before == [r[:4] for r in tip._rects]); shot("diff-off")
        key(13); check("Enter replaces", got and got[-1][0] == "paste" and got[-1][1].startswith("Hi Anna, I want to ask about the report. Could")); check("hidden", not tip._visible)
        long_old = "\n".join("這個功能我下午會補上測試，第 %d 項也麻煩你看一下。" % i for i in range(40)); long_new = "\n".join("這項功能我會在下午補上測試，第 %d 項也請你看一下。" % i for i in range(40))
        t = time.perf_counter(); diffcard("midnight", long_old, long_new); print("long card s", round(time.perf_counter() - t - .8, 3)); shot("diff-long")
        for vk, up in ((40, 1), (34, 2)):
            top = tip._drawn_top; key(vk); check(f"key {vk} scrolls", tip._drawn_top > top)
        t = time.perf_counter(); ui(lambda: tip._scroll_drawn(-1)); print("scroll ms", round((time.perf_counter() - t) * 1000, 1))
        top = tip._drawn_top; u.PostMessageW(ctypes.c_void_p(tip._form_hwnd), 0x20A, 120 << 16, 0); time.sleep(.2); check("wheel", tip._drawn_top < top)
        shot("diff-long-scrolled"); key(27); check("Esc closes", not tip._visible)
        diffcard("midnight", zoom=100, dpi=144); shot("diff-150"); tip.hide(); time.sleep(.2)
        for n, text in (("time", "1798550878"), ("sum", "1,280 × 1.05 + 300"), ("colour", "#F472B6")):
            tip.show(text, ACTS, A, skin_id="sakura-night" if n != "sum" else "nordic", quick=quick_answer(text)); shot("quick-" + n)
        w = tip._layout_size; click(find("form", form=1)); check("another form", tip._result_text.startswith("hsl")); check("same size", w == tip._layout_size); shot("quick-form")
        key(13); check("Enter copies", got[-1] == ("copy", "hsl(329, 86%, 70%)"))
        key(9); check("Tab brings the actions", tip._mode == "actions"); shot("bar")
        key(13); check("Enter runs the first", ran[-1:] == ["t"])
        tip.show("#F472B6", ACTS, A, quick=quick_answer("#F472B6")); time.sleep(.3); key(50); check("2 runs an action", ran[-1:] == ["p"])
        tip.hide(); time.sleep(.2); motion[0] = "full"; diffcard("sakura-night"); shot("diff-full-motion", 1.5); check("still up", tip._visible)
        tip.show_result("翻譯", "普通的結果", elapsed=1.0); shot("plain-after", 1.2); check("plain card again", tip._drawn is None and tip._result_box.Visible)
        tip.show("#F472B6", ACTS, A, skin_id="midnight", quick=quick_answer("#F472B6")); shot("quick-full-motion", 1.2)
        check("no paint errors", tip._paint_errors == 0)
    except Exception:
        import traceback; traceback.print_exc(); fail.append("script")
    finally:
        print("FAILED" if fail else "ALL OK", fail, flush=True); host.BeginInvoke(Action(WF.Application.Exit))
host.Shown += lambda s, e: threading.Thread(target=run, daemon=True).start()
WF.Application.Run(host)
sys.exit(bool(fail))
