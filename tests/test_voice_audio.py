import numpy as np
import pytest

from jarvis.audio.stt import Transcription, WhisperSTT, normalize_tanglish, SttConfig
from jarvis.audio.vad import EnergyVad, SpeechSegmenter, UtteranceStream, VadConfig
from jarvis.audio.wake import WakeWordDetector


def _frames(magnitude, count=1, samples=480):
    rng = np.random.default_rng(7)
    return [(rng.normal(0, magnitude, samples)).astype(np.int16) for _ in range(count)]


def test_energy_vad_detects_speech_and_silence():
    vad = EnergyVad(VadConfig(energy_threshold=200))
    assert not vad.is_speech(np.zeros(480, dtype=np.int16))
    loud = (np.random.default_rng(1).normal(0, 4000, 480)).astype(np.int16)
    assert vad.is_speech(loud)


def test_segmenter_collects_utterance_with_trailing_silence():
    segmenter = SpeechSegmenter(VadConfig(engine="energy", energy_threshold=200, silence_timeout_ms=300, min_speech_ms=100))
    assert segmenter.backend_name == "EnergyVad"
    utterance = None
    loud = (np.random.default_rng(2).normal(0, 4000, 480)).astype(np.int16)
    for _ in range(8):
        result = segmenter.feed(loud)
        if result is not None:
            utterance = result
    assert utterance is None or len(utterance) > 0
    silence = np.zeros(480, dtype=np.int16)
    for _ in range(12):
        result = segmenter.feed(silence)
        if result is not None:
            utterance = result
    assert utterance is not None
    assert len(utterance) > 480


def test_segmenter_rejects_short_noises():
    segmenter = SpeechSegmenter(VadConfig(engine="energy", energy_threshold=200, silence_timeout_ms=200, min_speech_ms=300))
    click = (np.random.default_rng(3).normal(0, 5000, 480)).astype(np.int16)
    segmenter.feed(click)
    for _ in range(20):
        result = segmenter.feed(np.zeros(480, dtype=np.int16))
    assert result is None


def test_utterance_stream_end_to_end():
    stream = UtteranceStream(VadConfig(engine="energy", energy_threshold=200))
    loud = (np.random.default_rng(4).normal(0, 4000, 4800)).astype(np.int16)
    stream.push(loud)
    assert stream.drain() == []
    stream.push(np.zeros(480 * 30, dtype=np.int16))
    utterances = stream.drain()
    assert len(utterances) >= 1


@pytest.mark.parametrize("raw,expected", [
    ("Volume 40  pannu", "Volume 40 pannu"),
    ("brightness kammi pannu", "brightness kammi pannu"),
    ("epdi irukku ?", "epdi irukku?"),
    ("sollu da", "sollu da"),
    ("nalla  irukku", "nalla irukku"),
])
def test_normalize_tanglish(raw, expected):
    assert normalize_tanglish(raw) == expected


def test_transcription_confidence_flags():
    assert Transcription("hi", 0.9, "en", 1.0, 0.5).low_confidence is False
    assert Transcription("hi", 0.3, "en", 1.0, 0.5).low_confidence is True


def test_whisper_stt_config_parses(app):
    stt = WhisperSTT(SttConfig.from_dict(dict(app.config.get("voice.stt"))))
    assert stt.config.model == "small"
    assert stt.config.compute == "int8"
    assert stt.ready is False


def test_wake_detector_requires_models(app):
    detector = WakeWordDetector()
    assert detector.ready is False
    with pytest.raises(Exception):
        detector.score(np.zeros(1280, dtype=np.int16))


def test_tts_engines_defaults_and_wait():
    from jarvis.audio.tts import EdgeEngine, PiperEngine, TtsConfig

    cfg = TtsConfig()
    edge = EdgeEngine(cfg)
    assert edge.voice == "ta-IN-PallaviNeural"
    assert edge.wait(timeout=0.05) is True
    piper = PiperEngine(cfg)
    assert piper.wait(timeout=0.05) is True


def test_silero_vad_loads_and_scores_frame():
    seg = SpeechSegmenter(VadConfig(engine="silero"))
    assert seg.backend_name == "SileroVad"
    assert seg.feed(np.zeros(480, dtype=np.int16)) is None
