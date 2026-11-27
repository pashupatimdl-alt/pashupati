"""Unit tests for OpenCV ColorDetector and ButtonDetector."""

import numpy as np

from config.selectors import SelectorConfig
from config.settings import AuditSettings
from detection.button_detector import ButtonDetector, ButtonState
from detection.color_detector import ColorDetector, DetectedColor


def _solid_bgr(b: int, g: int, r: int, w: int = 120, h: int = 40) -> np.ndarray:
    img = np.zeros((h, w, 3), dtype=np.uint8)
    img[:, :] = (b, g, r)
    return img


def test_hsv_color_classification_bgr_crops():
    cd = ColorDetector()

    green = cd.classify_bgr_region(_solid_bgr(44, 163, 92))
    assert green.color == DetectedColor.GREEN
    assert green.confidence >= 0.85

    grey = cd.classify_bgr_region(_solid_bgr(97, 92, 88))
    assert grey.color == DetectedColor.GREY
    assert grey.confidence >= 0.80

    orange = cd.classify_bgr_region(_solid_bgr(25, 148, 230))
    assert orange.color == DetectedColor.ORANGE
    assert orange.confidence >= 0.85

    red = cd.classify_bgr_region(_solid_bgr(49, 48, 214))
    assert red.color == DetectedColor.RED
    assert red.confidence >= 0.85


def test_css_rgb_classification():
    cd = ColorDetector()
    assert cd.classify_css_color("rgb(92, 163, 44)").color == DetectedColor.GREEN
    assert cd.classify_css_color("rgb(88, 92, 97)").color == DetectedColor.GREY
    assert cd.classify_css_color("rgb(230, 148, 25)").color == DetectedColor.ORANGE
    assert cd.classify_css_color("rgb(214, 48, 49)").color == DetectedColor.RED


def test_calibrated_region_detection_scales_across_resolutions():
    audit_cfg = AuditSettings(
        calibrated_regions={
            "avc_class": {
                "x_ratio": 0.1,
                "y_ratio": 0.2,
                "w_ratio": 0.3,
                "h_ratio": 0.25,
            }
        }
    )
    detector = ButtonDetector(SelectorConfig(), audit_cfg)

    # Create 1000x500 canvas with green button at normalized box, and 1500x750 zoomed canvas
    for width, height in ((1000, 500), (1500, 750)):
        canvas = _solid_bgr(30, 30, 30, w=width, h=height)
        x1, y1 = int(0.1 * width), int(0.2 * height)
        x2, y2 = int(0.4 * width), int(0.45 * height)
        canvas[y1:y2, x1:x2] = (44, 163, 92)

        res = detector.detect_button("avc_class", client=None, screenshot_bgr=canvas)
        assert res.state == ButtonState.GREEN
        assert res.confidence >= 0.80
        assert res.source == "cv_calibrated"
