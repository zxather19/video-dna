#!/usr/bin/env python3
"""Index a video so a human — or an AI agent — can watch and measure it.

Writes report.json, transcript.txt and timestamped contact sheets, and
measures the edit itself: cuts per minute, shot lengths, words per minute,
loudness, silences and colour palette. Optionally compares two edits and
reports where they match, come close, or diverge.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import wave
from pathlib import Path

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "C:/Windows/Fonts/arialbd.ttf",
]


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def require(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        sys.exit(f"error: {tool} not found on PATH — install FFmpeg first "
                 f"(https://ffmpeg.org/download.html)")
    return path


def probe(path: Path) -> dict:
    r = run([require("ffprobe"), "-v", "error", "-show_entries",
             "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate",
             "-of", "json", str(path)])
    if r.returncode != 0:
        sys.exit(f"error: could not probe {path}: {r.stderr.strip()[-300:]}")
    return json.loads(r.stdout)


def download(url: str, out: Path) -> Path:
    target = out / "source.mp4"
    yt_dlp = shutil.which("yt-dlp")
    cmd = [yt_dlp] if yt_dlp else [sys.executable, "-m", "yt_dlp"]
    r = run(cmd + ["-f", "mp4/best[ext=mp4]/best", "--no-playlist",
                   "-o", str(target), url])
    if r.returncode != 0 or not target.exists():
        sys.exit(f"error: download failed: {r.stderr.strip()[-500:]}")
    return target


def detect_cuts(path: Path, threshold: float = 0.4) -> list[float]:
    r = run([require("ffmpeg"), "-i", str(path), "-filter:v",
             f"select='gt(scene,{threshold})',showinfo", "-f", "null", "-"])
    return sorted({round(float(m), 2)
                   for m in re.findall(r"pts_time:([0-9.]+)", r.stderr)})


def extract_frames(path: Path, times: list[float], out: Path):
    out.mkdir(parents=True, exist_ok=True)
    frames = []
    for i, t in enumerate(times):
        f = out / f"frame-{i:03d}-{t:.1f}s.jpg"
        run([require("ffmpeg"), "-y", "-v", "error", "-ss", str(t), "-i", str(path),
             "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "4", str(f)])
        if f.exists():
            frames.append((t, f))
    return frames


def contact_sheets(frames, out: Path, cols: int = 4, rows: int = 5) -> list[str]:
    from PIL import Image, ImageDraw, ImageFont

    font = None
    for candidate in FONT_CANDIDATES:
        try:
            font = ImageFont.truetype(candidate, 22)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()

    sheets = []
    per = cols * rows
    for s in range(math.ceil(len(frames) / per)):
        batch = frames[s * per:(s + 1) * per]
        imgs = [Image.open(f) for _, f in batch]
        w = max(i.width for i in imgs)
        h = max(i.height for i in imgs)
        sheet = Image.new("RGB", (cols * w, rows * (h + 30)), (16, 16, 20))
        d = ImageDraw.Draw(sheet)
        for j, ((t, _), img) in enumerate(zip(batch, imgs)):
            x = (j % cols) * w
            y = (j // cols) * (h + 30)
            sheet.paste(img, (x, y + 30))
            d.text((x + 8, y + 4), f"{t:.1f}s", font=font, fill=(255, 220, 80))
        p = out / f"contact-sheet-{s + 1}.jpg"
        sheet.save(p, quality=85)
        sheets.append(p.name)
    return sheets


def transcribe(path: Path, out: Path, model_name: str):
    wav = out / "audio16k.wav"
    run([require("ffmpeg"), "-y", "-v", "error", "-i", str(path),
         "-ar", "16000", "-ac", "1", str(wav)])
    if not wav.exists():
        return [], ""
    try:
        import numpy as np
        from faster_whisper import WhisperModel
    except ImportError:
        print("warning: faster-whisper not installed, skipping transcript",
              file=sys.stderr)
        return [], ""
    with wave.open(str(wav)) as w:
        audio = (np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
                 .astype(np.float32) / 32768.0)
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segs, _ = model.transcribe(audio, word_timestamps=True)
    words, lines = [], []
    for s in segs:
        lines.append(f"[{s.start:.2f}-{s.end:.2f}] {s.text.strip()}")
        for wd in s.words or []:
            words.append({"word": wd.word.strip(),
                          "start": round(float(wd.start), 2),
                          "end": round(float(wd.end), 2)})
    transcript = "\n".join(lines)
    (out / "transcript.txt").write_text(transcript + "\n")
    return words, transcript


def loudness_and_silence(path: Path):
    r = run([require("ffmpeg"), "-i", str(path), "-af",
             "loudnorm=print_format=json,silencedetect=noise=-35dB:d=0.7",
             "-f", "null", "-"])
    loud = {}
    m = re.search(r"\{\s*\"input_i\".*?\}", r.stderr, re.S)
    if m:
        try:
            j = json.loads(m.group(0))
            loud = {"integrated_lufs": float(j["input_i"]),
                    "true_peak_db": float(j["input_tp"])}
        except (ValueError, KeyError):
            pass
    silences = [[round(float(a), 2), round(float(b), 2)] for a, b in
                re.findall(r"silence_start: ([0-9.]+).*?silence_end: ([0-9.]+)",
                           r.stderr, re.S)]
    return loud, silences


def palette(frames) -> list[str]:
    from PIL import Image

    colors = []
    step = max(1, len(frames) // 8)
    for _, f in frames[::step]:
        img = Image.open(f).convert("RGB").resize((40, 40)).quantize(colors=3)
        pal = img.getpalette()
        counts = sorted(img.getcolors(), reverse=True)
        for _count, idx in counts[:2]:
            colors.append("#%02x%02x%02x" % tuple(pal[idx * 3:idx * 3 + 3]))
    return sorted(set(colors))[:8]


def shot_lengths(cuts: list[float], duration: float) -> list[float]:
    bounds = [0.0] + list(cuts) + [duration]
    return [round(b - a, 2) for a, b in zip(bounds, bounds[1:]) if b - a > 0.05]


def frame_budget(duration: float, max_frames: int) -> int:
    if duration <= 30:
        budget = max(12, int(duration * 2))
    elif duration <= 60:
        budget = 40
    elif duration <= 180:
        budget = 60
    else:
        budget = 80
    return min(max_frames, budget)


def analyze(source: str, out: Path, *, max_frames: int = 60,
            scene_threshold: float = 0.4, model: str = "tiny.en",
            transcribe_audio: bool = True) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    src = Path(source)
    video = src if src.exists() else download(source, out)

    info = probe(video)
    duration = float(info["format"]["duration"])
    vstream = next((s for s in info["streams"] if s["codec_type"] == "video"), {})
    cuts = detect_cuts(video, scene_threshold)

    budget = frame_budget(duration, max_frames)
    times = sorted({round(duration * i / budget, 2) for i in range(budget)} |
                   {round(c + 0.15, 2) for c in cuts if c + 0.15 < duration})
    frames = extract_frames(video, times, out / "frames")
    sheets = contact_sheets(frames, out)
    words, transcript = (transcribe(video, out, model)
                         if transcribe_audio else ([], ""))
    loud, silences = loudness_and_silence(video)
    shots = shot_lengths(cuts, duration)

    report = {
        "source": video.name,
        "duration_s": round(duration, 2),
        "width": vstream.get("width"),
        "height": vstream.get("height"),
        "cuts_s": cuts,
        "editing_dna": {
            "cuts_per_minute": round(len(cuts) / duration * 60, 1) if duration else 0,
            "median_shot_length_s": round(statistics.median(shots), 2) if shots else None,
            "shot_lengths_s": shots,
            "words_per_minute": round(len(words) / duration * 60) if duration else 0,
            "loudness": loud,
            "silences_s": silences,
            "palette": palette(frames),
        },
        "contact_sheets": sheets,
        "frame_times_s": [t for t, _ in frames],
        "transcript": transcript,
        "words": words,
    }
    (out / "report.json").write_text(json.dumps(report, indent=1))
    return report


def _verdict(reference: float, mine: float, match: float, close: float) -> str:
    if reference == 0:
        return "match" if mine == 0 else "off"
    gap = abs(mine - reference) / abs(reference)
    return "match" if gap <= match else "close" if gap <= close else "off"


def compare(reference: dict, mine: dict) -> dict:
    """Side-by-side editing-DNA comparison: match / close / off per metric."""
    r, m = reference["editing_dna"], mine["editing_dna"]
    rows = {}
    for key, match, close in [
        ("cuts_per_minute", 0.15, 0.35),
        ("median_shot_length_s", 0.15, 0.35),
        ("words_per_minute", 0.10, 0.25),
    ]:
        if r.get(key) is None or m.get(key) is None:
            continue
        rows[key] = {"reference": r[key], "mine": m[key],
                     "verdict": _verdict(r[key], m[key], match, close)}
    r_lufs = r.get("loudness", {}).get("integrated_lufs")
    m_lufs = m.get("loudness", {}).get("integrated_lufs")
    if r_lufs is not None and m_lufs is not None:
        gap = abs(m_lufs - r_lufs)
        rows["integrated_lufs"] = {
            "reference": r_lufs, "mine": m_lufs,
            "verdict": "match" if gap <= 1.5 else "close" if gap <= 3 else "off",
        }
    biggest = next((k for k, v in rows.items() if v["verdict"] == "off"), None)
    return {"metrics": rows, "biggest_gap": biggest}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="video-dna",
        description="Watch and measure any video's editing DNA.")
    ap.add_argument("source", help="local video file or a yt-dlp-supported URL")
    ap.add_argument("--out", default=None, help="output directory")
    ap.add_argument("--max-frames", type=int, default=60)
    ap.add_argument("--scene-threshold", type=float, default=0.4,
                    help="FFmpeg scene-change threshold for cut detection")
    ap.add_argument("--model", default="tiny.en",
                    help="faster-whisper model (tiny.en, base.en, small.en, ...)")
    ap.add_argument("--no-transcribe", action="store_true")
    ap.add_argument("--compare", default=None, metavar="VIDEO",
                    help="second video (your edit) to compare against the first")
    args = ap.parse_args(argv)

    out = Path(args.out) if args.out else Path("video-dna-out")
    kwargs = dict(max_frames=args.max_frames,
                  scene_threshold=args.scene_threshold, model=args.model,
                  transcribe_audio=not args.no_transcribe)
    report = analyze(args.source, out, **kwargs)
    print(json.dumps({k: report[k] for k in
                      ("source", "duration_s", "width", "height", "cuts_s",
                       "editing_dna", "contact_sheets")}, indent=1))
    if report["transcript"]:
        print("transcript:\n" + report["transcript"])

    if args.compare:
        mine = analyze(args.compare, out / "compare", **kwargs)
        result = compare(report, mine)
        (out / "comparison.json").write_text(json.dumps(result, indent=1))
        print("\ncomparison (reference vs yours):")
        for key, row in result["metrics"].items():
            print(f"  {key}: {row['reference']} -> {row['mine']}  [{row['verdict']}]")
        if result["biggest_gap"]:
            print(f"  biggest gap: {result['biggest_gap']}")
    return 0


if __name__ == "__main__":
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    raise SystemExit(main())
