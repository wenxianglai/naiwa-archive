import pytest

from app.services.media import resolve_media


@pytest.mark.parametrize("size", ["320", "640"])
def test_gif_always_has_a_dedicated_png(size):
    for edge in (1, 200, int(size), 1920):
        file = resolve_media("gif", edge, 1, size)
        assert (file.size, file.extension, file.mime) == (size, "png", "image/png")
        original = resolve_media("gif", edge, 1, "original")
        assert (original.size, original.extension, original.mime) == ("original", "gif", "image/gif")


@pytest.mark.parametrize("ext,mime", [("jpg", "image/jpeg"), ("png", "image/png")])
@pytest.mark.parametrize("size", ["320", "640"])
def test_static_media_reuses_only_small_originals(ext, mime, size):
    for edge in (200, int(size), int(size) + 1):
        file = resolve_media(ext, 1, edge, size)
        assert (file.size, file.extension, file.mime) == (
            "original" if edge <= int(size) else size, ext, mime)
