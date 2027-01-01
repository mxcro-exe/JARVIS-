"""Voice session: wake-word / always-listening / push-to-talk modes with barge-in.

Threading model: one worker thread owns the mic stream and the event loop
(listen -> transcribe -> handle -> speak). TTS engines are non-blocking and can
be purged instantly, which is what makes interruption possible.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable

import numpy as np

from .stt import WhisperSTT, SttConfig
from .tts import TTSRouter, TtsConfig
from .vad import FRAME_SAMPLES, UtteranceStream, VadConfig
from .wake import WakeWordDetector, WakeWordConfig

logger = logging.getLogger("jarvis.audio.pipeline")

BLOCK_MS = 80
BLOCK_SAMPLES = int(16000 * BLOCK_MS / 1000)
WAKE_FRAME = 1280
YES_WORDS = {"yes", "yeah", "yep", "haan", "sari", "seri", "aama", "amaam", "correct", "right", "mattum", "maatram", "aprom"}


class VoiceMode(str, Enum):
    WAKE = "wake"
    ALWAYS = "always"
    PTT = "ptt"


class VoiceState(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    AWAITING_COMMAND = "awaiting_command"
    TRANSCRIBING = "transcribing"
    THINKING = "thinking"
    SPEAKING = "speaking"
    CONFIRMING = "confirming"


@dataclass
class VoiceConfig:
    mode: str = "wake"
    sample_rate: int = 16000
    input_device: int | str | None = None
    listen_timeout_seconds: int = 8
    no_wake_replies_seconds: int = 6
    barge_in_with_wake_word: bool = True


class VoiceSession:
    def __init__(
        self,
        app,
        on_event: Callable[[dict], None] | None = None,
    ) -> None:
        self.app = app
        self.config = app.config
        self.on_event = on_event or (lambda _e: None)
        voice_cfg = self.config.get("voice") or {}
        self.voice_config = VoiceConfig(
            mode=str(voice_cfg.get("mode", "wake")),
            sample_rate=int(voice_cfg.get("sample_rate", 16000)),
            input_device=voice_cfg.get("input_device"),
            listen_timeout_seconds=int(voice_cfg.get("listen_timeout_seconds", 8)),
            no_wake_replies_seconds=int(voice_cfg.get("no_wake_replies_seconds", 6)),
            barge_in_with_wake_word=bool(voice_cfg.get("barge_in_with_wake_word", True)),
        )
        vad_cfg = VadConfig(
            engine=str((voice_cfg.get("vad") or {}).get("engine", "auto")),
            silence_timeout_ms=int((voice_cfg.get("vad") or {}).get("silence_timeout_ms", 700)),
            min_speech_ms=int((voice_cfg.get("vad") or {}).get("min_speech_ms", 250)),
            max_utterance_seconds=int((voice_cfg.get("vad") or {}).get("max_utterance_seconds", 15)),
            energy_threshold=int((voice_cfg.get("vad") or {}).get("energy_threshold", 300)),
        )
        self.vad_config = vad_cfg
        wake_cfg = voice_cfg.get("wake") or {}
        self.wake_detector = WakeWordDetector(WakeWordConfig(
            model=str(wake_cfg.get("word", "hey_jarvis")),
            threshold=float(wake_cfg.get("threshold", 0.5)),
            refractory_seconds=float(wake_cfg.get("refractory_seconds", 2.0)),
        ))
        stt_cfg = voice_cfg.get("stt") or {}
        self.stt = WhisperSTT(SttConfig(
            model=str(stt_cfg.get("model", "small")),
            compute=str(stt_cfg.get("compute", "int8")),
            device=str(stt_cfg.get("device", "cpu")),
            language=str(stt_cfg.get("language", "")),
            beam_size=int(stt_cfg.get("beam_size", 1)),
            initial_prompt=str(stt_cfg.get("initial_prompt", "")),
            confidence_threshold=float(stt_cfg.get("confidence_threshold", 0.55)),
            confirm_low_confidence=bool(stt_cfg.get("confirm_low_confidence", True)),
        ))
        tts_cfg = voice_cfg.get("tts") or {}
        self.tts = TTSRouter(TtsConfig.from_dict(tts_cfg))
        self.utterance_stream = UtteranceStream(vad_cfg)
        self._frames: queue.Queue = queue.Queue()
        self._stream = None
        self._worker: threading.Thread | None = None
        self._running = threading.Event()
        self._state = VoiceState.IDLE
        self._mode = VoiceMode(self.voice_config.mode)
        self._awaiting_command = False
        self._awaiting_since = 0.0
        self._barge_in_event = threading.Event()
        self._pending_confirmation: tuple[str, float] | None = None
        self._device_index = None
        self._wake_buffer: list[np.ndarray] = []
        self.mic_level = 0.0

    # ---- lifecycle -----------------------------------------------------

    def preload(self) -> None:
        """Load wake + STT + TTS models (downloads once, then cached)."""
        logger.info("Preloading voice models...")
        self.wake_detector.load()
        self.stt.load()
        try:
            self.tts.ensure_engine("en")
            logger.info("TTS engine: %s", self.tts.engine_name)
        except Exception as exc:
            logger.warning("TTS engine unavailable: %s", exc)

    def start(self, mode: str | None = None) -> None:
        if self._running.is_set():
            return
        if mode:
            self._mode = VoiceMode(mode)
        self.preload()
        device_index = self._resolve_device()
        self._running.set()
        self._worker = threading.Thread(target=self._worker_loop, name="jarvis-voice", daemon=True)
        self._worker.start()
        self._set_state(VoiceState.LISTENING if self._mode != VoiceMode.PTT else VoiceState.IDLE)
        logger.info("Voice session started (mode=%s)", self._mode.value)

    def stop(self) -> None:
        if not self._running.is_set():
            return
        self._running.clear()
        self._barge_in_event.set()
        self.tts.stop()
        stream = self._stream
        self._stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                logger.debug("Mic stream close failed", exc_info=True)
        worker = self._worker
        if worker and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=3.0)
        self._set_state(VoiceState.IDLE)
        logger.info("Voice session stopped")

    @property
    def running(self) -> bool:
        return self._running.is_set()

    @property
    def mode(self) -> VoiceMode:
        return self._mode

    def set_mode(self, mode: str) -> None:
        self._mode = VoiceMode(mode)
        if self.running:
            self._set_state(VoiceState.LISTENING if self._mode != VoiceMode.PTT else VoiceState.IDLE)

    # ---- push to talk --------------------------------------------------

    def push_to_talk_start(self) -> None:
        self._awaiting_command = True
        self._awaiting_since = time.monotonic()
        self._wake_buffer = []
        self.utterance_stream.segmenter.reset()
        self._set_state(VoiceState.LISTENING)

    def push_to_talk_stop(self) -> dict | None:
        audio = self.utterance_stream.segmenter.finish_now()
        self._awaiting_command = False
        if audio is None or len(audio) == 0:
            self._set_state(VoiceState.IDLE)
            return None
        return self._on_command_audio(audio)

    # ---- internals -----------------------------------------------------

    def _resolve_device(self):
        from .devices import resolve_input_device

        try:
            return resolve_input_device(self.voice_config.input_device, self.voice_config.sample_rate)
        except Exception as exc:
            logger.warning("Device selection failed (%s); using default mic", exc)
            return None

    def _audio_callback(self, indata, frames, time_info, status) -> None:
        if status:
            logger.debug("Mic status: %s", status)
        frame = np.frombuffer(bytes(indata), dtype=np.int16).copy()
        self.mic_level = float(np.abs(frame).max()) / 32768.0
        self._frames.put(frame)

    def _open_stream(self):
        import sounddevice as sd

        return sd.InputStream(
            samplerate=self.voice_config.sample_rate,
            channels=1,
            dtype="int16",
            blocksize=BLOCK_SAMPLES,
            device=self._device_index,
            callback=self._audio_callback,
        )

    def _worker_loop(self) -> None:
        from .devices import AudioDeviceError

        try:
            self._device_index = self._resolve_device()
            self._stream = self._open_stream()
            self._stream.start()
        except AudioDeviceError as exc:
            self._emit({"type": "error", "message": str(exc)})
            self._running.clear()
            return
        except Exception as exc:
            self._emit({"type": "error", "message": f"Microphone error: {exc}"})
            self._running.clear()
            return

        while self._running.is_set():
            try:
                frame = self._frames.get(timeout=0.5)
            except queue.Empty:
                self._check_no_command_timeout()
                continue
            self._process_frame(frame)

    def _process_frame(self, frame: np.ndarray) -> None:
        offset = 0
        while offset < len(frame):
            chunk = frame[offset:offset + FRAME_SAMPLES]
            if len(chunk) < FRAME_SAMPLES:
                break
            offset += FRAME_SAMPLES
            self._handle_chunk(chunk)

    def _handle_chunk(self, chunk: np.ndarray) -> None:
        if self._state == VoiceState.SPEAKING and self.voice_config.barge_in_with_wake_word:
            if self._wake_fired(chunk):
                self._barge_in()
            return

        if self._state == VoiceState.LISTENING and self._mode == VoiceMode.WAKE:
            if self._wake_fired(chunk):
                self._on_wake()
                return

        if self._awaiting_command or (self._state == VoiceState.LISTENING and self._mode == VoiceMode.ALWAYS):
            self.utterance_stream.push(chunk)
            utterance = self._pop_utterance()
            if utterance is not None:
                self._on_command_audio(utterance)

    def _wake_fired(self, chunk: np.ndarray) -> bool:
        """Buffer 30 ms chunks into the 80 ms frames openWakeWord expects."""
        self._wake_buffer.append(chunk)
        buffered = np.concatenate(self._wake_buffer) if self._wake_buffer else np.zeros(0, dtype=np.int16)
        while len(buffered) >= WAKE_FRAME:
            wake_frame = buffered[:WAKE_FRAME]
            buffered = buffered[WAKE_FRAME:]
            try:
                fired, _score = self.wake_detector.check(wake_frame)
            except Exception:
                return False
            if fired:
                self._wake_buffer = [buffered] if len(buffered) else []
                return True
        self._wake_buffer = [buffered] if len(buffered) else []
        return False

    def _on_wake(self) -> None:
        self._awaiting_command = True
        self._awaiting_since = time.monotonic()
        self._wake_buffer = []
        self.utterance_stream.segmenter.reset()
        reply = self._pick_wake_reply()
        self._emit({"type": "wake", "reply": reply})
        self._set_state(VoiceState.AWAITING_COMMAND)
        self._speak(reply)

    def _on_command_audio(self, audio: np.ndarray) -> None:
        self._awaiting_command = False
        self._set_state(VoiceState.TRANSCRIBING)
        text, confidence, language = self._transcribe(audio)
        self._emit({"type": "heard", "text": text, "confidence": confidence, "language": language})
        if not text:
            self._set_state(VoiceState.LISTENING)
            return {"text": "", "confirmed": False}

        if self._pending_confirmation is not None:
            original, _ = self._pending_confirmation
            if _is_yes(text):
                self._pending_confirmation = None
                self._dispatch(original)
                return {"text": original, "confirmed": True}
            self._pending_confirmation = None
            self._emit({"type": "confirm_denied", "text": text})
            self._set_state(VoiceState.LISTENING)
            return {"text": text, "confirmed": False}

        if confidence < self.stt.config.confidence_threshold and self.stt.config.confirm_low_confidence:
            self._pending_confirmation = (text, confidence)
            question = (
                f"Naan correct-ah kekkala. Idha dhaan sonnen: '{text}'. "
                "Sollunga 'sari' - naan adha continue pannren, 'illa' naan viduven."
            )
            self._emit({"type": "confirm", "text": question})
            self._set_state(VoiceState.CONFIRMING)
            self._speak(question)
            self._awaiting_command = True
            self._awaiting_since = time.monotonic()
            return {"text": text, "confirmed": False}

        self._dispatch(text)
        return {"text": text, "confirmed": False}

    def _dispatch(self, text: str) -> None:
        self._set_state(VoiceState.THINKING)
        self._emit({"type": "handle", "text": text})
        reply = ""
        spoken_sentences: list[str] = []
        handler = getattr(self.app, "handle_voice_text", None)
        stream_handler = getattr(self.app, "handle_voice_text_stream", None)

        try:
            if callable(stream_handler):
                def _on_sentence(sentence: str) -> None:
                    if sentence and not self._barge_in_event.is_set():
                        spoken_sentences.append(sentence)
                        self._speak(sentence, language=_detect_language(sentence))

                reply = stream_handler(text, _on_sentence) or ""
            elif callable(handler):
                reply = handler(text) or ""
            elif getattr(self.app, "agent", None) is not None:
                def _agent_event(ev: dict) -> None:
                    if ev.get("type") == "sentence":
                        sentence = (ev.get("content") or "").strip()
                        if sentence and not self._barge_in_event.is_set():
                            spoken_sentences.append(sentence)
                            self._speak(sentence, language=_detect_language(sentence))

                res = self.app.agent.handle(text, source="voice", on_event=_agent_event, stream=True)
                reply = res.text or ""
        except Exception as exc:
            logger.exception("Voice command dispatch failed")
            reply = f"Sorry boss, that failed: {exc}"
            self._emit({"type": "error", "message": str(exc)})

        self._emit({"type": "reply", "text": reply})
        if reply and not spoken_sentences:
            self._speak(reply, language=_detect_language(reply))
        self._set_state(VoiceState.LISTENING)

    def _barge_in(self) -> None:
        self._barge_in_event.set()
        self._barge_in_event.clear()
        self.tts.stop()
        self._emit({"type": "interrupted", "message": "stopped speaking"})
        self._on_wake()

    def _speak(self, text: str, language: str = "") -> None:
        if not text.strip():
            return
        prev_state = self._state
        self._set_state(VoiceState.SPEAKING)
        self.tts.speak(text, language=language)
        deadline = time.monotonic() + 120
        try:
            while time.monotonic() < deadline and self._running.is_set():
                if self._barge_in_event.is_set():
                    break
                if self.voice_config.barge_in_with_wake_word and self.wake_detector.ready:
                    try:
                        frame = self._frames.get(timeout=0.08)
                        for offset in range(0, len(frame) - FRAME_SAMPLES + 1, FRAME_SAMPLES):
                            if self._wake_fired(frame[offset:offset + FRAME_SAMPLES]):
                                self.tts.stop()
                                self._emit({"type": "interrupted", "message": "stopped speaking"})
                                self._awaiting_command = True
                                self._awaiting_since = time.monotonic()
                                self.utterance_stream.segmenter.reset()
                                prev_state = VoiceState.AWAITING_COMMAND
                                return
                    except queue.Empty:
                        pass
                if self.tts.wait(timeout=0.05):
                    break
        finally:
            self.tts.stop()
            if self._state == VoiceState.SPEAKING:
                self._set_state(prev_state)

    def _transcribe(self, audio: np.ndarray) -> tuple[str, float, str]:
        result = self.stt.transcribe(audio)
        return result.text, result.confidence, result.language

    def _pop_utterance(self):
        try:
            return self.utterance_stream.utterances.get_nowait()
        except queue.Empty:
            return None

    def _check_no_command_timeout(self) -> None:
        if self._awaiting_command and (time.monotonic() - self._awaiting_since) > self.voice_config.no_wake_replies_seconds:
            self._awaiting_command = False
            self._pending_confirmation = None
            self._set_state(VoiceState.LISTENING)

    def _pick_wake_reply(self) -> str:
        replies = self.config.get("voice.wake_replies") or self.config.get("assistant.wake_replies") or ["Yes boss"]
        index = int(time.monotonic() * 1000) % len(replies)
        return str(replies[index])

    def _set_state(self, state: VoiceState) -> None:
        if state == self._state:
            return
        self._state = state
        self._emit({"type": "state", "state": state.value})

    def _emit(self, event: dict) -> None:
        try:
            self.on_event(event)
        except Exception:
            logger.exception("Voice event listener failed")


def _is_yes(text: str) -> bool:
    lowered = (text or "").strip().lower().strip(".!?")
    if not lowered:
        return False
    return any(word in lowered.split() or lowered in YES_WORDS for word in YES_WORDS)


def _detect_language(text: str) -> str:
    """Script detection so Tamil-script replies can use an online Tamil voice.

    Romanised Tanglish stays on the English voice (a Tamil voice cannot read
    Latin letters, and we do not transliterate on the fly).
    """
    tamil_chars = sum(1 for ch in text or "" if "\u0B80" <= ch <= "\u0BFF")
    return "ta" if tamil_chars >= 3 else ""
