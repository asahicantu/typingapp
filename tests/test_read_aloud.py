import asyncio
import time
from pathlib import Path
from unittest.mock import patch
from textual.app import App
from textual.widgets import Static

from typingapp.config import AppConfig
from typingapp.data.storage import Storage
from typingapp.engine.adaptive import AdaptiveEngine
from typingapp.engine.lesson import LessonEngine
from typingapp.engine.sound import SoundPlayer
from typingapp.engine import tts
from typingapp.screens.lesson import LessonScreen

APP_TCSS_PATH = str(Path(__file__).resolve().parent.parent / "typingapp" / "app.tcss")
TEXT = "One two. Three four. Five six. Seven eight."


class FakeSpeaker:
    """Records what the lesson asks the voice to do."""
    available = True
    status = ""

    def __init__(self):
        self.said, self.prepared, self.language, self.voice = [], [], None, None
        self.allowed = 0
        self.paused = False

    def set_language(self, language, voice=""):
        self.language, self.voice = language, voice

    def speak(self, text, wpm, words=None):
        self.said.append(text)
        self.allowed = words

    def allow(self, words):
        self.allowed = words

    def prepare(self, texts, wpm):
        self.prepared.extend(texts)

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    def stop(self):
        pass


def _make_app(storage, cfg, screen):
    class TestApp(App):
        CSS_PATH = APP_TCSS_PATH

        def __init__(self):
            super().__init__()
            self.config = cfg
            self.storage = storage
            self.lesson_engine = LessonEngine()
            self.adaptive = AdaptiveEngine(current_level=2)
            self.sound = SoundPlayer()
            self.voice = FakeSpeaker()

        def on_mount(self):
            self.push_screen(screen)

    return TestApp()


def _run(tmp_path, cfg, script, screen=None):
    storage = Storage(tmp_path / "t.db")
    app = _make_app(storage, cfg, screen or LessonScreen(custom_text=TEXT))

    async def run():
        with patch("typingapp.screens.lesson.VOICE_START_DELAY_SECONDS", 0.01):
            async with app.run_test() as pilot:
                await pilot.pause()
                await script(app, pilot)

    asyncio.run(run())
    storage.close()
    return app


def _cfg(**kw):
    kw.setdefault("voice_pace", "speech")
    return AppConfig(content_type="custom", key_sounds=False, read_aloud=True, language="es", **kw)


async def _wait(pilot, seconds=0.4):
    await asyncio.sleep(seconds)
    await pilot.pause()


def test_voice_says_the_word_you_are_on_and_waits_for_you(tmp_path):
    async def script(app, pilot):
        await _wait(pilot)
        assert app.voice.said == ["One two."] and app.voice.language == "es"
        assert app.voice.allowed == 1                              # "One": the word you're about to type
        assert app.voice.prepared[:2] == ["Three four.", "Five six."]   # synthesised in advance
        await _wait(pilot)
        assert app.voice.allowed == 1                              # you haven't typed: it holds
        await pilot.press(*"One ")
        assert app.voice.allowed == 2                              # the space released "two." at once
        await pilot.press(*"two. ")
        assert app.voice.said == ["One two.", "Three four."]       # new sentence the moment you start it
        assert app.voice.allowed == 1

    _run(tmp_path, _cfg(voice_pace="match"), script)


def test_pace_setting_is_how_far_ahead_the_voice_may_speak(tmp_path):
    async def script(app, pilot):
        await _wait(pilot)
        assert app.voice.allowed == 3                              # the word you're on + 2

    _run(tmp_path, _cfg(voice_pace="25"), script)


def test_speech_pace_lets_the_whole_sentence_through(tmp_path):
    async def script(app, pilot):
        await _wait(pilot)
        assert app.voice.allowed is None

    _run(tmp_path, _cfg(voice_pace="speech"), script)


def test_voice_skips_sentences_already_typed(tmp_path):
    async def script(app, pilot):
        await _wait(pilot)
        app.screen._scorer.position = TEXT.index("Five")      # the typist jumps ahead of the voice
        await _wait(pilot)
        assert app.voice.said == ["One two.", "Five six."]

    _run(tmp_path, _cfg(), script)


def test_escape_pauses_and_resumes_the_voice(tmp_path):
    async def script(app, pilot):
        await _wait(pilot)
        await pilot.press("escape")
        assert app.voice.paused
        await pilot.press("escape")
        assert not app.voice.paused

    _run(tmp_path, _cfg(), script)


def test_voice_is_silent_when_read_aloud_is_off(tmp_path):
    async def script(app, pilot):
        await asyncio.sleep(0.5)
        await pilot.pause()
        assert app.voice.said == []

    _run(tmp_path, AppConfig(content_type="custom", key_sounds=False), script)


def test_ctrl_t_toggles_read_aloud(tmp_path):
    async def script(app, pilot):
        await pilot.press("ctrl+t")
        assert app.config.read_aloud is True
        await asyncio.sleep(0.4)
        await pilot.pause()
        assert app.voice.said
        await pilot.press("ctrl+t")
        assert app.config.read_aloud is False

    _run(tmp_path, AppConfig(content_type="custom", key_sounds=False, voice_pace="speech"), script)


def _session_line(tmp_path, cfg, screen, setup=None):
    out = {}

    async def script(app, pilot):
        out["text"] = str(app.screen.query_one("#session-label", Static).render())

    storage = Storage(tmp_path / "s.db")
    if setup:
        setup(storage)
    app = _make_app(storage, cfg, screen)

    async def run():
        async with app.run_test() as pilot:
            await pilot.pause()
            await script(app, pilot)

    asyncio.run(run())
    storage.close()
    return out["text"]


def test_session_line_names_the_source_and_title_of_a_book(tmp_path):
    def setup(storage):
        storage.upsert_book(book_id="wikipedia:en:1", source="wikipedia", title="Touch [typing]",
                            author="Wikipedia (en)", language="en", full_text="word " * 300,
                            cached_at="2026-12-17T10:00:00")
    cfg = AppConfig(content_type="literature", selected_book_id="wikipedia:en:1", key_sounds=False)
    assert "Wikipedia · Touch [typing]" in _session_line(tmp_path, cfg, LessonScreen(), setup)


def test_session_line_describes_a_normal_session(tmp_path):
    cfg = AppConfig(content_type="words", key_sounds=False, language="no")
    assert "words · Norwegian · level 2" in _session_line(tmp_path, cfg, LessonScreen())


def test_pacing_math():
    assert tts.target_wpm("match", 40) == 40
    assert tts.target_wpm("25", 40) == 50
    assert tts.target_wpm("speech", 40) == tts.SPEECH_WPM
    assert tts.target_wpm("match", 0) == tts.MIN_WPM
    assert tts.speed_factor(150) == 1.0 and tts.speed_factor(20) == tts.SLOWEST and tts.speed_factor(900) == tts.FASTEST
    assert tts.windows_rate(150) == 0 and tts.windows_rate(900) == 7
    assert tts._scale(150) == 1.0
    assert [tts.lead_words(p) for p in ("match", "10", "25", "speech")] == [0, 1, 2, None]


def test_word_ends_land_in_the_gaps_between_words():
    import numpy
    rate = 1000                                            # 10-sample frames
    sound, gap = numpy.full(100, 5000, numpy.int16), numpy.zeros(30, numpy.int16)
    # silence, "ab" (100), gap, "abcd" (100: spoken fast), gap, "ab" (100), silence
    audio = numpy.concatenate([gap, sound, gap, sound, gap, sound, gap])
    ends = tts.word_ends("ab abcd ab", "ab abcd ab", audio, rate)
    assert 130 <= ends[0] <= 160 and 260 <= ends[1] <= 290 and ends[2] == len(audio)
    assert tts.word_ends("one two", "x", audio, rate)[-1] == len(audio)   # counts differ: still one per word


def test_speech_chunks_are_sentences_or_short_phrases():
    text = "Hi there. Ok? \"Yes!\" she said\nnext line " + " ".join(f"w{i}" for i in range(15))
    chunks = [text[a:b] for a, b in tts.speech_chunks(text)]
    assert chunks[:4] == ["Hi there.", "Ok?", '"Yes!"', "she said"]
    assert chunks[4].startswith("next line w0") and len(chunks[4].split()) == tts.CHUNK_MAX_WORDS
    assert chunks[5] == "w10 w11 w12 w13 w14"
    assert tts.speech_chunks("   ") == []


def test_piper_speaker_downloads_once_caches_and_pauses_mid_sentence(tmp_path, monkeypatch):
    # no network or audio device: fake the download, the voice model and the audio stream
    import sys, types
    import numpy
    downloads, synthesised, streams = [], [], []

    class FakeVoice:
        def synthesize(self, text, config=None):
            synthesised.append(text)
            yield types.SimpleNamespace(audio_int16_bytes=numpy.arange(10, dtype=numpy.int16).tobytes(),
                                        sample_rate=22050, phonemes=list("ola amigo"))

    def fake_download(name, folder):
        downloads.append(name)
        assert speaker.status.startswith("downloading voice es_ES-davefx-medium")
        (folder / f"{name}.onnx").write_bytes(b"model")
        return name

    class FakeStream:
        def __init__(self, samplerate, channels, dtype, callback):
            self.callback = callback
            streams.append(self)

        def start(self): pass
        def close(self): pass

    monkeypatch.setitem(sys.modules, "piper_tts", types.SimpleNamespace(
        PiperVoice=types.SimpleNamespace(load=lambda path: FakeVoice()), SynthesisConfig=lambda **kw: kw))
    monkeypatch.setitem(sys.modules, "piper_tts.download_voices", types.SimpleNamespace(download_voice=fake_download))
    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(OutputStream=FakeStream))

    speaker = tts.PiperSpeaker(voice_dir=tmp_path)
    assert speaker.available
    speaker.set_language("es")
    speaker.prepare(["hola amigo."], 60)
    speaker.speak("hola amigo.", 60, words=None)
    for _ in range(100):
        if streams:
            break
        time.sleep(0.02)
    assert downloads == ["es_ES-davefx-medium"] and speaker.status == ""
    assert synthesised.count("hola amigo.") == 1              # prepared once, then played from the cache

    out = numpy.zeros((4, 1), dtype=numpy.int16)
    play = streams[0].callback
    play(out, 4, None, None)
    assert out[:, 0].tolist() == [0, 1, 2, 3] and speaker.busy()
    speaker.pause()
    play(out, 4, None, None)
    assert out[:, 0].tolist() == [0, 0, 0, 0]                # silence while paused…
    speaker.resume()
    play(out, 4, None, None)
    assert out[:, 0].tolist() == [4, 5, 6, 7]                # …and it carries on from the same sample
    speaker._player.limit = 9                               # the gate: no further than sample 9
    play(out, 4, None, None)
    assert out[:, 0].tolist() == [8, 0, 0, 0] and not speaker.busy()
    play(out, 4, None, None)
    assert out[:, 0].tolist() == [0, 0, 0, 0]                # holds at the gate…
    speaker.allow(None)
    play(out, 4, None, None)
    assert out[:, 0].tolist() == [9, 0, 0, 0]                # …until it's let through
    speaker.close()
