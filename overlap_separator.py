"""Optional two-voice separation of a completed mono turn, on the ASR thread."""

import logging
import os
from pathlib import Path

import numpy as np

from speaker_tracker import SAMPLE_RATE, load_cpu_model

log = logging.getLogger("YumeMita.Separation")
MODEL_PATH = Path(__file__).resolve().parent / "speaker_assets" / "convtasnet_16k.onnx"
MODEL_SHA256 = "22185d8e13bf5251c0eeab09e52099ac76c063cd9a5e5df1f5c242f535f6f151"
MIN_SAMPLES = int(0.8 * SAMPLE_RATE)
MAX_SAMPLES = int(8.5 * SAMPLE_RATE)


def _distinct_tracks(mix, sources):
    """Reject leakage, duplicate channels and obvious single-voice output.

    Conv-TasNet is scale invariant and always returns two tracks, even for one
    voice. Measure energy ratios and correlation before restoring input volume.
    """
    if sources.shape != (2, mix.size) or not np.isfinite(sources).all():
        return [mix]
    lengths = np.linalg.norm(sources, axis=1)
    if lengths.min() < 1e-8 or lengths.min() < 0.25 * lengths.max():
        return [mix]
    unit = sources / lengths[:, None]
    if abs(unit[0] @ unit[1]) > 0.30:
        return [mix]
    level = np.linalg.norm(mix)
    match = np.abs(unit @ (mix / level))
    if match.max() >= 0.95 or match.min() < 0.24:
        return [mix]
    # A real separation should account for most of the original waveform.
    # In particular, don't send an unrelated artifact to the decoder.
    if np.linalg.norm(match) < 0.85:
        return [mix]
    peaks = np.abs(unit).max(axis=1)
    gain = np.minimum(level, 0.98 / peaks)
    restored = unit * gain[:, None]
    return [restored[0], restored[1]]


class OverlapSeparator:
    """Run the bundled Asteroid Conv-TasNet lazily using CPU ONNX Runtime.

    Use only on final VAD segments. Model output order is local to the current
    utterance. Any failure passes through the original signal, never silence.
    """

    def __init__(self):
        self._session = None
        self._disabled = False

    def separate(self, audio: np.ndarray) -> list[np.ndarray]:
        """Return the original mono 16 kHz signal or two equal-length tracks."""
        mix = np.asarray(audio, dtype=np.float32)
        # Bound peak memory and prevent unreliable small fragments from
        # multiplying the number of ASR and translation requests.
        if (
            self._disabled
            or mix.ndim != 1
            or not MIN_SAMPLES <= mix.size <= MAX_SAMPLES
            or not np.isfinite(mix).all()
            or np.mean(mix * mix) < 1e-8
        ):
            return [mix]
        try:
            if self._session is None:
                self._session = load_cpu_model(
                    MODEL_PATH, MODEL_SHA256, threads=min(4, os.cpu_count() or 1)
                )
            output = self._session.run(["sources"], {"mixture": mix[None]})[0]
            return _distinct_tracks(mix, output[0, :, : mix.size])
        except Exception as exc:
            # Do not retry a broken installation on every utterance.
            self._disabled = True
            self._session = None
            log.warning(
                "双人语音分离已停用，继续识别原音频。请检查语音组件和 Conv-TasNet 模型。%s", exc
            )
            return [mix]
