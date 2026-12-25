"""Build the intro soundtrack: narration (Microsoft Edge neural TTS, the same engine
Flit uses), an original procedurally-composed music bed, and UI sound effects.

It also writes timeline.js, stretching each scene of intro.html so it fits its narration.

    uv run --no-project --with edge-tts --with numpy --with imageio-ffmpeg docs/video/build_audio.py

Outputs (in this folder): timeline.js, soundtrack.wav
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import tempfile
import wave
from pathlib import Path

import edge_tts
import imageio_ffmpeg
import numpy as np

HERE = Path(__file__).resolve().parent
SR = 48000
VOICE = "zh-TW-HsiaoChenNeural"
RATE = "+12%"
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

# Minimum length of each scene (the animation needs this long) — see intro.html.
# 0 intro, 1 problem, 2 Alt+Space, 3 Alt+E toolbar (web page → chat box), 4 / palette,
# 5 Alt+W window switcher, 6 web search → computer access, 7 themes, 8 feature cards, 9 outro.
BASE = [2.9, 3.4, 5.1, 9.2, 4.4, 4.6, 7.9, 4.4, 3.4, 3.9]
THEMES = 18


def theme_step(scene_len: float) -> float:
    """Seconds each skin shows in the theme scene (themeStep() in intro.html)."""
    return min(0.23, max(0.15, (scene_len - 1.1) / THEMES))

# Default cue offsets (seconds into their scene) for lines placed with offset None:
# s2b = the "現在，只要一個熱鍵" title card, s4b = the in-place replace half of scene 3,
# s7b = the computer access half of scene 6.
CUE_DEFAULTS = {"s2b": 2.5, "s4b": 5.4, "s7b": 3.7}

# (scene index, offset within scene or None = follow the previous line on a cue, text, cue)
LINES = [
    (0, 0.35, "這是 Flit，Windows 上隨叫隨到的 AI 助手。", None),
    (1, 0.15, "只想查個單字，卻要切視窗、開新對話？", None),
    (1, None, "現在，只要一個熱鍵。", "s2b"),
    (2, 0.15, "按下 Alt 加空白鍵，小窗立刻出現，翻譯馬上整理成卡片，還能直接朗讀。", None),
    (3, 0.35, "在任何地方反白文字，按 Alt 加 E，浮動工具列一鍵翻譯，網頁上直接顯示結果。", None),
    (3, None, "如果是在輸入框裡，就直接原地替換。", "s4b"),
    (4, 0.3, "輸入斜線，快捷網址和十五種離線工具隨手可用，不耗任何額度。", None),
    (5, 0.3, "按 Alt 加 W，打幾個字，就切到你要的視窗。", None),
    (6, 0.3, "開啟網路搜尋，回答會附上來源。", None),
    (6, None, "也能幫你整理電腦裡的檔案，動手前先徵求你同意。", "s7b"),
    (7, 0.3, "十八套暗色與亮色風格，即點即換。", None),
    (8, 0.25, "接上你已有的 Antigravity、Claude 或 Codex，待機幾乎不吃 CPU。", None),
    (9, 1.0, "Flit。隨叫隨到，用完即走。", None),
]


# ---------------------------------------------------------------- narration
async def _tts(text: str, path: Path) -> None:
    await edge_tts.Communicate(text=text, voice=VOICE, rate=RATE).save(str(path))


def load_audio(path: Path) -> np.ndarray:
    wav = path.with_suffix(".wav")
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), str(wav)], check=True)
    with wave.open(str(wav)) as w:
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    # trim leading/trailing silence
    idx = np.where(np.abs(data) > 0.01)[0]
    return data[max(idx[0] - 240, 0): idx[-1] + 2400] if len(idx) else data


def synth_voices(tmp: Path) -> list[np.ndarray]:
    clips = []
    for i, (_, _, text, _) in enumerate(LINES):
        p = tmp / f"line{i}.mp3"
        asyncio.run(_tts(text, p))
        clips.append(load_audio(p))
    return clips


# ---------------------------------------------------------------- timeline
def plan(clips: list[np.ndarray]):
    scenes = list(BASE)
    placements = []  # (scene, offset, clip)
    cues = dict(CUE_DEFAULTS)
    for (sc, off, _, cue), clip in zip(LINES, clips):
        dur = len(clip) / SR
        if off is None:  # follow the previous line, at least at the cue's default offset
            prev_end = placements[-1][1] + len(placements[-1][2]) / SR
            off = max(CUE_DEFAULTS[cue], prev_end + 0.3)
            cues[cue] = off - 0.05
        placements.append((sc, off, clip))
        tail = 1.4 if sc == len(BASE) - 1 else 0.55
        # the second half of scenes 3 and 6 needs this much animation after its cue
        need = cues[cue] + {"s4b": 3.4, "s7b": 4.2}.get(cue, 0) if cue else 0
        scenes[sc] = max(scenes[sc], off + dur + tail, need)
    scenes = [round(s, 3) for s in scenes]
    starts = np.concatenate([[0], np.cumsum(scenes)[:-1]])
    return scenes, starts, placements, {k: round(v, 3) for k, v in cues.items()}


# ---------------------------------------------------------------- synthesis helpers
def t_axis(sec: float) -> np.ndarray:
    return np.arange(int(sec * SR)) / SR


def midi(n: float) -> float:
    return 440.0 * 2 ** ((n - 69) / 12)


def lowpass(x: np.ndarray, cutoff: float) -> np.ndarray:
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    return np.fft.irfft(X / np.sqrt(1 + (f / cutoff) ** 4), len(x))


def highpass(x: np.ndarray, cutoff: float) -> np.ndarray:
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    r = (f / cutoff) ** 4
    return np.fft.irfft(X * np.sqrt(r / (1 + r)), len(x))


def add(buf: np.ndarray, sig: np.ndarray, at: float, gain: float = 1.0) -> None:
    i = int(at * SR)
    if i >= len(buf):
        return
    n = min(len(sig), len(buf) - i)
    buf[i:i + n] += sig[:n] * gain


rng = np.random.default_rng(7)


# ---------------------------------------------------------------- music (original)
# 100 BPM, Fmaj9 – G6 – Am9 – Em7, soft synth pad + pluck arpeggio + sub + light drums.
BPM = 100
BEAT = 60 / BPM
BAR = 4 * BEAT
CHORDS = [
    (41, [53, 57, 60, 64, 67]),  # Fmaj9
    (43, [55, 59, 62, 64, 69]),  # G6/9
    (45, [57, 60, 64, 67, 71]),  # Am9
    (40, [55, 59, 62, 64, 67]),  # Em7
]


def pad_note(freq: float, sec: float) -> np.ndarray:
    t = t_axis(sec)
    s = sum(np.sin(2 * np.pi * freq * d * t + rng.uniform(0, 6)) for d in (0.996, 1.0, 1.004))
    s += 0.35 * sum(np.sin(2 * np.pi * 2 * freq * d * t) for d in (0.998, 1.002))
    env = np.minimum(1, t / 0.6) * np.minimum(1, (sec - t) / 0.5)
    return s * env


def pluck(freq: float, sec: float = 0.9) -> np.ndarray:
    t = t_axis(sec)
    s = np.sin(2 * np.pi * freq * t) + 0.4 * np.sin(4 * np.pi * freq * t) * np.exp(-t * 9) + 0.15 * np.sin(6 * np.pi * freq * t) * np.exp(-t * 14)
    return s * np.exp(-t * 4.5) * np.minimum(1, t / 0.004)


def kick() -> np.ndarray:
    t = t_axis(0.45)
    f = 45 + 85 * np.exp(-t * 28)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 7.5)


def hat() -> np.ndarray:
    t = t_axis(0.08)
    return highpass(rng.standard_normal(len(t)), 7000) * np.exp(-t * 60)


def snare() -> np.ndarray:
    t = t_axis(0.25)
    n = lowpass(highpass(rng.standard_normal(len(t)), 1500), 8000) * np.exp(-t * 22)
    return n + 0.5 * np.sin(2 * np.pi * 190 * t) * np.exp(-t * 30)


def music(total: float, drums_from: float, drums_to: float) -> np.ndarray:
    buf_pad = np.zeros(int((total + 3) * SR))
    buf_pl = np.zeros_like(buf_pad)
    buf_bass = np.zeros_like(buf_pad)
    buf_dr = np.zeros_like(buf_pad)
    n_bars = int(np.ceil(total / BAR)) + 1
    k, h, sn = kick(), hat(), snare()
    for b in range(n_bars):
        t0 = b * BAR
        root, notes = CHORDS[b % 4]
        for n in notes:
            add(buf_pad, pad_note(midi(n), BAR + 0.6), t0, 0.06)
        add(buf_bass, pad_note(midi(root), BAR), t0, 0.22)
        arp = [notes[i] + 12 for i in (0, 2, 4, 3, 1, 3, 2, 4)]
        for i, n in enumerate(arp):
            add(buf_pl, pluck(midi(n)), t0 + i * BEAT / 2, 0.11 if i % 2 == 0 else 0.07)
        for beat in range(4):
            tb = t0 + beat * BEAT
            if drums_from <= tb < drums_to:
                if beat in (0, 2):
                    add(buf_dr, k, tb, 0.55)
                if beat in (1, 3):
                    add(buf_dr, sn, tb, 0.13)
                add(buf_dr, h, tb + BEAT / 2, 0.06)
                add(buf_dr, h, tb, 0.03)
    pad = lowpass(buf_pad, 2200)
    out = pad + lowpass(buf_pl, 5000) + lowpass(buf_bass, 300) + buf_dr
    return out[: int(total * SR)]


# ---------------------------------------------------------------- sound effects
def sfx_click() -> np.ndarray:
    t = t_axis(0.05)
    return (lowpass(rng.standard_normal(len(t)), 5000) * 0.6 + np.sin(2 * np.pi * 1800 * t)) * np.exp(-t * 140)


def sfx_tick() -> np.ndarray:
    t = t_axis(0.06)
    return np.sin(2 * np.pi * 2600 * t) * np.exp(-t * 90)


def sfx_pop() -> np.ndarray:
    t = t_axis(0.35)
    f = 300 + 600 * np.exp(-t * 18)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 12)


def sfx_blip(n: int) -> np.ndarray:
    return pluck(midi(76 + n), 0.5) * 0.8


def sfx_whoosh(sec: float = 0.6) -> np.ndarray:
    t = t_axis(sec)
    env = np.sin(np.pi * t / sec) ** 2
    return lowpass(highpass(rng.standard_normal(len(t)), 600), 4000) * env


def sfx_riser(sec: float = 1.6) -> np.ndarray:
    t = t_axis(sec)
    noise = highpass(rng.standard_normal(len(t)), 900) * (t / sec) ** 2.5
    tone = np.sin(2 * np.pi * np.cumsum(220 + 660 * (t / sec) ** 2) / SR) * (t / sec) ** 2 * 0.3
    return noise * 0.5 + tone


def sfx_impact() -> np.ndarray:
    t = t_axis(1.4)
    boom = np.sin(2 * np.pi * np.cumsum(38 + 60 * np.exp(-t * 10)) / SR) * np.exp(-t * 3)
    return boom + lowpass(rng.standard_normal(len(t)), 900) * np.exp(-t * 9) * 0.4


def sfx_chime() -> np.ndarray:
    out = np.zeros(int(1.6 * SR))
    for i, n in enumerate((76, 81, 83, 88)):
        add(out, pluck(midi(n), 1.4) * 0.5, i * 0.07)
    return out


def effects(total: float, st, cue, scenes) -> np.ndarray:
    buf = np.zeros(int(total * SR))
    s1, s2, s3, s4, s5, s6, s7, s8, s9, s10 = st
    add(buf, sfx_chime(), s1 + 0.15, 0.35)
    for i in range(4):  # strike-throughs
        add(buf, sfx_tick(), s2 + cue["s2b"] - 0.9 + i * 0.1, 0.18)
    add(buf, sfx_impact(), s2 + cue["s2b"], 0.45)
    add(buf, sfx_riser(1.4), s3 + 0.5 - 1.4, 0.18)
    add(buf, sfx_click(), s3 + 0.5, 0.5); add(buf, sfx_click(), s3 + 0.58, 0.5)
    add(buf, sfx_whoosh(0.5), s3 + 0.95, 0.25); add(buf, sfx_pop(), s3 + 1.1, 0.35)
    add(buf, sfx_click(), s3 + 1.75, 0.25); add(buf, sfx_click(), s3 + 2.0, 0.25)
    add(buf, sfx_tick(), s3 + 2.35, 0.25)
    for i in range(3):
        add(buf, sfx_blip(i * 2), s3 + 2.98 + i * 0.16, 0.22)
    # scene 4, part A (web page): Alt+E → toolbar → "1" → result card
    add(buf, sfx_whoosh(0.6), s4 + 0.05, 0.18)
    for i in range(2):
        add(buf, sfx_click(), s4 + 2.4 + i * 0.07, 0.45)
    add(buf, sfx_pop(), s4 + 2.7, 0.3)
    add(buf, sfx_tick(), s4 + 3.2, 0.3)
    add(buf, sfx_blip(4), s4 + 4.0, 0.25)
    # part B (chat input): Alt+E → toolbar → "1" → replaced in place
    b4 = s4 + cue["s4b"]
    add(buf, sfx_whoosh(0.5), b4 - 0.1, 0.16)
    for i in range(2):
        add(buf, sfx_click(), b4 + 0.95 + i * 0.07, 0.45)
    add(buf, sfx_pop(), b4 + 1.2, 0.3)
    add(buf, sfx_tick(), b4 + 1.7, 0.3)
    add(buf, sfx_chime(), b4 + 2.5, 0.3)
    # scene 5: "/" palette, typing, result card
    add(buf, sfx_whoosh(0.5), s5, 0.18)
    add(buf, sfx_click(), s5 + 0.6, 0.35); add(buf, sfx_pop(), s5 + 0.72, 0.25)
    for i in range(3):
        add(buf, sfx_tick(), s5 + 1.1 + i * 0.2, 0.12)
    for i in range(8):
        add(buf, sfx_click(), s5 + 1.95 + i * 0.095, 0.16)
    add(buf, sfx_click(), s5 + 2.9, 0.45); add(buf, sfx_blip(2), s5 + 3.1, 0.25)
    # scene 6: Alt+W → switcher list → type "code" → Enter → the editor comes forward
    add(buf, sfx_click(), s6 + 0.45, 0.5); add(buf, sfx_click(), s6 + 0.53, 0.5)
    add(buf, sfx_whoosh(0.5), s6 + 0.95, 0.25); add(buf, sfx_pop(), s6 + 1.1, 0.35)
    for i in range(4):
        add(buf, sfx_click(), s6 + 1.81 + i * 0.125, 0.18)
    add(buf, sfx_tick(), s6 + 1.83, 0.14); add(buf, sfx_tick(), s6 + 1.96, 0.14)
    add(buf, sfx_click(), s6 + 2.7, 0.5)
    add(buf, sfx_whoosh(0.5), s6 + 2.9, 0.2); add(buf, sfx_blip(5), s6 + 3.15, 0.25)
    # scene 7, part A: question → search → sources → answer
    add(buf, sfx_whoosh(0.5), s7, 0.18); add(buf, sfx_pop(), s7 + 0.45, 0.2)
    add(buf, sfx_tick(), s7 + 0.85, 0.2); add(buf, sfx_blip(2), s7 + 1.6, 0.2); add(buf, sfx_blip(4), s7 + 2.1, 0.2)
    # part B: approval card → allow → done
    b7 = s7 + cue["s7b"]
    add(buf, sfx_whoosh(0.5), b7 - 0.2, 0.18); add(buf, sfx_pop(), b7 + 0.85, 0.3)
    add(buf, sfx_click(), b7 + 2.42, 0.5); add(buf, sfx_chime(), b7 + 2.65, 0.28)
    # scene 8: themes, scene 9: feature cards, scene 10: outro
    add(buf, sfx_whoosh(0.5), s8, 0.18)
    step = theme_step(scenes[7])
    for i in range(1, THEMES):
        add(buf, sfx_tick(), s8 + 0.55 + i * step, 0.11)
    for i in range(4):
        add(buf, sfx_blip(i), s9 + 0.38 + i * 0.13, 0.16)
    add(buf, sfx_click(), s10 + 0.45, 0.5)
    add(buf, sfx_whoosh(0.5), s10 + 0.5, 0.2)
    add(buf, sfx_chime(), s10 + 1.0, 0.4)
    return buf


# ---------------------------------------------------------------- mix
def smooth(env: np.ndarray, sec: float) -> np.ndarray:
    k = int(sec * SR)
    c = np.cumsum(np.concatenate([np.zeros(k), env]))
    return (c[k:] - c[:-k]) / k


def main() -> None:
    with tempfile.TemporaryDirectory() as td:
        clips = synth_voices(Path(td))
    scenes, starts, placements, cues = plan(clips)
    total = float(sum(scenes))

    voice = np.zeros(int(total * SR))
    for sc, off, clip in placements:
        add(voice, clip / (np.max(np.abs(clip)) + 1e-9), starts[sc] + off, 0.8)

    mus = music(total, drums_from=starts[2], drums_to=starts[9] + 0.3)
    mus /= np.max(np.abs(mus)) + 1e-9
    # duck the music under the narration
    active = (np.abs(voice) > 0.02).astype(np.float32)
    duck = 1 - 0.55 * np.clip(smooth(smooth(active, 0.25), 0.25) * 3, 0, 1)
    fade = np.minimum(1, t_axis(total) / 1.2) * np.clip((total - t_axis(total)) / 2.0, 0, 1)
    mix = voice + mus * 0.32 * duck * fade + effects(total, starts, cues, scenes)
    mix = np.tanh(mix * 1.1) / np.tanh(1.1)
    mix *= 0.89 / (np.max(np.abs(mix)) + 1e-9)

    stereo = np.stack([mix, mix], axis=1)
    with wave.open(str(HERE / "soundtrack.wav"), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((stereo * 32767).astype(np.int16).tobytes())

    (HERE / "timeline.js").write_text(
        "// Generated by build_audio.py: scene lengths fitted to the narration.\n"
        f"window.TIMELINE = {json.dumps({'scenes': scenes, 'cues': cues})};\n", encoding="utf-8")
    print("scenes:", scenes, "cues:", cues, f"total {total:.2f}s")


if __name__ == "__main__":
    main()
