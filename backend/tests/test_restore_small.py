import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from scripts.restore_small import _bird, repair_small, small


def test_logo_and_network_must_agree_before_repair():
    base = np.full((1280, 1280, 3), 0.85, np.float32)
    base[-110:-104, -160:-56] = 0
    image = base.copy()
    mask = np.zeros(base.shape[:2], np.float32)
    area = np.s_[-90:-37, -212:-36]
    image[area][:, :82] += 0.12 * _bird()[..., None]
    image[area][8:45, 88:170:5] = 1
    assert small(image, mask) is None
    mask[area] = 1
    assert small(base, mask) is None
    mark = small(image, mask)
    assert mark and mark[0] == "bird"
    result = repair_small(image, np.zeros_like(base), mask, mark)
    np.testing.assert_allclose(result, base, atol=1e-5)
    assert small(result, mask) is None


def test_clipped_label_requires_a_plain_white_margin():
    image = np.ones((450, 500, 3), np.float32)
    image[:30, :24:3] = 0.925
    mask = np.zeros(image.shape[:2], np.float32)
    mask[:34, :28] = 1
    mark = small(image, mask)
    assert mark and mark[0] == "clipped"
    result = repair_small(image, image, mask, mark)
    np.testing.assert_array_equal(result, 1.0)
    image[40:56, :4] = 0.2
    assert small(image, mask) is None


def test_two_line_account_retains_the_edge_of_the_subject():
    base = np.ones((380, 360, 3), np.float32)
    base[:, :-52] = (1.0, 0.78, 0.35)
    image = base.copy()
    image[-18:-10, -95:-64:3] = 1
    image[-35:-25, -32:-12] = 0.98
    mask = np.zeros(image.shape[:2], np.float32)
    mask[-20:-7, -98:-8] = 1
    assert small(image, mask) is None
    mask[-39:-22, -38:-8] = 1
    mark = small(image, mask)
    assert mark and mark[0] == "paired"
    result = repair_small(image, image, mask, mark)
    np.testing.assert_allclose(result, base, atol=1e-5)
    assert small(result, mask) is None


@pytest.mark.parametrize("cropped", [False, True])
def test_faint_capsule_requires_local_contrast_and_a_clean_border(cropped):
    base = np.ones((900, 900, 3), np.float32)
    mask = np.zeros(base.shape[:2], np.float32)
    if cropped:
        cv2.line(mask, (850, 890), (885, 890), 1, 20)
    else:
        base *= np.linspace(0.25, 0.65, 900, dtype=np.float32)[:, None, None]
        cv2.line(mask, (864, 886), (886, 886), 1, 18)
    base[:, -2:] = 0.1
    ink = mask.copy()
    ink[-16:-7, -36:-12:3] = 0
    image = base + ink[..., None] * (-0.025 if cropped else 0.025)
    assert small(base, mask) is None
    assert small(image, np.zeros_like(mask)) is None
    mark = small(image, mask)
    assert mark and mark[0] == "capsule"
    result = repair_small(image, image, mask, mark)
    np.testing.assert_allclose(result, base, atol=1e-6)
    assert small(result, mask) is None
    mask[30:40, 30:40] = 1
    assert small(image, mask) is None
    mask[30:40, 30:40] = 0
    if cropped:
        assert small(image - 0.1, mask) is None
    else:
        image[-4:] += 0.08
        assert small(image, mask) is None
