"""Offline synthetic benchmark. Run from backend with python -m benchmarks.gif_media.

Each case gets a fresh process and one small warm-up. RSS includes Python, Pillow
and the ORM. Timings cover hashing, validation and preview generation, excluding
sample creation, file I/O and database access.
"""
from hashlib import sha256
from io import BytesIO
import json
from multiprocessing import get_context
from statistics import median
import sys
from time import perf_counter_ns, process_time_ns

from PIL import GifImagePlugin, Image, ImageDraw


def sample(side: int, codec: str) -> bytes:
    with Image.new("P", (side, side)) as frame:
        frame.putpalette([0, 0, 0, 40, 180, 0, 250, 130, 100])
        frame.info["transparency"] = 0
        ImageDraw.Draw(frame).rectangle((side // 4, side // 4, side // 2, side // 2), 1)
        if codec == "GIF":
            # Reuse two encoded full-canvas frames to avoid 100 in-memory images.
            header, _ = GifImagePlugin.getheader(frame, info={"loop": 0, "transparency": 0})
            pair = GifImagePlugin.getdata(frame, duration=80, transparency=0)
            with frame.transpose(Image.Transpose.FLIP_LEFT_RIGHT) as other:
                pair += GifImagePlugin.getdata(other, duration=80, transparency=0)
            return b"".join(header) + b"".join(pair) * (50 if side == 1000 else 1) + b";"
        with frame.convert("RGBA" if codec == "PNG" else "RGB") as static:
            data = BytesIO()
            static.save(data, codec)
            return data.getvalue()


def peak_mib() -> float | None:
    # ru_maxrss counts native image buffers too. Units differ on Linux and macOS.
    if sys.platform not in ("linux", "darwin"):
        return None
    import resource

    scale = 1024 * 1024 if sys.platform == "darwin" else 1024
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / scale, 2)


def measure(raw: bytes, codec: str, side: int) -> dict:
    from app.services.ingest import prepare

    warmup = sample(16, codec)
    prepare(warmup, sha256(warmup).hexdigest())
    before = peak_mib()
    elapsed, cpu = [], []
    for _ in range(3):
        start, cpu_start = perf_counter_ns(), process_time_ns()
        item, files = prepare(raw, sha256(raw).hexdigest())
        elapsed.append(perf_counter_ns() - start)
        cpu.append(process_time_ns() - cpu_start)
        assert files["original"] == raw and item.width == item.height == side
        if codec == "GIF":
            assert item.frame_count == (100 if side == 1000 else 2)
            assert item.duration_ms == 80 * item.frame_count
            assert set(files) == {"original", "320", "640"}
    return dict(codec=codec, side=side, frames=item.frame_count, pixels=side * side * item.frame_count,
                rounds=len(elapsed), median_ms=round(median(elapsed) / 1e6, 2),
                median_cpu_ms=round(median(cpu) / 1e6, 2), warmup_peak_mib=before, peak_mib=peak_mib(),
                bytes={size: len(data) for size, data in files.items()})


if __name__ == "__main__":
    with get_context("spawn").Pool(processes=1, maxtasksperchild=1) as pool:
        for size in (200, 1000):
            for name in ("JPEG", "PNG", "GIF"):
                result = pool.apply(measure, (sample(size, name), name, size))
                print(json.dumps(result), flush=True)
