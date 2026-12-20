# SPDX-License-Identifier: GPL-3.0-only
"""A video's length (ffprobe) and putting the music into it (ffmpeg). Both come with ffmpeg: brew install ffmpeg."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path


def _tool(name):
    path = shutil.which(name)
    if not path:
        raise ValueError(f"{name} is not installed (macOS: brew install ffmpeg)")
    return path


def duration(video) -> float:
    """the video's length in seconds"""
    video = Path(video).expanduser()
    if not video.exists():
        raise ValueError(f"no such video: {video}")
    out = subprocess.run([_tool("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "json",
                          str(video)], capture_output=True, text=True)
    try:
        return float(json.loads(out.stdout)["format"]["duration"])
    except (KeyError, ValueError, TypeError):
        raise ValueError(f"ffprobe could not read the length of {video}: {out.stderr.strip()[:200]}") from None


def mux(video, wav, out) -> Path:
    """the video with the music as its sound (the video's own sound is replaced; the picture is copied as is)"""
    out = Path(out).expanduser()
    r = subprocess.run([_tool("ffmpeg"), "-y", "-v", "error", "-i", str(Path(video).expanduser()), "-i", str(wav),
                        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k",
                        "-shortest", str(out)], capture_output=True, text=True)
    if r.returncode:
        raise ValueError(f"ffmpeg could not make {out}: {r.stderr.strip()[:300]}")
    return out
