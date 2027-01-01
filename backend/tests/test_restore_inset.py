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


@pytest.mark.parametrize("scale", [1, 2])
def test_white_inset_needs_separate_strokes_for_faint_shadow(scale):
    image = framed()
    image[24:53, 31:69] = .96
    image[30:35, 34:53] = .94
    assert not inset(image)
    image[30:35, 35:52:3] = .925
    image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    restored = repair_inset(image, image)
    assert inset(image) and not inset(restored)
    np.testing.assert_allclose(restored[30*scale:35*scale, 34*scale:53*scale], .96, atol=3/255)
    assert np.array_equal(restored[:26*scale], image[:26*scale])
    assert np.array_equal(restored[37*scale:], image[37*scale:])


def test_clipped_top_label_requires_both_shadows_and_white_margins():
    image = np.ones((990, 900, 3), np.float32)
    image[:14, 17:20] = image[:14, 127:130] = .95
    image[14:16, 20:128] = .94
    assert not inset(image)
    image[8:10, 20:128] = .96
    assert inset(image)
    clean = image.copy()
    clean[-30:] = .7
    restored = repair_inset(image, clean)
    assert not inset(restored)
    np.testing.assert_allclose(restored[:24], 1)
    np.testing.assert_array_equal(restored[24:], clean[24:])
    image[:20, :4] = .72
    assert not inset(image)


def test_dark_corner_keeps_the_boundary_above_the_frame():
    image = framed()
    image[190:228, 182:235] = .06
    image[190:216, 182:210] = .81
    image[227, 182:235] = .55
    for x in (202, 207, 212, 219, 224):
        image[217:222, x:x+4] = .9
    assert inset(image)
    out = repair_inset(image, image)
    assert out[218, 204, 0] > .3
    assert out[217:222, 215:228].max() < .1
    assert np.array_equal(out[226:], image[226:])
    assert not inset(out)


def test_dark_signature_does_not_extend_a_red_side_light():
    image = np.full((270, 360, 3), .03, np.float32)
    image[6:27, 102:108, 0] = .17
    mask = np.zeros(image.shape[:2], np.float32)
    mask[6:27, 6:102] = 1
    marked = image.copy()
    marked[9:23, 10:102:6] = 1
    assert inset(marked, mask)
    restored = repair_inset(marked, marked, mask)
    np.testing.assert_allclose(restored, image, atol=1/255)
    assert not inset(restored, mask)


def test_truncated_account_does_not_extend_compression_noise():
    image = framed()
    image[195:228, 160:235] = .69
    image[195:228, 175:190] = .35
    image[221, 206] += .037
    image[224:228, 175:190] += .19
    image[224:228, 214:234:2] += .17
    assert inset(image)
    restored = repair_inset(image, image)
    assert not inset(restored)
    assert np.ptp(restored[224:228, 196:232]) < .02
    assert restored[224:228, 178:187].max() < .4
    np.testing.assert_array_equal(restored[:220], image[:220])


def test_truncated_account_continues_a_slanted_silhouette():
    image = framed()
    y, x = np.indices((33, 75))
    dist = np.abs(x-22) + (y-29) * .25
    clean = .35 + .34*np.clip((dist - 8) / 2, 0, 1)
    image[195:228, 160:235] = clean[..., None]
    image[224:228, 175:190] += .18
    image[224:228, 214:234:2] += .17
    assert inset(image)
    restored = repair_inset(image, image)
    assert not inset(restored)
    assert np.abs(restored[227, 160:235, 0] - clean[-1]).max() < .10


def test_white_star_on_colored_edge_does_not_leave_a_dark_outline():
    original = np.full((600, 600, 3), (.75, .70, .66), np.float32)
    original[:, :566] = (.64, .22, .19)
    mask = np.zeros(original.shape[:2], np.float32)
    y, x = np.abs(np.mgrid[-18:19, -18:19]) / 18
    mask[548:585, 548:585] = (np.sqrt(x) + np.sqrt(y) < 1.30)
    marked = original + .5 * mask[..., None] * (1 - original)
    assert inset(marked, mask)
    repaired = repair_inset(marked, marked, mask, marked)
    assert not inset(repaired, mask)
    np.testing.assert_allclose(repaired[:, :562], original[:, :562], atol=.02)
    np.testing.assert_allclose(repaired[:, 570:], original[:, 570:], atol=.02)
    np.testing.assert_array_equal(repaired[:548], original[:548])
