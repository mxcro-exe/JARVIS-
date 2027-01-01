import numpy as np
import pytest

from jarvis.audio.pipeline import VoiceMode, VoiceSession, VoiceState, _detect_language, _is_yes
from jarvis.audio.stt import SttConfig, Transcription
from jarvis.audio.vad import UtteranceStream, VadConfig


class FakeStt:
    ready = True
    text = "set volume 40"
    confidence = 0.9
    language = "en"
    config = SttConfig()

    def load(self):
        return None

    def transcribe(self, audio):
        return Transcription(self.text, self.confidence, self.language, len(audio) / 16000, 0.05)


class FakeTts:
    engine_name = "fake"
    spoken = []

    def speak(self, text, language=""):
        self.spoken.append((text, language))

    def stop(self):
        return None

    def wait(self, timeout=10.0):
        return True


class FakeWake:
    ready = True

    def __init__(self):
        self.fired = False

    def load(self):
        return None

    def check(self, frame):
        if not self.fired:
            self.fired = True
            return True, 0.95
        return False, 0.01


def make_session(app):
    session = VoiceSession(app)
    events = []
    original = session._emit

    def emit(event):
        events.append(event)

    session._emit = emit
    session.stt = FakeStt()
    session.tts = FakeTts()
    session.wake_detector = FakeWake()
    session._state = VoiceState.LISTENING
    session._mode = VoiceMode.WAKE
    session.utterance_stream = UtteranceStream(VadConfig(engine="energy", energy_threshold=200, silence_timeout_ms=700, min_speech_ms=250))
    return session, events


def _loud(n=480, magnitude=4000):
    return (np.random.default_rng(11).normal(0, magnitude, n)).astype(np.int16)


def test_wake_then_command_dispatches(app):
    app.handle_voice_text = lambda text: f"done: {text}"
    session, events = make_session(app)
    session._handle_chunk(_loud(1440))
    assert any(e["type"] == "wake" for e in events)
    assert session._awaiting_command is True
    for _ in range(10):
        session._handle_chunk(_loud(480))
    for _ in range(40):
        session._handle_chunk(np.zeros(480, dtype=np.int16))
    heard = [e for e in events if e["type"] == "heard"]
    assert heard and heard[0]["text"] == "set volume 40"
    handled = [e for e in events if e["type"] == "handle"]
    assert handled and handled[0]["text"] == "set volume 40"
    replies = [e for e in events if e["type"] == "reply"]
    assert replies and replies[0]["text"] == "done: set volume 40"
    assert session.tts.spoken and session.tts.spoken[-1][0] == "done: set volume 40"


def test_low_confidence_asks_confirmation_then_yes_runs_without_calling_stt_again(app):
    app.handle_voice_text = lambda text: f"ran {text}"
    session, events = make_session(app)
    session.stt.confidence = 0.2
    session._handle_chunk(_loud(1440))
    for _ in range(20):
        session._handle_chunk(_loud())
    for _ in range(40):
        session._handle_chunk(np.zeros(480, dtype=np.int16))
    confirms = [e for e in events if e["type"] == "confirm"]
    assert confirms
    session.stt.text = "sari"
    assert session._pending_confirmation is not None
    for _ in range(10):
        session._handle_chunk(_loud())
    for _ in range(40):
        session._handle_chunk(np.zeros(480, dtype=np.int16))
    handled = [e for e in events if e["type"] == "handle"]
    assert handled and handled[0]["text"] == "set volume 40"


def test_push_to_talk_flow(app):
    app.handle_voice_text = lambda text: "ptt ok"
    session, events = make_session(app)
    session._mode = VoiceMode.PTT
    session.push_to_talk_start()
    for _ in range(10):
        session._handle_chunk(_loud())
    result = session.push_to_talk_stop()
    assert result and result["text"] == "set volume 40"
    assert any(e["type"] == "reply" for e in events)


def test_detect_language():
    assert _detect_language("வணக்கம் boss") == "ta"
    assert _detect_language("hello boss") == ""
    assert _detect_language("vanakkam boss epdi irukku") == ""


@pytest.mark.parametrize("text,expected", [
    ("sari", True),
    ("yes", True),
    ("correct", True),
    ("illa", False),
    ("no", False),
    ("", False),
])
def test_is_yes(text, expected):
    assert _is_yes(text) is expected


def test_streaming_sentence_tts_dispatch(app):
    spoken_chunks = []

    class RecordTts(FakeTts):
        def speak(self, text, language=""):
            spoken_chunks.append(text)

    def stream_handler(text, on_sentence):
        on_sentence("First sentence.")
        on_sentence("Second sentence.")
        return "First sentence. Second sentence."

    app.handle_voice_text_stream = stream_handler
    session, _ = make_session(app)
    session.tts = RecordTts()
    session._dispatch("hello jarvis")
    assert spoken_chunks == ["First sentence.", "Second sentence."]
