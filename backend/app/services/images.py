"""Synthetic fixtures for portrait, landscape, square and small original requests."""
from functools import lru_cache
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from app.schemas.archive import Size


@lru_cache(maxsize=72)
def placeholder(item_id: int, size: Size) -> tuple[bytes, str, str]:
    w, h = [(900, 600), (540, 900), (240, 240), (480, 360)][(item_id - 1) % 4]
    if size != "original" and max(w, h) > int(size):
        ratio = int(size) / max(w, h)
        w, h = round(w * ratio), round(h * ratio)
    colors = ["#ffe29a", "#b8dfc6", "#f6c9ba", "#c6dcf3", "#d4c6e6"]
    canvas = Image.new("RGB", (w, h), colors[(item_id - 1) % len(colors)])
    draw = ImageDraw.Draw(canvas)
    unit = min(w, h)
    ink = "#213b37"
    draw.ellipse((w*.5-unit*.28, h*.5-unit*.28, w*.5+unit*.28, h*.5+unit*.28), fill="#fffaf0")
    for y, text, scale in [(0.12, "NAIWA / MOCK", .047), (.5, f"#{item_id:02}", .145), (.88, f"{w} x {h}", .045)]:
        draw.text((w/2, h*y), text, font=ImageFont.load_default(size=round(unit*scale)), fill=ink, anchor="mm")
    buf = BytesIO()
    if item_id % 2:
        canvas.save(buf, "JPEG", quality=88)
        return buf.getvalue(), "image/jpeg", "jpg"
    canvas.save(buf, "PNG")
    return buf.getvalue(), "image/png", "png"
