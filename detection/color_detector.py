"""OpenCV HSV color-space detection and CSS color analysis for TollXpert buttons."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping, Sequence

import cv2
import numpy as np

from config.settings import default_hsv_ranges


class DetectedColor(str, Enum):
    """Recognized button visual color classes."""

    GREEN = "GREEN"
    GREY = "GREY"
    ORANGE = "ORANGE"
    RED = "RED"
    UNKNOWN = "UNKNOWN"


@dataclass
class ColorClassification:
    """Result of HSV color analysis on a button image region or CSS color."""

    color: DetectedColor
    confidence: float
    ratios: dict[str, float]
    bbox: tuple[int, int, int, int] | None = None


class ColorDetector:
    """Detects green, grey, orange, and red button colors using OpenCV HSV and CSS RGB."""

    def __init__(self, hsv_ranges: Mapping[str, Sequence[Sequence[int]]] | None = None) -> None:
        self.hsv_ranges: dict[str, list[list[int]]] = (
            {k: [list(v[0]), list(v[1])] for k, v in hsv_ranges.items()}
            if hsv_ranges
            else default_hsv_ranges()
        )

    def update_ranges(self, hsv_ranges: Mapping[str, Sequence[Sequence[int]]]) -> None:
        self.hsv_ranges = {k: [list(v[0]), list(v[1])] for k, v in hsv_ranges.items()}

    @staticmethod
    def decode_png(png_bytes: bytes) -> np.ndarray:
        """Decode PNG bytes into an OpenCV BGR ndarray."""
        arr = np.frombuffer(png_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("Unable to decode PNG screenshot bytes.")
        return img

    def classify_bgr_region(self, bgr_img: np.ndarray) -> ColorClassification:
        """Classify dominant button color inside a BGR image crop using HSV ranges."""
        if bgr_img is None or bgr_img.size == 0:
            return ColorClassification(color=DetectedColor.UNKNOWN, confidence=0.0, ratios={})

        # Trim 12% outer border to avoid background bleeding around rounded/bordered buttons
        h, w = bgr_img.shape[:2]
        pad_y = max(1, int(h * 0.12)) if h > 10 else 0
        pad_x = max(1, int(w * 0.12)) if w > 10 else 0
        core = bgr_img[pad_y : h - pad_y or h, pad_x : w - pad_x or w]
        if core.size == 0:
            core = bgr_img

        hsv = cv2.cvtColor(core, cv2.COLOR_BGR2HSV)
        total_pixels = float(core.shape[0] * core.shape[1])

        def mask_ratio(key: str) -> float:
            rng = self.hsv_ranges.get(key)
            if not rng or len(rng) != 2:
                return 0.0
            lower = np.array(rng[0], dtype=np.uint8)
            upper = np.array(rng[1], dtype=np.uint8)
            mask = cv2.inRange(hsv, lower, upper)
            return float(cv2.countNonZero(mask)) / total_pixels

        green_ratio = mask_ratio("green")
        orange_ratio = mask_ratio("orange")
        red_ratio = min(1.0, mask_ratio("red_low") + mask_ratio("red_high"))
        grey_ratio = mask_ratio("grey")

        ratios = {
            "green": round(green_ratio, 4),
            "grey": round(grey_ratio, 4),
            "orange": round(orange_ratio, 4),
            "red": round(red_ratio, 4),
        }

        # Pick strongest saturated color first if meaningfully present, else grey
        chromatic = {
            DetectedColor.GREEN: green_ratio,
            DetectedColor.ORANGE: orange_ratio,
            DetectedColor.RED: red_ratio,
        }
        best_chrom_color = max(chromatic, key=lambda c: chromatic[c])
        best_chrom_ratio = chromatic[best_chrom_color]

        if best_chrom_ratio >= 0.28 and best_chrom_ratio >= grey_ratio * 0.75:
            # Normalize confidence: 0.45+ solid fill gives >= 0.85 confidence
            confidence = min(1.0, best_chrom_ratio / 0.55)
            return ColorClassification(
                color=best_chrom_color,
                confidence=round(confidence, 4),
                ratios=ratios,
            )

        if grey_ratio >= 0.25:
            confidence = min(1.0, grey_ratio / 0.60)
            return ColorClassification(
                color=DetectedColor.GREY,
                confidence=round(confidence, 4),
                ratios=ratios,
            )

        best_any_val = max(best_chrom_ratio, grey_ratio)
        best_any_color = best_chrom_color if best_chrom_ratio >= grey_ratio else DetectedColor.GREY
        if best_any_val < 0.08:
            return ColorClassification(color=DetectedColor.UNKNOWN, confidence=0.0, ratios=ratios)
        return ColorClassification(
            color=best_any_color,
            confidence=round(min(0.65, best_any_val / 0.55), 4),
            ratios=ratios,
        )

    def classify_css_color(self, css_color: str) -> ColorClassification:
        """Convert CSS rgb()/rgba()/#hex color string into HSV-based ColorClassification."""
        rgb = self._parse_css_rgb(css_color)
        if rgb is None:
            return ColorClassification(color=DetectedColor.UNKNOWN, confidence=0.0, ratios={})
        r, g, b, alpha = rgb
        if alpha <= 0.05:
            return ColorClassification(color=DetectedColor.UNKNOWN, confidence=0.0, ratios={})

        pixel = np.uint8([[[b, g, r]]])
        hsv_pixel = cv2.cvtColor(pixel, cv2.COLOR_BGR2HSV)[0][0]
        h, s, v = int(hsv_pixel[0]), int(hsv_pixel[1]), int(hsv_pixel[2])

        # Check configured HSV thresholds against single CSS color pixel
        def in_range(key: str) -> bool:
            rng = self.hsv_ranges.get(key)
            if not rng or len(rng) != 2:
                return False
            lo, hi = rng[0], rng[1]
            return lo[0] <= h <= hi[0] and lo[1] <= s <= hi[1] and lo[2] <= v <= hi[2]

        if in_range("green"):
            return ColorClassification(
                color=DetectedColor.GREEN, confidence=0.95, ratios={"green": 1.0}
            )
        if in_range("orange"):
            return ColorClassification(
                color=DetectedColor.ORANGE, confidence=0.95, ratios={"orange": 1.0}
            )
        if in_range("red_low") or in_range("red_high"):
            return ColorClassification(
                color=DetectedColor.RED, confidence=0.95, ratios={"red": 1.0}
            )
        if in_range("grey") or s < 45:
            return ColorClassification(
                color=DetectedColor.GREY, confidence=0.92, ratios={"grey": 1.0}
            )
        return ColorClassification(color=DetectedColor.UNKNOWN, confidence=0.3, ratios={})

    def detect_button_boundaries(
        self,
        bgr_img: np.ndarray,
        target_color: DetectedColor | None = None,
        min_area: int = 400,
    ) -> list[tuple[int, int, int, int]]:
        """Detect candidate rectangular button boundaries in an image using OpenCV contours."""
        if bgr_img is None or bgr_img.size == 0:
            return []
        hsv = cv2.cvtColor(bgr_img, cv2.COLOR_BGR2HSV)

        if target_color == DetectedColor.GREEN:
            lo, hi = self.hsv_ranges["green"]
            mask = cv2.inRange(hsv, np.array(lo, np.uint8), np.array(hi, np.uint8))
        elif target_color == DetectedColor.ORANGE:
            lo, hi = self.hsv_ranges["orange"]
            mask = cv2.inRange(hsv, np.array(lo, np.uint8), np.array(hi, np.uint8))
        else:
            gray = cv2.cvtColor(bgr_img, cv2.COLOR_BGR2GRAY)
            edges = cv2.Canny(gray, 40, 120)
            kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 3))
            mask = cv2.dilate(edges, kernel, iterations=1)

        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes: list[tuple[int, int, int, int]] = []
        for cnt in contours:
            x, y, w, h = cv2.boundingRect(cnt)
            if w * h >= min_area and 20 <= w <= 500 and 16 <= h <= 120:
                boxes.append((int(x), int(y), int(w), int(h)))
        boxes.sort(key=lambda b: (b[1], b[0]))
        return boxes

    def crop_normalized_region(
        self, bgr_img: np.ndarray, region: Mapping[str, Any]
    ) -> tuple[np.ndarray | None, tuple[int, int, int, int] | None]:
        """Crop a calibrated normalized region (x_ratio, y_ratio, w_ratio, h_ratio) safely."""
        if bgr_img is None or bgr_img.size == 0:
            return None, None
        img_h, img_w = bgr_img.shape[:2]
        x = max(0, min(img_w - 1, int(float(region.get("x_ratio", 0.0)) * img_w)))
        y = max(0, min(img_h - 1, int(float(region.get("y_ratio", 0.0)) * img_h)))
        w = max(1, min(img_w - x, int(float(region.get("w_ratio", 0.0)) * img_w)))
        h = max(1, min(img_h - y, int(float(region.get("h_ratio", 0.0)) * img_h)))
        if w < 4 or h < 4:
            return None, None
        return bgr_img[y : y + h, x : x + w], (x, y, w, h)

    @staticmethod
    def _parse_css_rgb(css_color: str) -> tuple[int, int, int, float] | None:
        if not css_color:
            return None
        s = css_color.strip().lower()
        m = re.match(
            r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*([0-9.]+))?\s*\)", s
        )
        if m:
            return (
                int(m.group(1)),
                int(m.group(2)),
                int(m.group(3)),
                float(m.group(4)) if m.group(4) is not None else 1.0,
            )
        if s.startswith("#") and len(s) in (4, 7):
            if len(s) == 4:
                r = int(s[1] * 2, 16)
                g = int(s[2] * 2, 16)
                b = int(s[3] * 2, 16)
            else:
                r = int(s[1:3], 16)
                g = int(s[3:5], 16)
                b = int(s[5:7], 16)
            return (r, g, b, 1.0)
        return None
