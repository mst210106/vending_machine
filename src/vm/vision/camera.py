"""カメラ＋OpenCV による人物検知（実機用）.

依存: ``opencv-python-headless``。まずは OpenCV 同梱の HOG 人物検出器で始め、
精度・速度が不足する場合は軽量 DNN（MobileNet-SSD 等）に差し替える（PresenceSensor を実装するだけ）。
フレームは判定後すぐ破棄し、ディスクやネットワークへは出さない。
"""

from __future__ import annotations

from ..hal.interfaces import PresenceSensor


class HogCameraPresence(PresenceSensor):
    def __init__(self, camera_index: int = 0, width: int = 640, min_height_ratio: float = 0.35) -> None:
        import cv2

        self._cv2 = cv2
        self._cap = cv2.VideoCapture(camera_index)
        self._width = width
        self._min_h = min_height_ratio  # 画面高さに対する人物の高さ（近さの目安）
        self._hog = cv2.HOGDescriptor()
        self._hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())

    def person_in_view(self) -> bool:
        ok, frame = self._cap.read()
        if not ok:
            return False
        h, w = frame.shape[:2]
        scale = self._width / w
        small = self._cv2.resize(frame, (self._width, int(h * scale)))
        rects, _ = self._hog.detectMultiScale(small, winStride=(8, 8), padding=(8, 8), scale=1.05)
        del frame  # 画像を保持しない
        return any(rh >= small.shape[0] * self._min_h for (_, _, _, rh) in rects)
