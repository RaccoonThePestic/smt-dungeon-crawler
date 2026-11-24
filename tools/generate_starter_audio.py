#!/usr/bin/env python3
"""Generate original starter audio (no copyrighted music).

Creates a looping dungeon theme and the two SFX the game looks up:
    assets/audio/music/dungeon.ogg   (or .wav if ffmpeg is unavailable)
    assets/audio/sfx/chest.wav
    assets/audio/sfx/encounter.wav

All sounds are synthesized here with the standard library (sine waves
with per-note envelopes) — nothing is downloaded. Re-run any time to
restore the defaults; your own files are NOT overwritten unless
--force is passed.

Usage:
    python tools/generate_starter_audio.py
    python tools/generate_starter_audio.py --force
"""
import argparse
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SR = 22050  # sample rate; mono 16-bit is plenty for chiptune-style SFX


def midi(m):
    return 440.0 * 2.0 ** ((m - 69) / 12.0)


def _add(buf, start, freq, dur, vol, harmonics=((1, 1.0), (2, 0.35), (3, 0.12))):
    """Add a decaying sine note (with harmonics) into buf at `start` (seconds)."""
    n0 = int(start * SR)
    n = int(dur * SR)
    for i in range(n):
        t = i / SR
        env = math.exp(-3.0 * t / dur) * min(1.0, i / (0.01 * SR))
        s = sum(a * math.sin(2.0 * math.pi * f * freq * t) for f, a in harmonics)
        idx = n0 + i
        if idx < len(buf):
            buf[idx] += vol * env * s


def _write_wav(path, buf):
    peak = max((abs(x) for x in buf), default=0.0) or 1.0
    scale = 0.85 / peak
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1.0, min(1.0, x * scale)) * 32767)) for x in buf))


def dungeon_theme():
    """32 s seamless loop: A-minor drone + slow pad chords + sparse arpeggio.
    8 bars x 4 s; the chord sequence returns to Am, and every voice is
    periodic over the full 32 s so the loop point has no click."""
    dur = 32.0
    buf = [0.0] * int(dur * SR)
    # Bars: Am, Am, F, F, C, G, Dm, E  (midi notes)
    chords = [
        [57, 60, 64], [57, 60, 64], [53, 57, 60], [53, 57, 60],
        [48, 55, 60], [55, 59, 62], [50, 57, 62], [52, 56, 59],
    ]
    for bar, chord in enumerate(chords):
        t0 = bar * 4.0
        # Low drone on the chord root, two octaves down.
        _add(buf, t0, midi(chord[0] - 24), 4.0, 0.30, harmonics=((1, 1.0), (2, 0.2)))
        for note in chord:
            _add(buf, t0, midi(note - 12), 4.0, 0.16)
        # Sparse arpeggio, one note per beat, cycling the chord tones up an octave.
        for beat in range(4):
            note = chord[beat % len(chord)] + 12
            _add(buf, t0 + beat, midi(note), 1.2, 0.10)
    # Fade the very start/end (100 ms) so the loop point is inaudible.
    fade = int(0.1 * SR)
    for i in range(fade):
        buf[i] *= i / fade
        buf[-1 - i] *= i / fade
    return buf


def chest_sfx():
    """Bright 4-note chime: C5 E5 G5 C6."""
    buf = [0.0] * int(1.4 * SR)
    for i, note in enumerate([72, 76, 79, 84]):
        _add(buf, i * 0.12, midi(note), 0.9, 0.35)
    return buf


def encounter_sfx():
    """Low dissonant sting: A2 + Bb2 cluster, then a falling tone."""
    buf = [0.0] * int(1.6 * SR)
    _add(buf, 0.0, midi(45), 1.4, 0.40, harmonics=((1, 1.0), (2, 0.5), (3, 0.2)))
    _add(buf, 0.0, midi(46), 1.4, 0.35, harmonics=((1, 1.0), (2, 0.4)))
    _add(buf, 0.05, midi(69), 0.5, 0.12)  # high ping, then silence
    return buf


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--force", action="store_true", help="overwrite existing audio files")
    args = ap.parse_args()

    music_dir = os.path.join(ROOT, "assets", "audio", "music")
    sfx_dir = os.path.join(ROOT, "assets", "audio", "sfx")
    os.makedirs(music_dir, exist_ok=True)
    os.makedirs(sfx_dir, exist_ok=True)

    made = []
    for name, buf in (("chest.wav", chest_sfx()), ("encounter.wav", encounter_sfx())):
        path = os.path.join(sfx_dir, name)
        if os.path.exists(path) and not args.force:
            print(f"skip (exists): {os.path.relpath(path, ROOT)}")
            continue
        _write_wav(path, buf)
        made.append(path)

    # Dungeon theme: prefer OGG (README's preferred format); fall back to WAV.
    ogg = os.path.join(music_dir, "dungeon.ogg")
    wav = os.path.join(music_dir, "dungeon.wav")
    if (os.path.exists(ogg) or os.path.exists(wav)) and not args.force:
        print(f"skip (exists): {os.path.relpath(ogg, ROOT)}")
    else:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_wav = os.path.join(tmp, "dungeon.wav")
            _write_wav(tmp_wav, dungeon_theme())
            if shutil.which("ffmpeg"):
                subprocess.run(
                    ["ffmpeg", "-y", "-v", "error", "-i", tmp_wav, "-c:a", "libvorbis",
                     "-q:a", "4", ogg], check=True)
                if os.path.exists(wav):
                    os.remove(wav)
                made.append(ogg)
            else:
                shutil.copy2(tmp_wav, wav)
                made.append(wav)
    for p in made:
        print(f"wrote {os.path.relpath(p, ROOT)} ({os.path.getsize(p)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
