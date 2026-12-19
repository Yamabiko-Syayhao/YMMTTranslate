"""Final-pass Japanese ASR on completed speech only. No network or Torch."""

import os

import numpy as np

from fetch_reazon import FILES, MODEL, _verified
from speech_guard import has_audio_signal


class Corrector:
    """Share a single local ReazonSpeech Zipformer, using fresh streams per call."""

    def __init__(self):
        for name, (size, checksum) in FILES.items():
            if not _verified(MODEL / name, size, checksum):
                raise RuntimeError(f"日语校正模型缺失或校验未通过，请重新解压 models/reazon/{name}")

        from sherpa_onnx import OfflineRecognizer

        def path(name):
            # Prefer a relative path when running from a non-ASCII Windows folder.
            try:
                return os.path.relpath(MODEL / name)
            except ValueError:
                return str(MODEL / name)

        files = {
            component: path(f"{component}-epoch-99-avg-1.int8.onnx")
            for component in ("encoder", "decoder", "joiner")
        }
        self._model = OfflineRecognizer.from_transducer(
            **files,
            tokens=path("tokens.txt"),
            sample_rate=16000,
            feature_dim=80,
            num_threads=min(3, os.cpu_count() or 1),
            provider="cpu",
            decoding_method="greedy_search",
        )

    def __call__(self, samples: np.ndarray) -> str:
        samples = np.asarray(samples, dtype=np.float32)
        if not has_audio_signal(samples):
            return ""
        # Upstream K2 transcribe pads 0.9 s on both sides and recommends
        # keeping the entire window under 30 s. The live decoder caps at 14.4 s.
        if samples.size > 28 * 16000:
            raise ValueError("日语校正每段最长 28 秒。")
        stream = self._model.create_stream()
        stream.accept_waveform(16000, np.pad(samples, 14400))
        self._model.decode_stream(stream)
        return stream.result.text.replace("<unk>", "").strip()
