# video-dna

**Watch and measure any video's editing DNA** — from a local file or a URL.

Point it at a reel, short, or reference edit and it indexes the video the way
an editor (or an AI agent) would want to see it: timestamped contact sheets to
look at, a word-timestamped transcript to read, and the numbers that explain
why the edit works.

## What it measures

| Metric | Why it matters |
| --- | --- |
| Cuts per minute + median shot length | How fast the edit actually moves |
| Cut timestamps + every shot length | Where the pace changes |
| Words per minute | Narration pace (over ~200 wpm reads as frantic) |
| Integrated loudness (LUFS) + true peak | Whether it will sound right on a phone |
| Silences | Dead moments over ~0.7s where viewers drop off |
| Colour palette | The look, as hex codes |
| Transcript with word timestamps | Hook, structure, caption timing |
| Contact sheets | Labelled frames across the whole video, at a glance |

## Install

Requires Python 3.10+ and [FFmpeg](https://ffmpeg.org/download.html) on PATH.

```bash
git clone https://github.com/zxather19/video-dna
cd video-dna
pip install .
```

## Usage

```bash
# Local file
video-dna my-reel.mp4 --out analysis/

# Any yt-dlp-supported URL (YouTube, Instagram, TikTok, direct MP4, ...)
video-dna "https://www.youtube.com/watch?v=..." --out analysis/

# Compare your edit against a reference
video-dna reference.mp4 --compare my-edit.mp4 --out analysis/
```

Output in `--out` (default `video-dna-out/`):

- `report.json` — every metric, cut, word timestamp and frame time
- `transcript.txt` — timestamped transcript
- `contact-sheet-*.jpg` — frames labelled with timestamps
- `comparison.json` — with `--compare`, each metric graded
  **match / close / off**, plus the single biggest gap to fix first

Useful flags: `--max-frames N` for denser sampling on fast edits,
`--scene-threshold` to tune cut detection, `--model base.en` for a more
accurate transcript, `--no-transcribe` to skip speech entirely.

## Example

Real output from a 15-second test reel (full report in
[`examples/sample-report.json`](examples/sample-report.json)):

```json
{
  "duration_s": 15.0,
  "width": 1080,
  "height": 1920,
  "cuts_s": [],
  "editing_dna": {
    "cuts_per_minute": 0.0,
    "median_shot_length_s": 15.0,
    "words_per_minute": 140,
    "loudness": { "integrated_lufs": -13.26, "true_peak_db": -1.45 },
    "silences_s": [[14.04, 15.0]],
    "palette": ["#0d1327", "#0e132a", "#10152d"]
  }
}
```

One continuous shot, 140 wpm narration, −13.3 LUFS — and a dead second of
silence at the end worth trimming. That's the point: the numbers tell you
what to fix.

And a comparison run against a 27-second 3D short:

```text
comparison (reference vs yours):
  cuts_per_minute: 0.0 -> 0.0  [match]
  median_shot_length_s: 15.0 -> 27.0  [off]
  words_per_minute: 140 -> 151  [match]
  integrated_lufs: -13.26 -> -15.58  [close]
  biggest gap: median_shot_length_s
```

## How it works

- **yt-dlp** downloads URL sources; local files are indexed in place
- **FFmpeg** scene detection finds hard cuts, `loudnorm` + `silencedetect`
  measure audio, frames are sampled evenly plus just after every cut
- **faster-whisper** transcribes locally with word timestamps — no API key,
  nothing leaves your machine
- **Pillow** builds the contact sheets and extracts the palette

## Limitations

- Cut detection catches hard cuts well and can miss soft dissolves — treat it
  as sampled evidence, not ground truth. A single continuous shot correctly
  reports zero cuts.
- Contact sheets sample frames, so a very brief moment between frames can be
  missed. Raise `--max-frames` for dense detail.
- No OCR: on-screen text is read from the contact sheets themselves.

## Development

```bash
pip install pytest Pillow
python -m pytest tests/ -q
```

## License

MIT
