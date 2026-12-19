"""Speaker matching and source-separation checks. No downloads or API calls.

For an optional integration run, set YMMT_SPEAKER_TEST_AUDIO to a directory
containing the six public sherpa-onnx WAV fixtures named in RealSpeechTests.
"""

import hashlib
import os
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np

import overlap_separator as separation
import speaker_tracker as speaker


def _unit(signal):
    return signal / np.linalg.norm(signal)


class TrackingTests(unittest.TestCase):
    def test_model_files_and_credits(self):
        for module in (speaker, separation):
            self.assertEqual(
                hashlib.sha256(module.MODEL_PATH.read_bytes()).hexdigest(), module.MODEL_SHA256
            )
            notice = (module.MODEL_PATH.parents[1] / "README.md").read_text("utf-8")
            self.assertIn(module.MODEL_SHA256, notice)

    def test_no_voice_no_model(self):
        tracker = speaker.SpeakerTracker()
        separator = separation.OverlapSeparator()
        for samples in (np.zeros(16000), np.ones(5000), np.full(32000, np.nan)):
            self.assertIsNone(tracker.identify(samples))
            self.assertEqual(len(separator.separate(samples)), 1)
        self.assertEqual(len(separator.separate(np.ones(160000))), 1)
        self.assertIsNone(tracker._embed)
        self.assertIsNone(separator._session)

    def test_prototypes_are_bounded_resettable_and_ignore_ambiguous_turns(self):
        tracker = speaker.SpeakerTracker()
        wave_shape = np.ones(32000, dtype=np.float32)
        basis = np.eye(speaker.MAX_SPEAKERS + 1, dtype=np.float32)
        embeddings = iter(
            [basis[0], basis[0], basis[1], basis[0] + basis[1], basis[1]]
            + list(basis[2:])
            + [basis[-1]]
        )
        tracker._embed = lambda _: next(embeddings)
        self.assertEqual([tracker.identify(wave_shape) for _ in range(5)], [1, 1, 2, None, 2])
        for index in range(3, speaker.MAX_SPEAKERS + 1):
            self.assertEqual(tracker.identify(wave_shape), index)
        self.assertIsNone(tracker.identify(wave_shape))
        tracker.reset()
        self.assertEqual(tracker.identify(wave_shape), 1)

    def test_short_turns_can_match_but_cannot_create_a_profile(self):
        tracker = speaker.SpeakerTracker()
        tracker._embed = lambda _: np.array([3.0, 4.0], dtype=np.float32)
        self.assertIsNone(tracker.identify(np.ones(16000)))
        self.assertEqual(tracker.identify(np.ones(32000)), 1)
        self.assertEqual(tracker.identify(np.ones(16000)), 1)

    def test_model_failure_does_not_retry_or_interrupt_asr(self):
        tracker = speaker.SpeakerTracker()
        separator = separation.OverlapSeparator()
        signal = np.ones(32000, dtype=np.float32)
        with (
            patch.object(speaker, "_WeSpeaker", side_effect=ImportError) as tracker_setup,
            patch.object(separation, "load_cpu_model", side_effect=ValueError) as separator_setup,
        ):
            for _ in range(2):
                self.assertIsNone(tracker.identify(signal))
                self.assertIs(separator.separate(signal)[0], signal)
            tracker_setup.assert_called_once()
            separator_setup.assert_called_once()

    def test_separation_rejects_leakage_and_restores_volume(self):
        a, b = np.random.default_rng(123).normal(0, 0.05, (2, 32000)).astype(np.float32)
        mixed = a + b
        for candidates in ([a, a], [a, -a], [a, b / 20], [mixed, b], [a, b * np.nan]):
            result = separation._distinct_tracks(mixed, np.stack(candidates))
            self.assertEqual(len(result), 1)
            self.assertIs(result[0], mixed)
        result = separation._distinct_tracks(mixed, np.stack([a, b]) * 20000)
        self.assertEqual(len(result), 2)
        for track, original in zip(result, (a, b), strict=True):
            self.assertGreater(_unit(track) @ _unit(original), 0.999)
            self.assertLess(np.abs(track).max(), 1.0)
            self.assertEqual(track.shape, mixed.shape)
            self.assertEqual(track.dtype, np.float32)


@unittest.skipUnless(os.environ.get("YMMT_SPEAKER_TEST_AUDIO"), "optional public speech fixtures")
class RealSpeechTests(unittest.TestCase):
    @staticmethod
    def _read(name):
        path = Path(os.environ["YMMT_SPEAKER_TEST_AUDIO"]) / name
        with wave.open(str(path), "rb") as stream:
            assert stream.getparams()[:3] == (1, 2, 16000)
            return (
                np.frombuffer(stream.readframes(stream.getnframes()), "<i2").astype(np.float32)
                / 32768
            )

    def test_real_voices_and_mixtures(self):
        recordings = [
            self._read(name + suffix)
            for suffix in ("-sr-1.wav", "-test-sr-1.wav")
            for name in ("fangjun", "leijun", "liudehua")
        ]
        tracker = speaker.SpeakerTracker()
        self.assertEqual([tracker.identify(w) for w in recordings], [1, 2, 3, 1, 2, 3])
        tracker.reset()
        self.assertEqual(
            [tracker.identify(np.pad(w, (1600, 12800)) * 0.2) for w in recordings],
            [1, 2, 3, 1, 2, 3],
        )
        separator = separation.OverlapSeparator()
        for wav in recordings:
            solo = wav[:32000]
            self.assertIs(separator.separate(solo)[0], solo)
        for length in (16000, 24000, 32000, 32017):
            a, b = (_unit(w[:length]) for w in recordings[:2])
            tracks = separator.separate((a + b) * 2)
            self.assertEqual(len(tracks), 2)
            correlation = np.abs(np.stack([_unit(x) for x in tracks]) @ np.stack([a, b]).T)
            self.assertGreater(correlation.max(axis=0).min(), 0.85)


if __name__ == "__main__":
    unittest.main()
