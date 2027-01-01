"""Wake word detection (openWakeWord, pre-trained "hey_jarvis") with auto-download."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass

import numpy as np

logger = logging.getLogger("jarvis.audio.wake")

WAKE_FRAME = 1280


class WakeWordError(RuntimeError):
    pass


def _ensure_onnx_models(model_name: str = "hey_jarvis") -> str | None:
    """Ensure ONNX feature + wakeword files exist (openWakeWord skips .onnx if .tflite exists).

    Returns explicit fallback cache dir if site-packages resources dir is not writable, else None.
    """
    import os
    import pathlib

    import openwakeword
    import openwakeword.utils as oww_utils

    pkg_dir = os.path.join(str(pathlib.Path(openwakeword.__file__).parent.resolve()), "resources", "models")
    fallback_dir = os.path.expandvars(r"%APPDATA%\Jarvis\models\openwakeword")
    urls: list[str] = []
    for fm in (getattr(openwakeword, "FEATURE_MODELS", None) or {}).values():
        u = str(fm.get("download_url", ""))
        if u:
            urls.append(u.replace(".tflite", ".onnx"))
    for k, m in (getattr(openwakeword, "MODELS", None) or {}).items():
        u = str(m.get("download_url", ""))
        if u and (model_name in u or model_name == k):
            urls.append(u.replace(".tflite", ".onnx"))
            break

    missing_in_pkg = [u for u in urls if not os.path.isfile(os.path.join(pkg_dir, u.rsplit("/", 1)[-1]))]
    if not missing_in_pkg:
        return None

    target_dir = pkg_dir
    try:
        os.makedirs(pkg_dir, exist_ok=True)
        probe = os.path.join(pkg_dir, ".jarvis_write_probe")
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write("ok")
        os.remove(probe)
    except OSError:
        os.makedirs(fallback_dir, exist_ok=True)
        target_dir = fallback_dir

    for url in missing_in_pkg:
        fname = url.rsplit("/", 1)[-1]
        if not os.path.isfile(os.path.join(target_dir, fname)):
            logger.info("Downloading missing wake ONNX asset: %s", fname)
            oww_utils.download_file(url, target_dir)
    return target_dir if target_dir != pkg_dir else None


def ensure_wake_model(model_name: str = "hey_jarvis") -> None:
    """Download the openWakeWord models once (bundled target directory)."""
    from openwakeword.utils import download_models

    download_models([model_name])
    _ensure_onnx_models(model_name)


@dataclass
class WakeWordConfig:
    model: str = "hey_jarvis"
    threshold: float = 0.5
    refractory_seconds: float = 2.0
    cooldown_frames: int = 8

    @classmethod
    def from_dict(cls, data: dict | None, model: str | None = None) -> "WakeWordConfig":
        data = dict(data or {})
        if model and "model" not in data:
            data["model"] = model
        valid = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in valid})


class WakeWordDetector:
    """Streaming wake-word detector; feed 80 ms int16 frames at 16 kHz."""

    def __init__(self, config: WakeWordConfig | None = None) -> None:
        self.config = config or WakeWordConfig()
        self._model = None
        self._lock = threading.Lock()
        self._last_trigger = 0.0
        self._counter = 0

    def load(self) -> None:
        try:
            from openwakeword.model import Model
        except ImportError as exc:
            raise WakeWordError("openWakeWord is not installed. Run: pip install openwakeword") from exc
        try:
            with self._lock:
                if self._model is None:
                    fallback_dir = _ensure_onnx_models(self.config.model)
                    if fallback_dir:
                        import os
                        import openwakeword

                        wake_urls = [
                            str(m.get("download_url", "")).replace(".tflite", ".onnx")
                            for k, m in (getattr(openwakeword, "MODELS", None) or {}).items()
                            if self.config.model in str(m.get("download_url", "")) or self.config.model == k
                        ]
                        wake_arg = (
                            [os.path.join(fallback_dir, wake_urls[0].rsplit("/", 1)[-1])]
                            if wake_urls
                            else [self.config.model]
                        )
                        extra_kwargs = {}
                        melspec = os.path.join(fallback_dir, "melspectrogram.onnx")
                        if os.path.isfile(melspec):
                            extra_kwargs["melspec_model_path"] = melspec
                        emb = os.path.join(fallback_dir, "embedding_model.onnx")
                        if os.path.isfile(emb):
                            extra_kwargs["embedding_model_path"] = emb
                        self._model = Model(wakeword_models=wake_arg, inference_framework="onnx", **extra_kwargs)
                    else:
                        self._model = Model(wakeword_models=[self.config.model], inference_framework="onnx")
        except Exception as exc:
            raise WakeWordError(
                f"Wake model '{self.config.model}' could not be loaded ({exc}). "
                "Run: python -c \"from openwakeword.utils import download_models; download_models(['hey_jarvis'])\""
            ) from exc

    @property
    def ready(self) -> bool:
        return self._model is not None

    def reset(self) -> None:
        if self._model is not None:
            try:
                self._model.reset()
            except Exception:
                logger.debug("Wake model reset failed", exc_info=True)

    def score(self, frame: np.ndarray) -> float:
        if self._model is None:
            raise WakeWordError("Wake detector not loaded. Call load() first.")
        if len(frame) != WAKE_FRAME:
            raise WakeWordError(f"Wake frame must be {WAKE_FRAME} samples, got {len(frame)}")
        predictions = self._model.predict(frame.astype(np.int16))
        return float(predictions.get(self.config.model, 0.0))

    def check(self, frame: np.ndarray) -> tuple[bool, float]:
        """Returns (triggered, score) with a refractory window."""
        value = self.score(frame)
        triggered = False
        now = time.monotonic()
        if value >= self.config.threshold and (now - self._last_trigger) >= self.config.refractory_seconds:
            triggered = True
            self._last_trigger = now
        return triggered, value
