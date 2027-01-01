"""Hand-gesture mouse controller (MediaPipe Hands / Tasks HandLandmarker + OpenCV)."""
from __future__ import annotations

import logging
import math
import os
import threading
import time
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

logger = logging.getLogger("jarvis.tools.gesture")

HAND_LANDMARKER_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
)

HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20),
    (0, 17),
]


@dataclass
class GestureConfig:
    camera_index: int = 0
    target_fps: int = 30
    sensitivity: float = 1.4
    smoothing: float = 0.45
    pinch_threshold: float = 0.055
    active_region: tuple[float, float, float, float] = (0.30, 0.42, 0.72, 0.76)
    show_preview_window: bool = False


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def classify_hand_gesture(landmarks: list[tuple[float, float]], pinch_threshold: float = 0.055) -> dict[str, Any]:
    """Classify 21 normalized (x, y) hand landmarks into cursor/click/scroll/pause gestures."""
    if len(landmarks) < 21:
        return {"gesture": "none"}

    thumb_tip = landmarks[4]
    index_tip = landmarks[8]
    middle_tip = landmarks[12]

    index_up = landmarks[8][1] < landmarks[6][1]
    middle_up = landmarks[12][1] < landmarks[10][1]
    ring_up = landmarks[16][1] < landmarks[14][1]
    pinky_up = landmarks[20][1] < landmarks[18][1]

    pinch_index = _dist(thumb_tip, index_tip) < pinch_threshold
    pinch_middle = _dist(thumb_tip, middle_tip) < pinch_threshold

    if pinch_index and pinch_middle:
        return {"gesture": "right_pinch", "cursor": index_tip}
    if pinch_index:
        return {"gesture": "pinch", "cursor": index_tip}
    if pinch_middle and index_up:
        return {"gesture": "right_pinch", "cursor": index_tip}

    if not index_up and not middle_up and not ring_up and not pinky_up:
        return {"gesture": "fist", "cursor": index_tip}
    if index_up and middle_up and ring_up and pinky_up:
        return {"gesture": "palm", "cursor": index_tip}
    if index_up and middle_up and not ring_up and not pinky_up:
        return {"gesture": "scroll", "cursor": ((index_tip[0] + middle_tip[0]) / 2, (index_tip[1] + middle_tip[1]) / 2)}
    if index_up and not middle_up:
        return {"gesture": "move", "cursor": index_tip}
    return {"gesture": "neutral", "cursor": index_tip}


def ensure_hand_model(model_dir: str) -> str:
    os.makedirs(model_dir, exist_ok=True)
    path = os.path.join(model_dir, "hand_landmarker.task")
    if not os.path.isfile(path):
        logger.info("Downloading MediaPipe hand_landmarker.task (~7.5 MB)...")
        urllib.request.urlretrieve(HAND_LANDMARKER_URL, path)
    return path


class GestureController:
    """Runs webcam hand tracking in a background thread at ~30 FPS."""

    def __init__(self, config, bus=None, on_frame: Callable[[Any], None] | None = None) -> None:
        self.app_config = config
        self.bus = bus
        self.on_frame = on_frame
        gcfg = config.get("gestures") or {}
        region = gcfg.get("active_region", [0.30, 0.42, 0.72, 0.76])
        self.cfg = GestureConfig(
            camera_index=int(gcfg.get("camera_index", 0)),
            target_fps=int(gcfg.get("target_fps", 30)),
            sensitivity=float(gcfg.get("sensitivity", 1.4)),
            smoothing=float(gcfg.get("smoothing", 0.45)),
            pinch_threshold=float(gcfg.get("pinch_threshold", 0.055)),
            active_region=(float(region[0]), float(region[1]), float(region[2]), float(region[3])),
            show_preview_window=bool(gcfg.get("show_preview_window", False)),
        )
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.paused = False
        self.last_gesture = "idle"
        self.last_error = ""
        self.fps = 0.0
        self._smooth_x: float | None = None
        self._smooth_y: float | None = None
        self._dragging = False
        self._pinch_started = 0.0
        self._pinch_anchor: tuple[int, int] | None = None
        self._last_right_click = 0.0
        self._prev_scroll_y: float | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    def start(self, show_preview: bool | None = None) -> dict[str, Any]:
        if self.running:
            return self.status()
        if show_preview is not None:
            self.cfg.show_preview_window = show_preview
        self._stop.clear()
        self.paused = False
        self._thread = threading.Thread(target=self._loop, name="jarvis-gestures", daemon=True)
        self._thread.start()
        if self.bus:
            self.bus.emit("gesture.state", {"active": True, "paused": self.paused})
        return self.status()

    def stop(self) -> dict[str, Any]:
        self._stop.set()
        if self._dragging:
            try:
                import pyautogui

                pyautogui.mouseUp()
            except Exception:
                pass
            self._dragging = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self.last_gesture = "idle"
        if self.bus:
            self.bus.emit("gesture.state", {"active": False, "paused": False})
        return self.status()

    def status(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "paused": self.paused,
            "last_gesture": self.last_gesture,
            "fps": round(self.fps, 1),
            "sensitivity": self.cfg.sensitivity,
            "smoothing": self.cfg.smoothing,
            "active_region": list(self.cfg.active_region),
        }

    def update_calibration(
        self,
        sensitivity: float | None = None,
        smoothing: float | None = None,
        active_region: list[float] | None = None,
    ) -> dict[str, Any]:
        if sensitivity is not None:
            self.cfg.sensitivity = max(0.3, min(3.0, float(sensitivity)))
            self.app_config.set("gestures.sensitivity", self.cfg.sensitivity)
        if smoothing is not None:
            self.cfg.smoothing = max(0.05, min(0.9, float(smoothing)))
            self.app_config.set("gestures.smoothing", self.cfg.smoothing)
        if active_region and len(active_region) == 4:
            self.cfg.active_region = tuple(float(x) for x in active_region)  # type: ignore[assignment]
            self.app_config.set("gestures.active_region", list(self.cfg.active_region))
        return self.status()

    def _create_detector(self):
        import mediapipe as mp

        if hasattr(mp, "solutions") and hasattr(mp.solutions, "hands"):
            hands = mp.solutions.hands.Hands(
                max_num_hands=1,
                min_detection_confidence=0.6,
                min_tracking_confidence=0.6,
            )
            return ("legacy", hands)

        from mediapipe.tasks.python import BaseOptions, vision

        model_dir = self.app_config.path("models")
        model_path = ensure_hand_model(model_dir)
        options = vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=model_path),
            running_mode=vision.RunningMode.IMAGE,
            num_hands=1,
            min_hand_detection_confidence=0.55,
            min_hand_presence_confidence=0.55,
            min_tracking_confidence=0.55,
        )
        return ("tasks", vision.HandLandmarker.create_from_options(options))

    def _extract_landmarks(self, detector_tuple, rgb_frame) -> list[tuple[float, float]]:
        kind, det = detector_tuple
        if kind == "legacy":
            res = det.process(rgb_frame)
            if not res.multi_hand_landmarks:
                return []
            return [(lm.x, lm.y) for lm in res.multi_hand_landmarks[0].landmark]
        import mediapipe as mp

        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
        res = det.detect(mp_image)
        if not res.hand_landmarks:
            return []
        return [(lm.x, lm.y) for lm in res.hand_landmarks[0]]

    def _apply_gesture(self, info: dict[str, Any], screen_w: int, screen_h: int) -> None:
        import pyautogui

        gesture = info.get("gesture", "none")
        self.last_gesture = gesture

        if gesture == "fist":
            self.paused = True
            if self._dragging:
                pyautogui.mouseUp()
                self._dragging = False
            return
        if gesture == "palm":
            self.paused = False
            return
        if self.paused or gesture in ("none", "neutral"):
            if self._dragging:
                pyautogui.mouseUp()
                self._dragging = False
            self._prev_scroll_y = None
            return

        cx, cy = info["cursor"]
        x0, y0, x1, y1 = self.cfg.active_region
        nx = max(0.0, min(1.0, (cx - x0) / max(0.05, x1 - x0)))
        ny = max(0.0, min(1.0, (cy - y0) / max(0.05, y1 - y0)))
        target_x = max(0, min(screen_w - 1, nx * screen_w * self.cfg.sensitivity - (self.cfg.sensitivity - 1) * screen_w / 2))
        target_y = max(0, min(screen_h - 1, ny * screen_h * self.cfg.sensitivity - (self.cfg.sensitivity - 1) * screen_h / 2))

        alpha = self.cfg.smoothing
        if self._smooth_x is None:
            self._smooth_x, self._smooth_y = target_x, target_y
        else:
            nx_s = (1 - alpha) * self._smooth_x + alpha * target_x
            ny_s = (1 - alpha) * self._smooth_y + alpha * target_y
            # 3px jitter deadzone keeps cursor steady when holding still to click
            if math.hypot(nx_s - self._smooth_x, ny_s - self._smooth_y) >= 3.0:
                self._smooth_x, self._smooth_y = nx_s, ny_s

        if gesture == "move":
            if self._dragging:
                pyautogui.mouseUp(_pause=False)
                self._dragging = False
            self._pinch_started = 0.0
            self._prev_scroll_y = None
            pyautogui.moveTo(int(self._smooth_x), int(self._smooth_y), _pause=False)
        elif gesture == "pinch":
            now = time.monotonic()
            if self._pinch_started == 0.0:
                self._pinch_started = now
                self._pinch_anchor = (int(self._smooth_x), int(self._smooth_y))
                pyautogui.mouseDown(_pause=False)
                self._dragging = True
            elif (now - self._pinch_started) >= 0.30:
                # Hold cursor steady for first 300ms so single clicks never slip off small buttons
                pyautogui.moveTo(int(self._smooth_x), int(self._smooth_y), _pause=False)
        elif gesture == "right_pinch":
            now = time.monotonic()
            if now - self._last_right_click > 0.6:
                self._last_right_click = now
                pyautogui.rightClick(_pause=False)
        elif gesture == "scroll":
            if self._dragging:
                pyautogui.mouseUp(_pause=False)
                self._dragging = False
            if self._prev_scroll_y is not None:
                dy = (self._prev_scroll_y - cy) * 1400
                if abs(dy) >= 15:
                    pyautogui.scroll(int(dy), _pause=False)
            self._prev_scroll_y = cy

    def _loop(self) -> None:
        try:
            import cv2
            import pyautogui
        except ImportError as exc:
            logger.error("Gesture dependencies missing: %s", exc)
            self._stop.set()
            return

        pyautogui.FAILSAFE = False
        pyautogui.PAUSE = 0
        pyautogui.MINIMUM_DURATION = 0
        screen_w, screen_h = pyautogui.size()
        cap = None
        backends = [None]
        for attr in ("CAP_DSHOW", "CAP_MSMF"):
            api = getattr(cv2, attr, None)
            if api is not None:
                backends.append(api)
        for api in backends:
            candidate = cv2.VideoCapture(self.cfg.camera_index) if api is None else cv2.VideoCapture(self.cfg.camera_index, api)
            if candidate.isOpened():
                cap = candidate
                break
            candidate.release()
        if cap is not None and cap.isOpened():
            try:
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 480)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 360)
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass
        if cap is None or not cap.isOpened():
            from ..core.os_permissions import is_frameserver_disabled

            if is_frameserver_disabled():
                self.last_error = (
                    f"Could not open webcam #{self.cfg.camera_index}: Windows Camera Frame Server ('FrameServer') is Disabled.\n"
                    "Fix in Admin PowerShell: Set-Service FrameServer -StartupType Manual; Start-Service FrameServer"
                )
            else:
                self.last_error = (
                    f"Could not open webcam #{self.cfg.camera_index}. "
                    "Check Windows Camera Privacy Settings or close any app holding the webcam."
                )
            logger.error(self.last_error)
            if self.bus:
                self.bus.emit("gesture.error", {"message": self.last_error})
            self._stop.set()
            return
        try:
            detector = self._create_detector()
        except Exception as exc:
            self.last_error = f"Hand detector init failed: {exc}"
            logger.exception(self.last_error)
            if self.bus:
                self.bus.emit("gesture.error", {"message": self.last_error})
            cap.release()
            self._stop.set()
            return

        frame_budget = 1.0 / max(5, self.cfg.target_fps)
        try:
            while not self._stop.is_set():
                t0 = time.perf_counter()
                ok, frame = cap.read()
                if not ok:
                    time.sleep(0.05)
                    continue
                frame = cv2.flip(frame, 1)
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                landmarks = self._extract_landmarks(detector, rgb)
                h, w = frame.shape[:2]
                rx0, ry0, rx1, ry1 = self.cfg.active_region
                cv2.rectangle(frame, (int(rx0 * w), int(ry0 * h)), (int(rx1 * w), int(ry1 * h)), (0, 180, 220), 1)
                if landmarks:
                    info = classify_hand_gesture(landmarks, pinch_threshold=self.cfg.pinch_threshold)
                    self._apply_gesture(info, screen_w, screen_h)
                    for a, b in HAND_CONNECTIONS:
                        pa = (int(landmarks[a][0] * w), int(landmarks[a][1] * h))
                        pb = (int(landmarks[b][0] * w), int(landmarks[b][1] * h))
                        cv2.line(frame, pa, pb, (0, 230, 255), 2)
                    for lx, ly in landmarks:
                        cv2.circle(frame, (int(lx * w), int(ly * h)), 3, (255, 255, 255), -1)
                    cv2.putText(frame, f"{self.last_gesture} {'[PAUSED]' if self.paused else ''}",
                                (12, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 200), 2)
                else:
                    self.last_gesture = "no_hand"
                    cv2.putText(frame, "Place hand inside cyan box", (12, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (180, 220, 230), 1)
                if self.on_frame:
                    try:
                        self.on_frame(frame)
                    except Exception:
                        pass
                if self.cfg.show_preview_window:
                    cv2.imshow("JARVIS Gesture Control", frame)
                    if cv2.waitKey(1) & 0xFF == 27:
                        self._stop.set()
                        break
                dt = time.perf_counter() - t0
                if dt > 0:
                    self.fps = 0.8 * self.fps + 0.2 * (1.0 / dt)
                if dt < frame_budget:
                    time.sleep(frame_budget - dt)
        finally:
            cap.release()
            if self.cfg.show_preview_window:
                try:
                    cv2.destroyAllWindows()
                except Exception:
                    pass
            kind, det = detector
            if hasattr(det, "close"):
                try:
                    det.close()
                except Exception:
                    pass
