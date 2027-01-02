"""Tiny synthetic, transparent GIFs for the archive tests. No external assets."""
from io import BytesIO

from PIL import Image, ImageDraw


def gif_bytes(size: tuple[int, int] = (200, 200), *, frames: int = 2, delay: int = 80,
              loop: int | None = 0, marker: int = 0) -> bytes:
    data = BytesIO()
    images = []
    for i in range(frames):
        frame = Image.new("P", size)
        frame.putpalette([0, 0, 0, 40, 180, marker % 256, 250, 130, 100])
        ImageDraw.Draw(frame).rectangle((size[0] // 4, size[1] // 4, size[0] // 2, size[1] // 2), 1 + i % 2)
        images.append(frame)
    options = {} if loop is None else {"loop": loop}
    images[0].save(data, "GIF", save_all=True, append_images=images[1:], duration=delay,
                   transparency=0, optimize=False, **options)
    for image in images:
        image.close()
    return data.getvalue()
