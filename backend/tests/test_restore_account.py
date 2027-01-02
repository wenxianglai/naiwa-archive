import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from scripts.restore_account import _weibo, account
from scripts.restore_small import _bird


def test_white_account_requires_icon_and_preserves_caption_and_texture():
    rng = np.random.default_rng(5)
    image = rng.uniform(0.12, 0.21, (900, 930, 3)).astype(np.float32)
    image[-70:-55, -165:-16:4] = 1
    area = np.s_[-42:-9, -205:-12]
    mask = np.zeros(image.shape[:2], np.float32)
    mask[area] = 1
    plain = image.copy()
    image[area][8:26, 64:191:3] = 1
    assert account(image, mask, plain) is None
    image[area][:, :62] += 0.76 * _weibo()[..., None]
    assert account(image, mask * 0, plain) is None
    assert account(image, mask, image) is None
    box, patch = account(image, mask, plain)
    restored = image.copy()
    restored[box] = patch
    np.testing.assert_array_equal(restored[:-47], image[:-47])
    assert restored[area].max() < 0.4
    assert restored[area].std() > 0.008
    assert account(restored, mask, plain) is None


def test_missed_icon_requires_matching_strokes_and_preserves_seal():
    image = np.full((1280, 1280, 3), 0.9, np.float32)
    area = np.s_[-90:-37, -212:-36]
    mask = np.zeros(image.shape[:2], np.float32)
    mask[-68:-40, -135:-20] = 1
    prediction = np.zeros_like(image)
    image[area][:, :40] += 0.08 * _bird()[:, :40, None]
    assert account(image, mask, prediction) is None
    image[area][:, 40:82] += 0.08 * _bird()[:, 40:, None]
    image[area][10:45, 85:101:7] = 0.97
    seal = np.s_[-71:-18, -58:-3]
    image[seal] = (0.84, 0.54, 0.5)
    image[-103:-99, -160:-70] = 0.2
    assert account(image, mask * 0, prediction) is None
    box, patch = account(image, mask, prediction)
    restored = image.copy()
    restored[box] = patch
    np.testing.assert_array_equal(restored[seal], image[seal])
    np.testing.assert_array_equal(restored[:-90], image[:-90])
    assert np.abs(restored[area][:, :78] - 0.9).mean() < 0.002
    assert account(restored, mask, prediction) is None


@pytest.mark.parametrize("stripe", [False, True])
def test_bird_over_gold_rule_keeps_a_straight_border(stripe):
    image = np.full((1280, 1280, 3), .96, np.float32)
    patch = image[-115:, -250:]
    y, x = np.indices(patch.shape[:2])
    dist = x + .60*y - 154
    patch[dist < 0] = (.96, .73, .34)
    patch[(dist >= -3) & (dist < 0)] = (.53, .39, .12)
    if stripe:
        patch[dist >= 57] = (.98, .93, .48)
    mask = np.zeros(image.shape[:2], np.float32)
    mask[-68:-40, -135:-20] = 1
    patch[25:78, 38:120] += .40 * _bird()[..., None]
    patch[36:41, 124:142] = .98
    if stripe:
        patch[49:55, 176:188] = .99
    box, result = account(image, mask, np.zeros_like(image))
    assert box[0].start == -115
    edge = np.argmax(result[:, 65:, 2] > .75, axis=1) + 65
    assert np.max(abs(edge + y[:, 0]*.60 - 154)) < 2
    np.testing.assert_array_equal(result[:18], patch[:18])
    if stripe:
        second = np.argmax((dist > 25) & (result[..., 2] < .7), axis=1)
        assert np.max(abs(second + y[:, 0]*.60 - 211)) <= 1.05
