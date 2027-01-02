from pathlib import Path

import pytest
from PIL import Image

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from scripts.restore_badge import _texture, badge, repair_badge


def stencil(name):
    with Image.open(Path(__file__).parents[1] / "scripts" / f"{name}_stencil.png") as image:
        return np.asarray(image, np.float32)


def test_remove_two_lines_without_flattening_shadow_or_caption():
    base = np.full((900, 900, 3), .28, np.float32)
    base += np.arange(900, dtype=np.float32)[:, None, None] * .0004
    base[851:853, 693:810] = .12
    base[812:829, 603:717:3] = 0
    logo = np.s_[820:843, 824:872]
    line = np.s_[859:873, 678:771]
    mark = base.copy()
    mark[logo] += .30 * stencil("rednote")[..., None]
    mark[line] += .28 * stencil("account")[..., None]
    raw = base.copy()
    raw[logo] *= .8
    raw[812:829, 603:717] = .6
    mask = np.zeros(base.shape[:2], np.float32)
    mask[logo] = mask[line] = mask[812:829, 603:717] = 1
    location = badge(mark, mask)
    assert location and location[0] == "rednote"
    repaired = repair_badge(mark, raw, mask, location)
    assert badge(repaired, mask) is None
    np.testing.assert_allclose(repaired[line], base[line], atol=1 / 255)
    np.testing.assert_array_equal(repaired[:, :675], base[:, :675])
    np.testing.assert_array_equal(repaired[851:853], base[851:853])
    np.testing.assert_array_equal(repaired[812:829, 603:717], base[812:829, 603:717])
    assert np.abs(repaired[logo] - base[logo]).max() < .012
    assert np.abs(mark[logo] - base[logo]).max() > .2


def test_verifier_finds_account_without_logo_even_when_network_misses():
    image = np.full((900, 1040, 3), .4, np.float32)
    mask = np.zeros(image.shape[:2], np.float32)
    assert badge(image, mask) is None
    image[-40:-26, -205:-112] += .12 * stencil("account")[..., None]
    location = badge(image, mask)
    assert location[0] == "account"
    repaired = repair_badge(image, image, mask, location)
    assert badge(repaired, mask) is None
    np.testing.assert_allclose(repaired, .4, atol=1e-5)


@pytest.mark.parametrize("level", [.22, -.16])
def test_bright_and_dark_ai_stamps(level):
    base = np.full((900, 900, 3), .64, np.float32)
    region = np.s_[-48:-19, -159:-21]
    image = base.copy()
    image[region] += level * stencil("doubao")[..., None]
    mask = np.zeros(image.shape[:2], np.float32)
    mask[region] = 1
    mark = badge(image, mask)
    assert mark and mark[0] == "doubao"
    np.testing.assert_allclose(repair_badge(image, base, mask, mark), base, atol=1e-5)
    image[-100:-54:3, -180:-10] = .1
    assert repair_badge(image, base, mask, mark) is image


def test_ordinary_caption_does_not_match_corner_badge():
    image = np.zeros((900, 900, 3), np.float32)
    text = np.zeros(image.shape[:2], np.uint8)
    cv2.putText(text, "Sunny day!", (698, 868), cv2.FONT_HERSHEY_SIMPLEX, .9, 255, 2)
    image[text > 0] = 1
    assert badge(image, np.ones(image.shape[:2], np.float32)) is None


def test_vertical_interpolation_preserves_curved_outline_inside_account():
    base = np.ones((120, 260, 3), np.float32)
    cv2.circle(base, (54, 73), 43, (.25, .35, .45), -1)
    account = np.zeros(base.shape[:2], bool)
    account[53:94, 38:218] = True
    source = base.copy()
    source[account] = 1
    patch = base.copy()
    _texture(source, patch, account, 1)
    np.testing.assert_allclose(patch, base, atol=1e-6)
