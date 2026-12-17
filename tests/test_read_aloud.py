import asyncio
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
from typingapp.screens.lesson import LessonScreen, VOICE_MAX_LEAD_WORDS

APP_TCSS_PATH = str(Path(__file__).resolve().parent.parent / "typingapp" / "app.tcss")
TEXT = " ".join(f"w{i}" for i in range(30))


class FakeSpeaker:
    available = True
    status = ""

    def __init__(self):
        self.said, self.stops, self.language = [], 0, None

    def set_language(self, language, voice=""):
        self.language = language

    def say(self, word, wpm):
        self.said.append(word)

    def stop(self):
        self.stops += 1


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
    return AppConfig(content_type="custom", key_sounds=False, read_aloud=True, voice_pace="speech",
                     language="es", **kw)


def test_voice_reads_ahead_but_waits_when_too_far_ahead(tmp_path):
    async def script(app, pilot):
        await asyncio.sleep(4)             # 150 wpm ≈ 0.24 s a word: far longer than 8 words need
        await pilot.pause()
        assert app.voice.said == [f"w{i}" for i in range(VOICE_MAX_LEAD_WORDS)]
        assert app.voice.language == "es"

    _run(tmp_path, _cfg(), script)


def test_voice_skips_words_already_typed(tmp_path):
    async def script(app, pilot):
        app.screen._scorer.position = len("w0 w1 w2 w3 ")   # the typist jumps ahead of the voice
        await asyncio.sleep(0.6)
        await pilot.pause()
        assert app.voice.said[:2] in (["w0", "w4"], ["w4", "w5"])
        assert not {"w1", "w2", "w3"} & set(app.voice.said)

    _run(tmp_path, _cfg(), script)


def test_pause_silences_and_holds_the_voice(tmp_path):
    async def script(app, pilot):
        await asyncio.sleep(0.4)
        await pilot.press("escape")
        await pilot.pause()
        said, stops = len(app.voice.said), app.voice.stops
        await asyncio.sleep(0.8)
        await pilot.pause()
        assert len(app.voice.said) == said and app.voice.stops > stops - 1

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
    assert tts.word_seconds("four", 60) == 1.0          # 5 chars incl. space = 1 word = 1 s at 60 wpm
    assert tts.engine_rate(60) == 0 and tts.engine_rate(300) == 10


def test_piper_length_scale_only_speeds_up_past_speech_pace():
    assert tts.length_scale(40) == 1.0
    assert tts.length_scale(300) == 0.5
    assert 0.5 < tts.length_scale(200) < 1.0


def test_piper_speaker_downloads_once_reports_status_and_speaks(tmp_path, monkeypatch):
    # no network or audio device: fake the download, the voice model and the player
    import sys, types, time
    downloads, played = [], []

    class FakeVoice:
        def synthesize(self, text, config=None):
            yield types.SimpleNamespace(audio_int16_bytes=b"\0\0" * 10, sample_rate=22050)

    def fake_download(name, folder):
        downloads.append(name)
        assert speaker.status.startswith("downloading voice es_ES-davefx-medium")
        (folder / f"{name}.onnx").write_bytes(b"model")
        return name

    monkeypatch.setitem(sys.modules, "piper_tts", types.SimpleNamespace(
        PiperVoice=types.SimpleNamespace(load=lambda path: FakeVoice()), SynthesisConfig=lambda **kw: kw))
    monkeypatch.setitem(sys.modules, "piper_tts.download_voices", types.SimpleNamespace(download_voice=fake_download))
    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(
        play=lambda audio, rate: played.append(rate), stop=lambda: None))

    speaker = tts.PiperSpeaker(voice_dir=tmp_path)
    assert speaker.available
    speaker.set_language("es")
    speaker.say("hola", 60)
    for _ in range(100):
        if played:
            break
        time.sleep(0.02)
    speaker.close()
    assert downloads == ["es_ES-davefx-medium"] and played == [22050] and speaker.status == ""
