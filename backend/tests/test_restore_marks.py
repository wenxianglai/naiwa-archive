import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from scripts.restore_marks import clipped, group_number, tilted


def test_truncated_mark_keeps_the_border_and_requires_strokes():
    image = np.full((320, 256, 3), .78, np.float32)
    image[-4:] = 1
    mask = np.zeros(image.shape[:2], np.float32)
    mask[-20:-8, -36:] = 1
    assert clipped(image, mask) is None
    image[-17:-10, -34::4] = 1
    box, patch = clipped(image, mask)
    image[box] = patch
    np.testing.assert_allclose(image[:-4], .78, atol=1e-5)
    assert image[-4:].min() == 1
    image[-17:-10, -34::4] = 1
    image[:, -12] = .1
    assert clipped(image, mask) is None


def test_group_number_needs_network_prefix_and_a_separate_line_of_digits():
    image = np.full((600, 900, 3), .94, np.float32)
    image[530:552, 145:180] = (.97, .73, .34)
    image[530:552, 720:755] = (.97, .73, .34)
    # 纸边可借用纹理，但不能把较暗的底色带进整块补丁。
    image[567:] = .86
    base = image.copy()
    for col in range(240, 440, 40):
        image[520:560, col:col+34:2] = .11
        image[523:526, col:col+34] = .11
    mask = np.zeros(image.shape[:2], np.float32)
    mask[520:560, 240:310] = 1
    assert group_number(image, mask) is None
    for col in range(440, 660, 25):
        image[523:557, col:col+17] = .12
    assert group_number(image, np.zeros_like(mask)) is None
    box, repaired = group_number(image, mask)
    image[box] = repaired
    np.testing.assert_allclose(image, base, atol=1e-5)
    assert group_number(image, mask) is None


def test_slanted_account_preserves_horizontal_text_and_reflections():
    image = np.full((1200, 1200, 3), .08, np.float32)
    for x in range(550, 650, 11):
        image[1040:1050, x:x+6] = .85
    assert tilted(image) is None
    for x in range(550, 650, 11):
        y = 1100 - (x-550)//8
        image[y:y+10, x:x+6] = .75
    assert tilted(image) is None
    for x in range(520, 680):
        y = 1100 - (x-550)//8
        image[1075:y, x] = (.55, .31, .15)
        image[y+14:y+18, x, 0] += .1 * (x % 2)
    before = image.copy()
    box, patch = tilted(image)
    image[box] = patch
    assert image[1085:1114, 550:655, 2].max() < .18
    # 脚边明暗交替的细节不应沿列延伸到字行中。
    x = np.arange(560, 640)
    y = 1105 - (x-550)//8
    assert np.ptp(image[y, x, 0]) < .04
    np.testing.assert_array_equal(image[:1075], before[:1075])
    assert tilted(image) is None
