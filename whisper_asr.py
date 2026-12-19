"""多语言 Whisper INT8 模型清单与本机复核。下载和导入交给资源管理器。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    import numpy as np


class ModelInfo(TypedDict):
    title: str
    repo: str
    revision: str
    files: dict[str, tuple[int, str]]


# 上游这六份多语言词表的内容一致。英文专用 .en、原始 .pt 和其他格式不可混用。
_TOKENS = (
    816730,
    "b34b360dbb493e781e479794586d661700670d65564001f23024971d1f2fa126",
)


def _model(
    variant: str,
    label: str,
    revision: str,
    encoder: tuple[int, str],
    decoder: tuple[int, str],
) -> ModelInfo:
    return {
        "title": f"Whisper {label} INT8",
        "repo": f"csukuangfj/sherpa-onnx-whisper-{variant}",
        "revision": revision,
        "files": {
            f"{variant}-tokens.txt": _TOKENS,
            f"{variant}-encoder.int8.onnx": encoder,
            f"{variant}-decoder.int8.onnx": decoder,
        },
    }


# 固定 Hugging Face 提交号。每项依次是编码器、解码器的字节数和 SHA-256。
# 新增型号时请同步检查该提交的词表。窗口读取清单时不会加载推理库或模型。
CATALOG = {
    "tiny": _model(
        "tiny",
        "Tiny",
        "65176e2deb88badc814a94058666cadccc29b61c",
        (12937772, "d24fb083ae3b1041fc24e97971d60e280c9342201fbb67b0ab428a8b4a51a434"),
        (89855401, "d2fece8dd42771f1df975c6c0445770d0c292bf7547c2cae04a6c0cc57540925"),
    ),
    "base": _model(
        "base",
        "Base",
        "bb53ee204431c90d314c1cc08d28d23e5b7927cc",
        (29120534, "0b8fb1304b6109976038efff5ace81720e00386f3ff6b54ee8c75291ca0a1e11"),
        (130672026, "9759d217388a01b3a4c7c15533201067b48ae819c4daafc8624e64b9409dc02d"),
    ),
    "small": _model(
        "small",
        "Small",
        "8f3c18b358db4d1f2fc1eae49d75cd20989e4309",
        (112442483, "4cbe7b22fa9026b843b60a68640c747de05bafb1a11b57edc0e66c232d9f33a9"),
        (262226114, "acad50b5c782696e91b55914cc5ab4f756f1532f76e22aa6fc615f39fb69a8ee"),
    ),
    "medium": _model(
        "medium",
        "Medium",
        "8c31d28503847560985df21f90e14f0c736e075e",
        (374196283, "1c54582b4d829de0089f6cb63bbbdb3bf7555398bacaf855fbecf1a84dfd193e"),
        (571059257, "595d00a338a365a7bfa0ca7f296cabc639583bef770ab6130df90f49a6412747"),
    ),
    "turbo": _model(
        "turbo",
        "Large-v3 Turbo",
        "2ca6ff69fc878651b770880507669577ac41c2ff",
        (674716297, "b02dcdf54f348741e93fe732b67d933c8dcb6735655f710640143081db38878b"),
        (361080764, "20accd02388482eb3a46bd615631adfdc85e1eb2c7db9ea3f02a40ffe6b81547"),
    ),
    "large-v3": _model(
        "large-v3",
        "Large-v3",
        "2a6507094dd6020d939d78e3f1834a1d06267fca",
        (766671985, "d531cf17248acc43e8c09b472a0877055e770877857a5332fc1304b36534ec85"),
        (1008265203, "ebc6bfd88e162a46cb3edee8a7e727e1dcbc65cabecb19e2573695e4d495e1af"),
    ),
}

# 便携包只预装 Small，其他型号由用户按需选择。
REPO = CATALOG["small"]["repo"]
REVISION = CATALOG["small"]["revision"]
FILES = CATALOG["small"]["files"]

# sherpa-onnx 的 Whisper 特征帧步长为 10 ms。留出句末空白帮助识别结束符。
# 数值过小会让短句末尾重复，增大则增加每次推理的计算量。
TAIL_FRAMES = 400
SAMPLE_RATE = 16000


class WhisperCorrector:
    """在独立校正线程中复核已听完的语音。各句共用权重，解码状态互相独立。"""

    def __init__(self, folder: Path, language: str = "ja", variant: str = "small") -> None:
        from fetch_reazon import _verified

        if language not in {"ja", "zh", "en"}:
            raise ValueError("请选择日语、中文或英语。")
        if variant not in CATALOG:
            raise ValueError("请选择模型列表中的 Whisper 型号。")

        folder = Path(folder)
        paths = {}
        for name, (size, checksum) in CATALOG[variant]["files"].items():
            path = folder / name
            if not _verified(path, size, checksum):
                raise RuntimeError(f"Whisper 文件缺失或校验失败，请重新下载或导入 {name}。")
            try:
                paths[name] = os.path.relpath(path)
            except ValueError:
                # Windows 下软件和用户数据可能分属两个盘符。
                paths[name] = str(path)

        from sherpa_onnx import OfflineRecognizer

        from speech_guard import SpeechGuard

        self._guard = SpeechGuard()
        self._model = OfflineRecognizer.from_whisper(
            encoder=paths[f"{variant}-encoder.int8.onnx"],
            decoder=paths[f"{variant}-decoder.int8.onnx"],
            tokens=paths[f"{variant}-tokens.txt"],
            language=language,
            # 只输出原语言文本，翻译交由用户选择的翻译服务处理。
            task="transcribe",
            num_threads=min(4, os.cpu_count() or 1),
            provider="cpu",
            tail_paddings=TAIL_FRAMES,
        )

    def __call__(self, samples: np.ndarray) -> str:
        import numpy as np

        from speech_guard import has_audio_signal

        samples = np.asarray(samples, dtype=np.float32)
        if samples.size < SAMPLE_RATE // 3 or not has_audio_signal(samples):
            return ""
        if samples.size > 28 * SAMPLE_RATE:
            raise ValueError("Whisper 单次校正的语音不能超过 28 秒。")

        stream = self._model.create_stream()
        # 默认上限是每秒 6 个 token，日语快语速容易被提前截断。
        stream.set_option("max_tokens_per_second", "10")
        stream.accept_waveform(SAMPLE_RATE, samples)
        self._model.decode_stream(stream)
        # 同一函数也处理句中停顿。此处仅过滤幻觉，不提前消耗后续定稿的去重状态。
        return self._guard.filter(stream.result.text, preview=True)
