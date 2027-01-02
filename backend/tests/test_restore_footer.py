import pytest
from scripts.restore_footer import _letters, footer, repair_footer

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")


def sample():
    rgb = np.full((160, 224, 3), .45, np.float32)
    rgb[-14:, -162:] += .5 * _letters()[..., None]
    return rgb


@pytest.mark.parametrize("scale", [1, 2, 4])
def test_footer_repair_only_changes_bottom_corner(scale):
    original = cv2.resize(sample(), None, fx=scale, fy=scale)
    clean = original.copy()
    clean[:30, :30] = 1
    repaired = repair_footer(original, clean)
    assert footer(original) and footer(clean)
    assert not footer(repaired)
    assert np.array_equal(repaired[:-22 * scale], clean[:-22 * scale])
    assert np.array_equal(repaired[:, :-174 * scale], clean[:, :-174 * scale])
    assert np.allclose(repaired[-14 * scale:, -162 * scale:], .45)


def test_footer_requires_all_parts_and_smooth_background():
    rgb = sample()
    rgb[-16:-14, -115:-25] = .05
    assert repair_footer(rgb, rgb) is rgb
    rgb = sample()
    rgb[-30:-22, -90:-86] = 1
    assert footer(rgb)
    assert repair_footer(rgb, rgb) is rgb
    assert not footer(rgb[:20, :20])
    assert not footer(np.roll(rgb, -40, axis=0))
    for a, b in ((0, 44), (48, 128), (134, 162)):
        partial = rgb.copy()
        partial[-14:, -162:][:, a:b] = .45
        assert not footer(partial)
        assert repair_footer(partial, partial) is partial
