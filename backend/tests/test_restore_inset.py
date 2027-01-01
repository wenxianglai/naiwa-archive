import pytest
from scripts.restore_inset import inset, repair_inset

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")


def framed():
    image = np.full((261, 264, 3), .83, np.float32)
    image[24:228, 31:235] = .45
    image[57:190, 48:201] = (.72, .48, .1)
    return image


@pytest.mark.parametrize("scale", [1, 2, 4])
def test_repair_small_white_stamp_leaves_surrounding_pixels_untouched(scale):
    image = framed()
    for x in (202, 207, 212, 219, 224):
        image[217:222, x:x + 4] = .9
    image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    clean = image.copy()
    clean[70:80, 55:70] = .19
    restored = repair_inset(image, clean)
    assert inset(image) and not inset(restored)
    assert np.max(restored[217 * scale:222 * scale, 202 * scale:228 * scale]) < .5
    outside = np.ones(image.shape[:2], bool)
    outside[214 * scale:225 * scale, 199 * scale:232 * scale] = False
    assert np.array_equal(clean[outside], restored[outside])
    assert restored.dtype == clean.dtype


def test_clipped_gray_label_uses_background_above_frame():
    image = framed()
    image[190:228, 160:235] = .97
    image[220:227, 212:234] = .78
    image[223:226, 216:230] = .94
    restored = repair_inset(image, image)
    assert inset(image) and not inset(restored)
    assert np.allclose(restored[220:227, 212:234], .97)
    assert np.array_equal(image[228:], restored[228:])


def test_bottom_left_icon_needs_account_text():
    image = np.full((261, 264, 3), .2, np.float32)
    cv2.line(image, (12, 223), (12, 227), (1, 1, 1), 2)
    points = np.array([(16, 222), (13, 225), (17, 228)], np.int32)
    cv2.polylines(image, [points], False, (1, 1, 1), 2)
    assert not inset(image)
    line = image.copy()
    line[205:251, 29:31] = .95
    assert not inset(line)
    image[223:228, 21:37:3] = .64
    assert inset(image)
    assert not inset(repair_inset(image, image))


def test_keep_frame_dialog_and_unframed_text():
    image = framed()
    text = np.zeros(image.shape[:2], np.uint8)
    cv2.putText(text, "AI", (145, 152), cv2.FONT_HERSHEY_SIMPLEX, .8, 255, 2)
    image[text > 0] = 1
    assert not inset(image)
    assert repair_inset(image, image) is image
    image[:] = .45
    for x in (202, 207, 212, 219, 224):
        image[217:222, x:x + 4] = .9
    assert not inset(image)
    assert not inset(image[:90, :90])


def test_clipped_label_continues_dot_pattern():
    image = framed()
    image[150:228, 190:235] = .98
    image[150:228:4, 190:235:4] = .92
    image[220:227, 212:234] = .78
    image[223:226, 216:230] = .94
    out = repair_inset(image, image)
    assert inset(image) and not inset(out)
    assert out[222:227, 212:234].std() > .004
    assert out[222:227, 212:234].min() > .90
    assert np.array_equal(out[228:], image[228:])


def test_four_point_star_needs_matching_shape_and_contrast():
    original = np.full((600, 600, 3), .45, np.float32)
    mask = np.zeros(original.shape[:2], np.float32)
    y, x = np.abs(np.mgrid[-18:19, -18:19]) / 18
    mask[548:585, 548:585] = (np.sqrt(x) + np.sqrt(y) < 1.30)
    assert not inset(original, mask)
    marked = original + mask[..., None] * .35
    assert inset(marked, mask)
    restored = repair_inset(marked, marked, mask, original)
    assert np.allclose(restored, original, atol=.01)
    assert np.array_equal(restored[mask == 0], marked[mask == 0])
    mask[548:585, 548:585] = 1
    assert not inset(marked, mask)
