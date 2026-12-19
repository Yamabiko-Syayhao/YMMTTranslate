"""Whisper 安装校验、输入门控和复核。没有安装权重时也能运行基本测试。"""

import os
import unittest
import wave
from pathlib import Path
from unittest.mock import call, patch

import numpy as np

from whisper_asr import CATALOG, FILES, WhisperCorrector


class WhisperTests(unittest.TestCase):
    def test_supported_variants_and_native_paths(self):
        self.assertEqual(set(CATALOG), {"tiny", "base", "small", "medium", "turbo", "large-v3"})
        self.assertIs(FILES, CATALOG["small"]["files"])
        folder = Path("installed")
        for variant, meta in CATALOG.items():
            with (
                self.subTest(variant=variant),
                patch("fetch_reazon._verified", return_value=True) as check,
                patch("sherpa_onnx.OfflineRecognizer.from_whisper") as load,
            ):
                self.assertEqual(meta["repo"], f"csukuangfj/sherpa-onnx-whisper-{variant}")
                self.assertRegex(meta["revision"], r"^[0-9a-f]{40}$")
                expected = {
                    "encoder": f"{variant}-encoder.int8.onnx",
                    "decoder": f"{variant}-decoder.int8.onnx",
                    "tokens": f"{variant}-tokens.txt",
                }
                self.assertEqual(set(meta["files"]), set(expected.values()))
                for size, digest in meta["files"].values():
                    self.assertGreater(size, 0)
                    self.assertRegex(digest, r"^[0-9a-f]{64}$")

                WhisperCorrector(folder, "zh", variant=variant)
                self.assertEqual(
                    check.call_args_list,
                    [call(folder / name, *details) for name, details in meta["files"].items()],
                )
                load.assert_called_once()
                self.assertEqual(load.call_args.kwargs["language"], "zh")
                for role, name in expected.items():
                    self.assertEqual(Path(load.call_args.kwargs[role]), folder / name)

    def test_unknown_variant_rejected_before_file_access(self):
        with patch("fetch_reazon._verified") as check:
            with self.assertRaises(ValueError):
                WhisperCorrector(Path("installed"), variant="../large-v3")
            check.assert_not_called()

    def test_missing_or_corrupt_weights_never_reach_native_loader(self):
        with (
            patch("fetch_reazon._verified", return_value=False),
            patch("sherpa_onnx.OfflineRecognizer.from_whisper") as load,
        ):
            with self.assertRaises(RuntimeError):
                WhisperCorrector(Path("not-installed"))
            load.assert_not_called()

    def test_config_and_independent_streams(self):
        with (
            patch("fetch_reazon._verified", return_value=True) as check,
            patch("sherpa_onnx.OfflineRecognizer.from_whisper") as load,
        ):
            correct = WhisperCorrector(Path("installed"), "ja")
            with self.assertRaises(ValueError):
                WhisperCorrector(Path("installed"), "de")
        self.assertEqual(check.call_count, len(FILES))
        self.assertEqual(load.call_args.kwargs["task"], "transcribe")
        self.assertEqual(load.call_args.kwargs["language"], "ja")
        self.assertEqual(load.call_args.kwargs["provider"], "cpu")
        make = load.return_value.create_stream
        for audio in (
            np.zeros(16000),
            np.full(16000, 0.7),
            np.full(16000, np.nan),
            np.zeros((2, 16000)),
            np.sin(np.arange(3000)),
        ):
            self.assertEqual(correct(audio), "")
        make.assert_not_called()
        signal = np.sin(np.arange(16000, dtype=np.float32))
        make.return_value.result.text = "ご視聴ありがとうございました。"
        self.assertEqual(correct(signal), "")
        make.return_value.result.text = "次のゲームも楽しみにしています。"
        # 预览、定稿可以传进同一句，去重属于上层说话人逻辑。
        self.assertEqual(correct(signal), "次のゲームも楽しみにしています。")
        self.assertEqual(correct(signal), "次のゲームも楽しみにしています。")
        self.assertEqual(make.call_count, 3)
        self.assertEqual(make.return_value.accept_waveform.call_args.args[0], 16000)
        with self.assertRaises(ValueError):
            correct(np.tile(signal, 29))

    @unittest.skipUnless(
        os.environ.get("YMMT_WHISPER_MODEL") and os.environ.get("YMMT_WHISPER_WAV"),
        "可选离线自测，需要一套 Whisper INT8 和一段日语 WAV",
    )
    def test_real_japanese_speech_and_silence(self):
        with wave.open(os.environ["YMMT_WHISPER_WAV"], "rb") as source:
            self.assertEqual(source.getparams()[:3], (1, 2, 16000))
            pcm = source.readframes(28 * 16000)
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
        correct = WhisperCorrector(
            Path(os.environ["YMMT_WHISPER_MODEL"]),
            variant=os.environ.get("YMMT_WHISPER_VARIANT", "small"),
        )
        self.assertEqual(correct(np.zeros_like(samples)), "")
        self.assertRegex(correct(samples), "[ぁ-んァ-ヶ一-鿿]")


if __name__ == "__main__":
    unittest.main()
