"""OCR fallback engine using OpenCV preprocessing and Tesseract OCR."""

from __future__ import annotations

import os
import shutil
from typing import Optional

import cv2
import numpy as np


class OcrEngine:
    """Provides text extraction from OpenCV BGR images when DOM text is unavailable."""

    def __init__(self, tesseract_cmd: str = "") -> None:
        self.tesseract_cmd = tesseract_cmd.strip()
        self._available, self._status_message = self._probe_tesseract()

    @property
    def is_available(self) -> bool:
        return self._available

    @property
    def status_message(self) -> str:
        return self._status_message

    def _probe_tesseract(self) -> tuple[bool, str]:
        try:
            import pytesseract
        except ImportError as exc:
            return False, f"pytesseract package not installed: {exc}"

        if self.tesseract_cmd and os.path.exists(self.tesseract_cmd):
            pytesseract.pytesseract.tesseract_cmd = self.tesseract_cmd
            return True, f"Tesseract configured at {self.tesseract_cmd}"

        found = shutil.which("tesseract")
        if found:
            pytesseract.pytesseract.tesseract_cmd = found
            return True, f"Tesseract found at {found}"

        # Standard Windows installation paths
        for win_path in (
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        ):
            if os.path.exists(win_path):
                pytesseract.pytesseract.tesseract_cmd = win_path
                return True, f"Tesseract found at {win_path}"

        return False, "Tesseract binary not found on PATH; OCR fallback disabled until configured."

    @staticmethod
    def preprocess_for_ocr(bgr_img: np.ndarray) -> np.ndarray:
        """Upscale, denoise, and convert dark/light UI crops into crisp text for OCR."""
        if bgr_img is None or bgr_img.size == 0:
            return bgr_img
        gray = cv2.cvtColor(bgr_img, cv2.COLOR_BGR2GRAY)
        # Upscale 2x for small UI labels
        scaled = cv2.resize(gray, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        # Invert if dark background (TollXpert uses dark charcoal UI)
        if float(np.mean(scaled)) < 120.0:
            scaled = cv2.bitwise_not(scaled)
        blurred = cv2.GaussianBlur(scaled, (3, 3), 0)
        _, thresh = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        return thresh

    def extract_text(self, bgr_img: np.ndarray, *, psm: int = 6) -> str:
        """Extract recognized text from an OpenCV BGR image."""
        if not self._available or bgr_img is None or bgr_img.size == 0:
            return ""
        try:
            import pytesseract

            processed = self.preprocess_for_ocr(bgr_img)
            config = f"--oem 3 --psm {psm}"
            text = pytesseract.image_to_string(processed, config=config)
            return (text or "").strip()
        except Exception:
            return ""

    def extract_text_from_png(self, png_bytes: bytes, *, psm: int = 6) -> str:
        """Decode PNG bytes and run OCR."""
        if not png_bytes:
            return ""
        arr = np.frombuffer(png_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return ""
        return self.extract_text(img, psm=psm)
