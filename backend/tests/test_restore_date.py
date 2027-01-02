import pytest
from scripts.restore_date import dated, repair_date

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")


def test_gold_date_requires_underline_and_separators():
    original = np.full((800, 800, 3), .1, np.float32)
    corner = original[:152, -200:]
    gold = (.85, .6, .15)
    cv2.polylines(corner, [np.array([(10, 108), (164, 56), (181, 12), (148, 35)])], False, gold, 2)
    for i, digit in enumerate("2026.8.31"):
        if digit != ".":
            # 只模拟逐渐上扬的数字外轮廓，避免测试受 OpenCV 字体版本影响。
            cv2.ellipse(corner, (44 + 17 * i, 131 - 2*i), (4, 6 + i), 0, 0, 360, gold, 2)
    assert not dated(original)
    for i in (4, 6):
        cv2.circle(corner, (52 + 17 * i, 132 - i), 2, gold, -1)
    assert dated(original)
    repaired = repair_date(original, original)
    assert dated(original) and not dated(repaired)
    assert np.array_equal(original[152:], repaired[152:])
    assert np.max(np.abs(repaired - .1)) < .01
    corner[:110, :30] = .1
    corner[:80] = .1
    assert not dated(original)


def test_white_handwriting_on_foliage_is_flagged_only():
    original = np.full((1600, 1600, 3), (.05, .3, .1), np.float32)
    corner = original[-88:, -400:]
    for x, w in [(50, 20), (99, 10), (130, 10), (200, 22), (318, 24)]:
        cv2.ellipse(corner, (x, 49), (w, 19), 0, 0, 360, (1, 1, 1), 4)
    assert not dated(original)
    cv2.circle(corner, (264, 63), 4, (1, 1, 1), -1)
    assert not dated(original)
    cv2.line(corner, (120, 49), (120, 13), (1, 1, 1), 4)
    assert dated(original)
    assert repair_date(original, original.copy()) is original
