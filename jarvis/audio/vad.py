"""Voice activity detection with utterance endpointing.

Backends (config `vad.engine`):
  auto     -> Silero ONNX if available, else webrtcvad, else energy
  silero   -> Silero VAD ONNX (bundled via openWakeWord, CPU)
  webrtcvad-> Google's WebRTC VAD (small wheel, robust in mild noise)
  energy   -> pure-RMS fallback with an adaptive noise floor
All engines work on 16 kHz mono int16 frames and share the same API.
"""
from __future__ import annotations

import logging
import os
import queue
import time
from dataclasses import dataclass, field

import numpy as np

logger = logging.getLogger("jarvis.audio.vad")

FRAME_MS = 30
FRAME_SAMPLES = 480


def find_silero_onnx() -> str | None:
    try:
        import openwakeword

        cand = os.path.join(os.path.dirname(openwakeword.__file__), "resources", "models", "silero_vad.onnx")
        if os.path.isfile(cand):
            return cand
    except Exception:
        pass
    return None


@dataclass
class VadConfig:
    engine: str = "auto"
    silence_timeout_ms: int = 700
    min_speech_ms: int = 250
    max_utterance_seconds: int = 15
    energy_threshold: int = 300
    aggressiveness: int = 2
    preroll_ms: int = 300

    @classmethod
    def from_dict(cls, data: dict | None) -> "VadConfig":
        data = data or {}
        valid = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in valid})


class EnergyVad:
    """RMS energy gate against an adaptive noise floor."""

    def __init__(self, config: VadConfig) -> None:
        self.config = config
        self.noise_floor = float(config.energy_threshold)
        self._floor_alpha = 0.05

    def update_noise_floor(self, frame: np.ndarray) -> None:
        rms = float(np.sqrt(np.mean(np.square(frame.astype(np.float64)))))
        self.noise_floor = (1 - self._floor_alpha) * self.noise_floor + self._floor_alpha * rms

    def is_speech(self, frame: np.ndarray) -> bool:
        rms = float(np.sqrt(np.mean(np.square(frame.astype(np.float64)))))
        threshold = max(self.config.energy_threshold, self.noise_floor * 2.5)
        result = rms > threshold
        if not result:
            self.update_noise_floor(frame)
        return result


class WebRtcVad:
    def __init__(self, config: VadConfig) -> None:
        import webrtcvad

        self._vad = webrtcvad.Vad(config.aggressiveness)

    def is_speech(self, frame: np.ndarray) -> bool:
        data = frame.astype("<i2").tobytes()
        if len(data) != FRAME_SAMPLES * 2:
            pad = np.zeros(FRAME_SAMPLES - len(frame), dtype=np.int16)
            data = np.concatenate([frame.astype("<i2"), pad]).tobytes()
        return bool(self._vad.is_speech(data, 16000))

    def update_noise_floor(self, frame: np.ndarray) -> None:
        return None


class SileroVad:
    """Silero ONNX neural VAD running on CPU (zero VRAM)."""

    def __init__(self, config: VadConfig, threshold: float = 0.5) -> None:
        import onnxruntime as ort

        model_path = find_silero_onnx()
        if not model_path:
            raise ImportError("silero_vad.onnx not found")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        opts.inter_op_num_threads = 1
        self._session = ort.InferenceSession(model_path, sess_options=opts, providers=["CPUExecutionProvider"])
        self._threshold = threshold
        self._sr = np.array(16000, dtype=np.int64)
        self.reset_state()

    def reset_state(self) -> None:
        self._h = np.zeros((2, 1, 64), dtype=np.float32)
        self._c = np.zeros((2, 1, 64), dtype=np.float32)

    def probability(self, frame: np.ndarray) -> float:
        audio = np.asarray(frame, dtype=np.float32).reshape(1, -1) / 32768.0
        out, hn, cn = self._session.run(
            None,
            {"input": audio, "sr": self._sr, "h": self._h, "c": self._c},
        )
        self._h, self._c = hn, cn
        return float(out[0][0])

    def is_speech(self, frame: np.ndarray) -> bool:
        return self.probability(frame) >= self._threshold

    def update_noise_floor(self, frame: np.ndarray) -> None:
        return None


class SpeechSegmenter:
    """Feeds 30 ms frames and returns complete utterances (speech -> silence)."""

    def __init__(self, config: VadConfig | None = None) -> None:
        self.config = config or VadConfig()
        self._backend = self._make_backend()
        self.reset()

    def _make_backend(self):
        preference = (self.config.engine or "auto").lower()
        if preference in ("auto", "silero"):
            try:
                return SileroVad(self.config)
            except Exception:
                if preference == "silero":
                    raise
                logger.debug("Silero VAD unavailable; trying webrtcvad")
        if preference in ("auto", "webrtcvad"):
            try:
                return WebRtcVad(self.config)
            except ImportError:
                if preference == "webrtcvad":
                    raise
                logger.info("webrtcvad unavailable; using energy VAD")
        return EnergyVad(self.config)

    @property
    def backend_name(self) -> str:
        return self._backend.__class__.__name__

    def reset(self) -> None:
        if hasattr(self._backend, "reset_state"):
            self._backend.reset_state()
        self._frames: list[np.ndarray] = []
        self._preroll: list[np.ndarray] = []
        self._speech_frames = 0
        self._silence_ms = 0
        self._speaking = False
        self._started_at = 0.0
        self._max_frames = int(self.config.max_utterance_seconds * 1000 / FRAME_MS)
        self._preroll_frames = max(1, self.config.preroll_ms // FRAME_MS)
        self._min_speech_frames = max(1, self.config.min_speech_ms // FRAME_MS)

    @property
    def speaking(self) -> bool:
        return self._speaking

    def feed(self, frame: np.ndarray) -> np.ndarray | None:
        """Feed one 30 ms frame; returns the full utterance when speech ends."""
        speech = self._backend.is_speech(frame)
        if not self._speaking:
            self._preroll.append(frame)
            if len(self._preroll) > self._preroll_frames:
                self._preroll.pop(0)
            if speech:
                self._speaking = True
                self._speech_frames = 1
                self._silence_ms = 0
                self._started_at = time.monotonic()
                self._frames = list(self._preroll)
                self._preroll = []
            return None

        if speech:
            self._speech_frames += 1
            self._silence_ms = 0
        else:
            self._silence_ms += FRAME_MS
        self._frames.append(frame)

        elapsed_ms = (time.monotonic() - self._started_at) * 1000
        if elapsed_ms > self.config.max_utterance_seconds * 1000:
            return self._finish()
        if self._silence_ms >= self.config.silence_timeout_ms and self._speech_frames >= self._min_speech_frames:
            return self._finish()
        return None

    def _finish(self) -> np.ndarray | None:
        if not self._frames:
            self.reset()
            return None
        audio = np.concatenate(self._frames).astype(np.int16)
        self.reset()
        return audio

    def finish_now(self) -> np.ndarray | None:
        """Force-end the current utterance (push-to-talk release)."""
        if self._speaking and self._speech_frames >= self._min_speech_frames:
            return self._finish()
        self.reset()
        return None


class UtteranceStream:
    """Convenience wrapper: push raw bytes/frames, get utterances from a queue."""

    def __init__(self, config: VadConfig | None = None) -> None:
        self.segmenter = SpeechSegmenter(config)
        self.utterances: queue.Queue = queue.Queue()

    def push(self, audio: np.ndarray) -> None:
        offset = 0
        while offset + FRAME_SAMPLES <= len(audio):
            frame = audio[offset:offset + FRAME_SAMPLES]
            utterance = self.segmenter.feed(frame)
            if utterance is not None and len(utterance) > 0:
                self.utterances.put(utterance)
            offset += FRAME_SAMPLES

    def drain(self) -> list[np.ndarray]:
        items = []
        while True:
            try:
                items.append(self.utterances.get_nowait())
            except queue.Empty:
                return items
