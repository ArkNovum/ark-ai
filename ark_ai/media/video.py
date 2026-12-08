"""Video local: se extraen unos pocos fotogramas con ffmpeg y se describen con el modelo de visión."""
from __future__ import annotations

import asyncio
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Awaitable, Callable

from ark_ai import paths


class VideoError(Exception):
    pass


def _duration(path: Path) -> float:
    exe = shutil.which("ffprobe")
    if not exe:
        raise VideoError("Falta ffprobe (instala ffmpeg).")
    out = subprocess.run([exe, "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True, timeout=20)
    try:
        return float(out.stdout.strip())
    except ValueError as e:
        raise VideoError("No pude leer la duración del video.") from e


def extract_frames(path: Path, n: int, workdir: Path) -> list[tuple[float, Path]]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise VideoError("Falta ffmpeg. Instálalo con el gestor de paquetes de tu distribución.")
    dur = _duration(path)
    frames = []
    for i in range(n):
        t = dur * (i + 0.5) / n
        out = workdir / f"f{i}.jpg"
        res = subprocess.run([ffmpeg, "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(path),
                              "-frames:v", "1", "-vf", "scale=768:-2", str(out)],
                             capture_output=True, timeout=60)
        if res.returncode == 0 and out.exists():
            frames.append((t, out))
    if not frames:
        raise VideoError("No pude extraer fotogramas del video.")
    return frames


async def describe_video(path: Path, n: int, describe: Callable[[bytes, str], Awaitable[str]]) -> str:
    n = max(1, min(8, n))
    base = paths.ensure_private_dir(paths.runtime_dir())
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        frames = await asyncio.to_thread(extract_frames, path, n, Path(tmp))
        lines = []
        for t, f in frames:
            text = await describe(f.read_bytes(), "Describe what is happening in this video frame, briefly.")
            lines.append(f"[{int(t // 60):02d}:{int(t % 60):02d}] {text}")
    return "\n".join(lines)
