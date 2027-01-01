from pathlib import Path

import pytest
from PIL import Image

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from scripts.restore_ai import detect_ai, repair_ai


def template(name):
    with Image.open(Path(__file__).parents[1] / "scripts" / f"{name}.png") as image:
        return np.asarray(image, np.float32)


def test_workbuddy_preserves_seam_and_removes_detached_end():
    base = np.full((128, 256, 3), .23, np.float32)
    base[:, -58:-55] = .75
    mask = np.zeros(base.shape[:2], np.float32)
    alpha = template("workbuddy_opacity") / 255
    image = base.copy()
    stamp = image[-64:, -128:]
    stamp += alpha[..., None] * (1-stamp)
    mark = ("workbuddy", 121, 60, 110, 50)
    repaired = repair_ai(image, np.zeros_like(image), mask, mark)
    assert image[-14:-9, -16:-10].max() > .52
    np.testing.assert_allclose(repaired, base, atol=1e-4)
    np.testing.assert_array_equal(repaired[:, :-128], image[:, :-128])
    assert repair_ai(base, image, mask, mark) is None


def test_shadow_fades_on_white_paper_without_disturbing_ink():
    base = np.ones((900, 900, 3), np.float32)
    base[-70:-20, -174:-169] = 0
    mark = ("doubao", 159, 48, 138, 29)
    image = base.copy()
    image[-59:-10, -165:-15] = .94
    image[-48:-19, -159:-21] += template("doubao_stencil")[..., None] * .06
    repaired = repair_ai(image, image, np.zeros(image.shape[:2]), mark)
    np.testing.assert_allclose(repaired, base, atol=1e-5)


def test_partial_doubao_match_requires_network_and_bridges_edge():
    image = np.full((900, 900, 3), .64, np.float32)
    image[:, :-107] = .13
    base = image.copy()
    mask = np.zeros(image.shape[:2], np.float32)
    region = np.s_[-49:-25, -146:-30]
    image[region] += cv2.resize(template("doubao_stencil"), (116, 24))[..., None] * .34
    assert detect_ai(image, mask) is None
    mask[region] = 1
    mark = detect_ai(image, mask)
    assert mark and mark[0] == "doubao"
    repaired = repair_ai(image, base, mask, mark)
    np.testing.assert_allclose(repaired, base, atol=1e-5)
    assert detect_ai(repaired, mask) is None


def test_colored_stroke_keeps_straight_edge_under_white_letters():
    image = np.ones((900, 900, 3), np.float32)
    image[-100:-32, -143:-127] = (.92, .86, .18)
    base = image.copy()
    region = np.s_[-48:-19, -159:-21]
    image[region] += template("doubao_stencil")[..., None] * .74 * (1-image[region])
    mark = ("doubao", 159, 48, 138, 29)
    repaired = repair_ai(image, image, np.zeros(image.shape[:2]), mark)
    assert repaired is not None
    np.testing.assert_allclose(repaired[-47:-33, -142:-128], base[-47:-33, -142:-128], atol=.01)
    np.testing.assert_allclose(repaired[-30:, :], 1, atol=.01)
    np.testing.assert_array_equal(repaired[:-100], base[:-100])
