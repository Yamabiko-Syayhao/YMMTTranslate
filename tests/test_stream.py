"""Offline regression suite using bundled native C++ models. No device is opened."""

import json
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import numpy as np

from pipeline import Subtitles
from recognition import Decoder, Lane, Model, Voice, vad_model
from refinement import Agreement, restore_pauses
from settings import DEFAULT, import_profile, load, save
from speech_guard import SpeechGuard, has_audio_signal
from translate import Context, Local


class Streaming(TestCase):
    def test_first_partial_before_silence_and_single_pass(self):
        class MockDecoder:
            total = 0

            def feed(self, x):
                self.total += len(x)

            def read(self, final=False):
                return "文末" if final else str(self.total)

        events = []
        decoder = MockDecoder()
        lane = Lane(decoder, lambda x: float(x.std() > 0.01), lambda s, a: events.append((s, a)))
        speech = np.tile(np.array([0.2, -0.2], np.float32), 256)
        for _ in range(125):
            lane.push(speech)
        self.assertGreater(len(events), 25)
        self.assertTrue(all(e[1] is None for e in events))
        self.assertEqual(decoder.total, 125 * 512)
        for _ in range(18):
            lane.push(np.zeros(512, np.float32))
        self.assertEqual(events[-1][0], "文末")
        self.assertEqual(decoder.total, len(events[-1][1]))

    def test_brief_voiced_answers_and_interrupted_speech(self):
        events = []
        decoder = mock.Mock()
        decoder.read.return_value = "はい"
        lane = Lane(decoder, lambda s: float(s.std() > 0.01), lambda s, a: events.append(s))
        rng = np.random.default_rng(22)
        for _ in range(3):
            lane.push(rng.normal(0, 0.09, 512).astype(np.float32))
        for _ in range(18):
            lane.push(np.zeros(512, np.float32))
        self.assertFalse(events)
        lane.flush()
        self.assertEqual(events, ["はい"])

    def test_silero_no_drafts_for_silence_dc_noise_and_tone(self):
        events = []
        lane = Lane(Decoder(Model("ja")), Voice(vad_model()), lambda s, a: events.append(s))
        rng = np.random.default_rng(15)
        for i in range(1000):
            x = np.arange(i * 512, i * 512 + 512)
            noise = (
                np.zeros(512),
                np.full(512, 0.2),
                rng.normal(0, 0.00015, 512),
                0.02 * np.sin(2 * np.pi * 220 * x / 16000),
            )[i // 250]
            lane.push(noise.astype(np.float32))
        lane.flush()
        self.assertEqual(events, [])
        self.assertFalse(has_audio_signal(np.full(16000, 0.35)))

    def test_outro_and_duplicate_rules(self):
        guard = SpeechGuard()
        for line in (
            "ご視聴ありがとうございました。",
            "ご 視 聴　ありがとう ございました！",
            "最後までご視聴いただきありがとうございます",
            "感谢大家观看直播。",
        ):
            self.assertEqual(guard.filter(line, preview=True), "")
            self.assertEqual(guard.filter(line), "")
        self.assertFalse(guard.filter("ご視聴ありがとうございま", preview=True))
        self.assertTrue(guard.filter("ご視聴方法を教えてください。"))
        text = "この次のゲームも楽しみにしています。"
        self.assertTrue(guard.filter(text, speaker="A"))
        self.assertFalse(guard.filter(text, speaker="A"))
        self.assertTrue(guard.filter(text, speaker="B"))

    def test_preserve_pauses_only_in_matching_text(self):
        self.assertEqual(restore_pauses("声で、持って", "制で持って"), "制で、持って")
        self.assertEqual(restore_pauses("声で、持って", "今日も晴れ"), "今日も晴れ")

    def test_agreement_does_not_retract_or_leak_unstable_suffix(self):
        state = Agreement()
        self.assertEqual(state.accept("うちの中学"), "")
        self.assertEqual(state.accept("うちの中学は弁当声"), "うちの中学")
        self.assertEqual(state.accept("うちの中学は弁当制で", neural=True), "うちの中学は弁当")
        self.assertEqual(state.accept("うちの中学は弁当声で持って"), "")
        self.assertEqual(
            state.accept("うちの中学は弁当制で持って", neural=True), "うちの中学は弁当制で"
        )
        self.assertEqual(state.accept("うちの"), "")

    def test_online_all_languages_load(self):
        for lang in ("ja", "en", "zh"):
            decoder = Decoder(Model(lang))
            decoder.feed(np.zeros(8192, np.float32))
            self.assertEqual(decoder.read(True), "")

    def test_offline_translation_stream_context_and_names(self):
        mt = Local({"glossary": "配信=直播"})
        pieces = []

        def show(x):
            pieces.append(x)
            return True

        first = mt("A", "猫が好きです", [], True, show)
        self.assertIn("猫", first)
        self.assertIn("喜欢", first)
        self.assertGreaterEqual(len(pieces), 2)
        pieces.clear()
        other = mt("A", "犬も好きです", [("A", "猫が好きです", first)], True, show)
        self.assertIn("狗", other)
        self.assertNotIn("猫", "".join(pieces) + other)
        self.assertEqual(mt("A", "配信", [], False, show), "直播")

    def test_context_is_bounded_and_ordered(self):
        ctx = Context()
        for i in [1, 2, 3, 5, 4, 6, 7]:
            ctx.add(i, "a", str(i), "x" * 120)
        self.assertEqual([x[1] for x in ctx.before(7)], ["4", "5", "6"])
        ctx.add(8, "a", "y" * 500, "omit")
        self.assertEqual(len(ctx.before(9)), 3)
        with mock.patch("translate.time.monotonic", return_value=time.monotonic() + 121):
            self.assertFalse(ctx.before(100))

    def test_read_only_legacy_import_and_current_home(self):
        with TemporaryDirectory() as folder:
            p = Path(folder) / "YumeMitaTranslate-1.6" / "settings.json"
            p.parent.mkdir()
            saved = json.dumps(dict(model="m", api_base="http://localhost/v1", overrides="ignore"))
            p.write_text(saved)
            self.assertEqual(
                import_profile(folder),
                dict(engine="api", api_key="", model="m", api_base="http://localhost/v1"),
            )
            with mock.patch.dict(os.environ, YMMT17_HOME=str(Path(folder) / "1.7")):
                save(DEFAULT)
                self.assertEqual(load(), DEFAULT)
            self.assertEqual(p.read_text(), saved)

    def test_slow_whisper_does_not_queue_next_utterance(self):
        from threading import Event

        from refinement import Refiner

        started, allow, next_done = Event(), Event(), Event()
        events = []

        def decode(samples):
            started.set()
            allow.wait(3)
            return "校正された最初の文"

        def show(key, speaker, src, dst, final):
            events.append((key, src, final))
            if key == 2 and final:
                next_done.set()

        bus = Subtitles(dict(DEFAULT, translate=False), show, lambda _: None)
        with mock.patch("whisper_asr.WhisperCorrector", return_value=decode):
            ref = Refiner(
                mock.Mock(language="en"),
                dict(DEFAULT, asr="whisper", whisper_variant="large-v3"),
                bus,
                lambda _: None,
            )
            try:
                audio = np.ones(16000, dtype=np.float32)
                ref.add(0, "A", "first sentence", audio)
                self.assertTrue(started.wait(3))
                ref.add(2, "A", "second sentence", audio)
                self.assertTrue(next_done.wait(2))
                self.assertIn((2, "second sentence", True), events)
                self.assertFalse(any(i == 0 and final for i, _, final in events))
            finally:
                allow.set()
                ref.close()
                bus.close()
        self.assertEqual(events[-1], (0, "校正された最初の文", True))

    def test_caption_finalization_when_mt_disabled(self):
        items = []
        bus = Subtitles(dict(DEFAULT, translate=False), lambda *x: items.append(x), print)
        bus.submit(0, "A", "うち", False)
        bus.submit(0, "A", "うちの", True)
        bus.close()
        self.assertEqual(items[-1], (0, "A", "うちの", "", True))
