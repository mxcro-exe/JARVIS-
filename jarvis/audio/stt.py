"""Speech-to-text with faster-whisper (small int8 on CPU) + Tanglish normalisation."""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass

import numpy as np

logger = logging.getLogger("jarvis.audio.stt")

TANGLISH_HINT = "Vanakkam, pannu, sollu, epdi, irukku, venum, camera, screenshot, volume."

_PROMPT_HALLUCINATIONS = {
    "transcribe phonetically, do not translate.",
    "transcribe phonetically, do not translate",
    "vanakkam, pannu, sollu, epdi, irukku, venum, camera, screenshot, volume.",
}

_TRANSCRIPT_FIXES = [
    (r"\bpan(?:nu|na|ndu|du)\b", "pannu"),
    (r"\bsol(?:la|lu|lunga)\b", "sollu"),
    (r"\bsollunga\b", "sollunga"),
    (r"\bsollu da\b", "sollu da"),
    (r"\bep(?:di|diya)\b", "epdi"),
    (r"\bepdi iruk(?:ku|kirathu)\b", "epdi irukku"),
    (r"\bven(?:um|dam)\b", "venum"),
    (r"\bve(?:ndaam|ndiyam)\b", "venaam"),
    (r"\bkekka\b", "kekkala"),
    (r"\bpuriyala\b", "puriyavillai"),
    (r"\bse(?:ri|riya)\b", "seri"),
    (r"\bapps?aram\b", "appuram"),
    (r"\bmu(?:di|diya)\b", "mudiyala"),
    (r"\bmu:?diya\b", "mudiyala"),
    (r"\bkammi\b", "kammi"),
    (r"\bnalla\b", "nalla"),
    (r"\bsathiyama\b", "sathyam"),
    (r"\bun(?:akk|ga)\b", "unga"),
    (r"\ben(?:akk|ga|aku)\b", "enakku"),
    (r"\benna da\b", "enna da"),
    (r"\billa\b", "illai"),
    (r"\bvaa\b", "va"),
    (r"\bpogalam\b", "pogalam"),
]


@dataclass
class SttConfig:
    model: str = "small"
    compute: str = "int8"
    device: str = "cpu"
    language: str = ""
    beam_size: int = 1
    initial_prompt: str = ""
    confidence_threshold: float = 0.55
    confirm_low_confidence: bool = True

    @classmethod
    def from_dict(cls, data: dict | None) -> "SttConfig":
        data = data or {}
        valid = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in valid})


@dataclass
class Transcription:
    text: str
    confidence: float
    language: str
    duration_seconds: float
    processing_seconds: float

    @property
    def low_confidence(self) -> bool:
        return bool(self.text) and self.confidence < 0.55


def normalize_tanglish(text: str) -> str:
    """Clean up common Whisper romanisation errors for Tamil-in-English speech."""
    if not text:
        return text
    cleaned = text.strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = cleaned.replace(" ,", ",").replace(" .", ".").replace(" ?", "?").replace(" !", "!")
    for pattern, replacement in _TRANSCRIPT_FIXES:
        cleaned = re.sub(pattern, replacement, cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


class WhisperSTT:
    def __init__(self, config: SttConfig | None = None) -> None:
        self.config = config or SttConfig()
        self._model = None
        self._load_lock = threading.Lock()

    def load(self) -> None:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise RuntimeError("faster-whisper is not installed. Run: pip install faster-whisper") from exc
        with self._load_lock:
            if self._model is None:
                logger.info("Loading Whisper '%s' (%s, %s)...", self.config.model, self.config.device, self.config.compute)
                started = time.monotonic()
                self._model = WhisperModel(
                    self.config.model,
                    device=self.config.device,
                    compute_type=self.config.compute,
                )
                logger.info("Whisper ready in %.1fs", time.monotonic() - started)

    @property
    def ready(self) -> bool:
        return self._model is not None

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> Transcription:
        self.load()
        started = time.monotonic()
        if audio is None or len(audio) == 0 or float(np.abs(audio).max()) < 80.0:
            return Transcription(
                text="",
                confidence=0.0,
                language=str(language or self.config.language or ""),
                duration_seconds=len(audio) / 16000.0 if audio is not None else 0.0,
                processing_seconds=0.0,
            )
        samples = np.ascontiguousarray(audio.astype(np.float32) / 32768.0)
        prompt = self.config.initial_prompt or TANGLISH_HINT
        kwargs = dict(
            beam_size=self.config.beam_size,
            initial_prompt=prompt,
            without_timestamps=True,
            vad_filter=False,
            condition_on_previous_text=False,
        )
        chosen_language = language or self.config.language or None
        if chosen_language:
            kwargs["language"] = chosen_language
        segments, info = self._model.transcribe(samples, **kwargs)
        texts: list[str] = []
        logprobs: list[float] = []
        for segment in segments:
            seg_text = segment.text.strip()
            if seg_text and seg_text.lower() not in _PROMPT_HALLUCINATIONS:
                texts.append(seg_text)
                if segment.avg_logprob is not None:
                    logprobs.append(segment.avg_logprob)
        text = normalize_tanglish(" ".join(texts))
        if text.lower() in _PROMPT_HALLUCINATIONS:
            text = ""
        if logprobs and text:
            avg = sum(logprobs) / len(logprobs)
            confidence = float(min(1.0, max(0.0, np.exp(avg))))
        else:
            confidence = 0.0
        return Transcription(
            text=text,
            confidence=confidence,
            language=str(getattr(info, "language", chosen_language or "")),
            duration_seconds=len(samples) / 16000.0,
            processing_seconds=time.monotonic() - started,
        )
