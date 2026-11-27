"""Interactive Button Region & HSV Color Calibration Window."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from config.settings import AppSettings
from detection.color_detector import ColorDetector


class CalibrationCanvas(QLabel):
    """Image canvas supporting click-and-drag bounding box calibration."""

    region_selected = Signal(tuple)  # (x, y, w, h) in original image coordinates

    def __init__(self) -> None:
        super().__init__("Capture screenshot from Edge or load an image to calibrate button areas.")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(640, 380)
        self._bgr_img: np.ndarray | None = None
        self._display_pixmap: QPixmap | None = None
        self._dragging = False
        self._start_pt = QPoint()
        self._end_pt = QPoint()
        self._saved_rects: dict[str, dict[str, float]] = {}

    def set_bgr_image(self, bgr: np.ndarray) -> None:
        self._bgr_img = bgr
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888)
        self._display_pixmap = QPixmap.fromImage(qimg)
        self.update()

    def set_saved_regions(self, regions: dict[str, dict[str, float]]) -> None:
        self._saved_rects = regions
        self.update()

    def _scaled_target_rect(self) -> QRect:
        if self._display_pixmap is None:
            return QRect()
        scaled = self._display_pixmap.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        x = (self.width() - scaled.width()) // 2
        y = (self.height() - scaled.height()) // 2
        return QRect(x, y, scaled.width(), scaled.height())

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._bgr_img is not None:
            self._dragging = True
            self._start_pt = event.position().toPoint()
            self._end_pt = self._start_pt
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self._end_pt = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self._end_pt = event.position().toPoint()
            target = self._scaled_target_rect()
            if self._bgr_img is None or target.width() <= 0 or target.height() <= 0:
                return
            sel = QRect(self._start_pt, self._end_pt).normalized().intersected(target)
            if sel.width() < 8 or sel.height() < 8:
                return
            img_h, img_w = self._bgr_img.shape[:2]
            ix = int((sel.x() - target.x()) / target.width() * img_w)
            iy = int((sel.y() - target.y()) / target.height() * img_h)
            iw = int(sel.width() / target.width() * img_w)
            ih = int(sel.height() / target.height() * img_h)
            self.region_selected.emit((ix, iy, iw, ih))
            self.update()

    def paintEvent(self, event) -> None:
        if self._display_pixmap is None:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        target = self._scaled_target_rect()
        painter.drawPixmap(target, self._display_pixmap)

        # Draw saved regions
        pen = QPen(QColor("#22C55E"), 2)
        painter.setPen(pen)
        for name, reg in self._saved_rects.items():
            rx = target.x() + int(reg.get("x_ratio", 0.0) * target.width())
            ry = target.y() + int(reg.get("y_ratio", 0.0) * target.height())
            rw = int(reg.get("w_ratio", 0.0) * target.width())
            rh = int(reg.get("h_ratio", 0.0) * target.height())
            painter.drawRect(rx, ry, rw, rh)
            painter.drawText(rx + 2, max(12, ry - 4), name)

        # Draw active drag rectangle
        if self._dragging:
            painter.setPen(QPen(QColor("#3B82F6"), 2, Qt.PenStyle.DashLine))
            painter.drawRect(QRect(self._start_pt, self._end_pt).normalized())


class CalibrationWidget(QWidget):
    """Allows operator to calibrate button regions and verify OpenCV HSV color detection."""

    capture_screenshot_requested = Signal()
    calibration_saved = Signal(dict)

    BUTTON_OPTIONS = [
        ("AVC Class", "avc_class"),
        ("TC Class", "tc_class"),
        ("Fake Violation", "fake_violation"),
        ("Confirm", "confirm"),
        ("Previous (<< Prev)", "previous"),
        ("Next (Next >>)", "next"),
    ]

    def __init__(self, settings: AppSettings) -> None:
        super().__init__()
        self.settings = settings
        self.color_detector = ColorDetector(settings.audit.hsv_ranges)
        self._build_ui()

    def _build_ui(self) -> None:
        vbox = QVBoxLayout(self)

        top = QHBoxLayout()
        self.target_combo = QComboBox()
        for label, key in self.BUTTON_OPTIONS:
            self.target_combo.addItem(label, key)

        cap_btn = QPushButton("Capture From Edge")
        cap_btn.setObjectName("SecondaryBtn")
        cap_btn.clicked.connect(self.capture_screenshot_requested.emit)

        load_btn = QPushButton("Load Image File...")
        load_btn.clicked.connect(self._load_image_file)

        clear_btn = QPushButton("Clear Selected Region")
        clear_btn.clicked.connect(self._clear_current)

        save_btn = QPushButton("Save Calibration")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._save_calibration)

        top.addWidget(QLabel("Target Button:"))
        top.addWidget(self.target_combo)
        top.addWidget(cap_btn)
        top.addWidget(load_btn)
        top.addWidget(clear_btn)
        top.addStretch(1)
        top.addWidget(save_btn)
        vbox.addLayout(top)

        self.canvas = CalibrationCanvas()
        self.canvas.set_saved_regions(self.settings.audit.calibrated_regions)
        self.canvas.region_selected.connect(self._on_region_drawn)
        vbox.addWidget(self.canvas, stretch=1)

        self.info_lbl = QLabel("Draw a rectangle around the selected button to test OpenCV HSV detection.")
        vbox.addWidget(self.info_lbl)

    def load_screenshot_bytes(self, png_bytes: bytes) -> None:
        bgr = ColorDetector.decode_png(png_bytes)
        self.canvas.set_bgr_image(bgr)
        self.info_lbl.setText("Screenshot loaded. Drag a rectangle over a button to calibrate.")

    def _load_image_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Screenshot Image", "", "Images (*.png *.jpg *.jpeg *.bmp)"
        )
        if not path:
            return
        img = cv2.imread(path)
        if img is None:
            QMessageBox.warning(self, "Error", "Could not read selected image.")
            return
        self.canvas.set_bgr_image(img)

    def _on_region_drawn(self, rect: tuple[int, int, int, int]) -> None:
        bgr = self.canvas._bgr_img
        if bgr is None:
            return
        x, y, w, h = rect
        img_h, img_w = bgr.shape[:2]
        key = self.target_combo.currentData()
        norm = {
            "x_ratio": round(x / img_w, 6),
            "y_ratio": round(y / img_h, 6),
            "w_ratio": round(w / img_w, 6),
            "h_ratio": round(h / img_h, 6),
        }
        self.settings.audit.calibrated_regions[key] = norm
        self.canvas.set_saved_regions(self.settings.audit.calibrated_regions)

        crop = bgr[y : y + h, x : x + w]
        cls = self.color_detector.classify_bgr_region(crop)
        self.info_lbl.setText(
            f"Calibrated '{key}': Color={cls.color.value}, Confidence={cls.confidence:.2%}, "
            f"Ratios={cls.ratios}, Normalized={norm}"
        )

    def _clear_current(self) -> None:
        key = self.target_combo.currentData()
        self.settings.audit.calibrated_regions.pop(key, None)
        self.canvas.set_saved_regions(self.settings.audit.calibrated_regions)
        self.info_lbl.setText(f"Cleared calibrated region for '{key}'.")

    def _save_calibration(self) -> None:
        self.settings.save()
        self.calibration_saved.emit(self.settings.audit.calibrated_regions)
        QMessageBox.information(self, "Calibration Saved", "Button calibration saved to settings.")
