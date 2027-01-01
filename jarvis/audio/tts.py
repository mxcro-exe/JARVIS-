"""Text-to-speech: Piper (offline) -> Windows SAPI fallback, edge-tts for online Tamil."""
from __future__ import annotations

import logging
import os
import pathlib
import threading
import time
from dataclasses import dataclass

logger = logging.getLogger("jarvis.audio.tts")


class TTSError(RuntimeError):
    pass


@dataclass
class TtsConfig:
    engine: str = "auto"          # auto | piper | sapi | edge
    voice: str = "en_GB-alan-medium"
    english_voice: str = "en-GB-RyanNeural"
    tamil_voice: str = "ta-IN-ValluvarNeural"
    pitch: str = "-3Hz"
    natural_online: bool = True   # use crisp neural voices when online
    model_dir: str = "%APPDATA%/Jarvis/voices"
    speed: float = 1.0
    online_tamil: bool = True     # use edge-tts for Tamil replies when online
    volume: float = 1.0

    @classmethod
    def from_dict(cls, data: dict | None) -> "TtsConfig":
        data = data or {}
        valid = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in valid})


class BaseTtsEngine:
    name = "base"

    def __init__(self, config: TtsConfig) -> None:
        self.config = config

    def speak(self, text: str) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError

    def wait(self, timeout: float = 30.0) -> bool:
        return True


class SapiEngine(BaseTtsEngine):
    """Windows SAPI via win32com - always available on Windows, fully offline."""

    name = "sapi"

    def __init__(self, config: TtsConfig) -> None:
        super().__init__(config)
        self._com_init()
        try:
            import win32com.client

            self._voice = win32com.client.Dispatch("SAPI.SpVoice")
        except Exception as exc:
            raise TTSError(f"Windows SAPI unavailable: {exc}") from exc
        self._speaking = threading.Event()

    @staticmethod
    def _com_init() -> None:
        try:
            import pythoncom

            pythoncom.CoInitialize()
        except Exception:
            pass

    def speak(self, text: str) -> None:
        if not text.strip():
            return
        self._com_init()
        self._speaking.set()
        try:
            self._voice.Speak(text, 1)
        except Exception as exc:
            self._speaking.clear()
            raise TTSError(f"SAPI speak failed: {exc}") from exc
        thread = threading.Thread(target=self._await_done, daemon=True)
        thread.start()

    def _await_done(self) -> None:
        self._com_init()
        try:
            while True:
                result = self._voice.WaitUntilDone(500)
                if result:
                    break
        except Exception:
            time.sleep(0.1)
        finally:
            self._speaking.clear()

    def stop(self) -> None:
        self._com_init()
        try:
            self._voice.Speak("", 3)
        except Exception:
            logger.debug("SAPI purge failed", exc_info=True)
        self._speaking.clear()

    def wait(self, timeout: float = 30.0) -> bool:
        return self._speaking.wait(timeout)


class PiperEngine(BaseTtsEngine):
    """Offline neural TTS with a Piper ONNX voice; plays through winsound."""

    name = "piper"

    def __init__(self, config: TtsConfig) -> None:
        super().__init__(config)
        self._voice = None
        self._done_event = threading.Event()
        self._done_event.set()
        self._play_token = 0

    @property
    def model_dir(self) -> str:
        return os.path.expandvars(os.path.expanduser(self.config.model_dir))

    def _voice_code(self) -> str:
        voice = self.config.voice.strip()
        if not voice:
            raise TTSError("No Piper voice configured (voice.tts.voice)")
        return voice

    def _model_paths(self) -> tuple[str, str]:
        code = self._voice_code()
        onnx_path = os.path.join(self.model_dir, f"{code}.onnx")
        config_path = os.path.join(self.model_dir, f"{code}.onnx.json")
        return onnx_path, config_path

    def ensure_installed(self, download: bool = True) -> None:
        if self._voice is not None:
            return
        try:
            from piper import PiperVoice
        except ImportError as exc:
            raise TTSError("piper-tts is not installed. Run: pip install piper-tts") from exc
        onnx_path, config_path = self._model_paths()
        os.makedirs(self.model_dir, exist_ok=True)
        if not os.path.isfile(onnx_path) or not os.path.isfile(config_path):
            fallback_onnx = os.path.join(self.model_dir, "en_US-lessac-medium.onnx")
            fallback_cfg = os.path.join(self.model_dir, "en_US-lessac-medium.onnx.json")
            if not download:
                if os.path.isfile(fallback_onnx) and os.path.isfile(fallback_cfg):
                    onnx_path, config_path = fallback_onnx, fallback_cfg
                else:
                    raise TTSError(
                        f"Piper voice '{self._voice_code()}' is not downloaded yet. "
                        "Run: powershell -File setup_voice.ps1"
                    )
            else:
                try:
                    from piper.download_voices import download_voice

                    logger.info("Downloading Piper voice '%s' (one time)...", self._voice_code())
                    download_voice(self._voice_code(), pathlib.Path(self.model_dir))
                except Exception as exc:
                    if os.path.isfile(fallback_onnx) and os.path.isfile(fallback_cfg):
                        onnx_path, config_path = fallback_onnx, fallback_cfg
                    else:
                        raise TTSError(
                            f"Could not download Piper voice '{self._voice_code()}': {exc}. "
                            "Check your internet connection or pick another voice in config (voice.tts.voice)."
                        ) from exc
        try:
            self._voice = PiperVoice.load(onnx_path, config_path=config_path)
        except Exception as exc:
            raise TTSError(f"Piper voice '{self._voice_code()}' failed to load: {exc}") from exc

    def speak(self, text: str) -> None:
        if not text.strip():
            return
        import tempfile
        import wave
        import winsound

        from piper import SynthesisConfig

        self.ensure_installed()
        fd, wav_path = tempfile.mkstemp(suffix=".wav", prefix="jarvis-tts-")
        os.close(fd)
        self._temp_wav = wav_path
        length_scale = max(0.5, min(2.0, float(self.config.speed)))
        syn_config = SynthesisConfig(length_scale=length_scale, volume=max(0.0, min(1.0, float(self.config.volume))))
        with wave.open(wav_path, "wb") as wav_file:
            self._voice.synthesize_wav(text, wav_file, syn_config=syn_config)
        self._play_token += 1
        token = self._play_token
        self._done_event.clear()
        duration = self._wav_duration(wav_path)
        try:
            winsound.PlaySound(wav_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
        finally:
            self._cleanup_later(wav_path, delay=max(10.0, duration + 5.0))
        threading.Thread(target=self._mark_done_after, args=(duration, token), daemon=True).start()

    @staticmethod
    def _wav_duration(path: str) -> float:
        import wave

        try:
            with wave.open(path, "rb") as wf:
                return wf.getnframes() / float(max(1, wf.getframerate()))
        except Exception:
            return 1.0

    def _mark_done_after(self, duration: float, token: int) -> None:
        self._done_event.wait(timeout=max(0.1, duration + 0.15))
        if self._play_token == token:
            self._done_event.set()

    def _cleanup_later(self, path: str, delay: float = 30.0) -> None:
        def _remove() -> None:
            time.sleep(delay)
            try:
                os.remove(path)
            except OSError:
                pass

        threading.Thread(target=_remove, daemon=True).start()

    def stop(self) -> None:
        self._play_token += 1
        self._done_event.set()
        try:
            import winsound

            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            logger.debug("winsound purge failed", exc_info=True)

    def wait(self, timeout: float = 30.0) -> bool:
        return self._done_event.wait(timeout)


class EdgeEngine(BaseTtsEngine):
    """Online neural voice (edge-tts); used for Tamil when the PC is online."""

    name = "edge"

    def __init__(self, config: TtsConfig, voice: str | None = None) -> None:
        super().__init__(config)
        self.voice = voice or self._default_voice()
        self._process = None
        self._done_event = threading.Event()
        self._done_event.set()
        self._play_token = 0
        self._mp3_path: str | None = None

    @staticmethod
    def _default_voice() -> str:
        return "ta-IN-PallaviNeural"

    def online(self) -> bool:
        try:
            import socket

            with socket.create_connection(("www.microsoft.com", 443), timeout=1.5):
                return True
        except OSError:
            return False

    def speak(self, text: str) -> None:
        if not text.strip():
            return
        import tempfile

        import asyncio

        import edge_tts

        self.stop()
        fd, mp3_path = tempfile.mkstemp(suffix=".mp3", prefix="jarvis-edge-")
        os.close(fd)
        self._mp3_path = mp3_path

        async def _run() -> None:
            kw = {"rate": _rate(self.config.speed)}
            if self.config.pitch:
                kw["pitch"] = self.config.pitch
            communicate = edge_tts.Communicate(text, self.voice, **kw)
            await communicate.save(mp3_path)

        try:
            asyncio.run(_run())
        except Exception as exc:
            try:
                os.remove(mp3_path)
            except OSError:
                pass
            logger.warning("edge-tts failed (%s); caller should fall back", exc)
            raise TTSError(str(exc)) from exc

        if not self._play_pygame(mp3_path):
            self._play_async(mp3_path)

    def _play_pygame(self, path: str) -> bool:
        try:
            import pygame

            if not pygame.mixer.get_init():
                pygame.mixer.init()
            pygame.mixer.music.load(path)
            pygame.mixer.music.set_volume(max(0.0, min(1.0, float(self.config.volume))))
            self._play_token += 1
            token = self._play_token
            self._done_event.clear()
            pygame.mixer.music.play()

            def _watch() -> None:
                try:
                    while self._play_token == token and pygame.mixer.get_init() and pygame.mixer.music.get_busy():
                        time.sleep(0.05)
                except Exception:
                    pass
                finally:
                    try:
                        if pygame.mixer.get_init() and self._play_token == token:
                            pygame.mixer.music.unload()
                    except Exception:
                        pass
                    try:
                        if os.path.isfile(path):
                            os.remove(path)
                    except OSError:
                        pass
                    if self._play_token == token:
                        self._done_event.set()

            threading.Thread(target=_watch, name="jarvis-edge-play", daemon=True).start()
            return True
        except Exception as exc:
            logger.debug("pygame MP3 playback fallback (%s)", exc)
            return False

    def _play_async(self, path: str) -> None:
        from ..core.process import get_global_process_tracker

        escaped = path.replace("'", "''")
        ps = (
            "Add-Type -AssemblyName PresentationCore; "
            "$p = New-Object System.Windows.Media.MediaPlayer; "
            f"$p.Open([Uri]'{escaped}'); "
            "$p.Play(); "
            "Start-Sleep -Milliseconds 250; "
            "while ($p.NaturalDuration.HasTimeSpan -eq $false) { Start-Sleep -Milliseconds 50 }; "
            "$ms = [int]$p.NaturalDuration.TimeSpan.TotalMilliseconds; "
            "Start-Sleep -Milliseconds ([Math]::Max(200, $ms + 150)); "
            "$p.Close(); "
            f"Remove-Item -LiteralPath '{escaped}' -ErrorAction SilentlyContinue"
        )
        try:
            self._process = get_global_process_tracker().popen_hidden(
                ["powershell", "-NoProfile", "-Command", ps],
                label="edge-tts-player",
                hide_window=True,
                sw_hide=True,
                capture_output=False,
            )
        except Exception as exc:
            logger.warning("Could not play edge-tts audio: %s", exc)

    def wait(self, timeout: float = 30.0) -> bool:
        proc = self._process
        if proc is not None:
            try:
                proc.wait(timeout=timeout)
                return True
            except Exception:
                return False
        return self._done_event.wait(timeout)

    def stop(self) -> None:
        self._play_token += 1
        self._done_event.set()
        try:
            import pygame

            if pygame.mixer.get_init():
                pygame.mixer.music.stop()
                pygame.mixer.music.unload()
        except Exception:
            pass
        process = self._process
        if process and process.pid:
            from ..core.process import get_global_process_tracker

            get_global_process_tracker().terminate_pid(process.pid, timeout=1.0)
        self._process = None
        if self._mp3_path:
            try:
                if os.path.isfile(self._mp3_path):
                    os.remove(self._mp3_path)
            except OSError:
                pass
            self._mp3_path = None


def _rate(speed: float) -> str:
    percent = int(round((float(speed) - 1.0) * 100))
    return f"{percent:+d}%"


class TTSRouter:
    """Picks an engine, speaks asynchronously, and can be purged for barge-in."""

    def __init__(self, config: TtsConfig | None = None, online: bool | None = None) -> None:
        self.config = config or TtsConfig()
        self.online = online
        self._engine: BaseTtsEngine | None = None
        self._fallback_used: str | None = None
        self._online_cache: tuple[float, bool] | None = None

    @property
    def engine_name(self) -> str:
        return self._engine.name if self._engine else "none"

    def _is_online(self) -> bool:
        if self.online is not None:
            return self.online
        now = time.monotonic()
        if self._online_cache and (now - self._online_cache[0]) < 30.0:
            return self._online_cache[1]
        ok = EdgeEngine(self.config).online()
        self._online_cache = (now, ok)
        return ok

    def _edge_voice_for(self, language: str = "") -> str:
        lang = (language or "").lower()
        if lang.startswith("ta"):
            return self.config.tamil_voice or "ta-IN-ValluvarNeural"
        return self.config.english_voice or "en-GB-RyanNeural"

    def ensure_engine(self, language: str = "") -> BaseTtsEngine:
        preferred = (self.config.engine or "auto").lower()
        if preferred == "edge" or (preferred == "auto" and self._prefers_edge(language)):
            try:
                voice_name = self._edge_voice_for(language)
                if not isinstance(self._engine, EdgeEngine):
                    self._engine = EdgeEngine(self.config, voice=voice_name)
                else:
                    self._engine.voice = voice_name
                return self._engine
            except TTSError:
                logger.info("edge-tts unavailable; falling back")
        if preferred in ("auto", "piper") and not (preferred == "auto" and self._prefers_edge(language)):
            try:
                if not isinstance(self._engine, PiperEngine):
                    self._engine = PiperEngine(self.config)
                self._engine.ensure_installed()
                return self._engine
            except TTSError as exc:
                logger.info("Piper unavailable (%s); falling back to SAPI", exc)
                self._fallback_used = str(exc)
        if self._engine is None or preferred == "sapi" or isinstance(self._engine, EdgeEngine):
            self._engine = SapiEngine(self.config)
        return self._engine

    def _prefers_edge(self, language: str) -> bool:
        if (self.config.engine or "auto").lower() == "edge":
            return True
        lang = (language or "").lower()
        if lang.startswith("ta"):
            if not self.config.online_tamil:
                return False
            return self._is_online()
        if getattr(self.config, "natural_online", True):
            return self._is_online()
        return False

    def speak(self, text: str, language: str = "") -> None:
        if not text.strip():
            return
        try:
            engine = self.ensure_engine(language)
        except TTSError as exc:
            logger.warning("TTS unavailable: %s", exc)
            return
        try:
            engine.speak(text)
        except Exception as exc:
            if engine.name == "sapi":
                if isinstance(exc, TTSError):
                    raise
                raise TTSError(str(exc)) from exc
            logger.info("Engine %s failed at speak() (%s); falling back to SAPI", engine.name, exc)
            self._engine = SapiEngine(self.config)
            self._engine.speak(text)

    def stop(self) -> None:
        if self._engine:
            self._engine.stop()

    def wait(self, timeout: float = 30.0) -> bool:
        if self._engine:
            return self._engine.wait(timeout)
        return True
