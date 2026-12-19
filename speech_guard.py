"""Cheap checks shared by local and remote ASR, before display or translation."""

import re
import time
import unicodedata

import numpy as np

# A floor for effectively silent normalized PCM, not a speech classifier.
# Measure AC energy per frame so DC offsets and long trailing padding don't
# respectively create speech and hide a real word.
SIGNAL_FLOOR = 0.00025  # about -72 dBFS


def has_audio_signal(audio, sample_rate=16000):
    """Require at least 80 ms of audible samples, excluding isolated spikes."""
    frame = int(sample_rate * 0.020)
    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim != 1 or audio.size < 4 * frame or not np.isfinite(audio).all():
        return False
    frames = audio[: audio.size // frame * frame].reshape(-1, frame)
    return np.count_nonzero(frames.std(axis=1) >= SIGNAL_FLOOR) >= 4


def _key(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


# Match *whole sentences*, not keywords. In particular, keep ordinary thanks,
# instructions about how to watch, and quotations embedded in conversation.
_WATCH = (
    r"(?:皆様|皆さん|みなさん|みなさま)?(?:本日は?|今日は|いつも|今回も)?"
    r"(?:最後まで|ここまで)?(?:(?:この)?(?:ライブ|生)?(?:配信|動画)(?:を|の)?)?"
    r"(?:ご|御)?(?:視聴|試聴|清聴|覧)(?:して|に)?"
    r"(?:くださり|下さり|くださって|下さって|いただき|頂き|いただいて|頂いて)?"
    r"(?:どうも|本当に|誠に)?"
)
_OUTRO = re.compile(
    rf"(?:{_WATCH}(?:ありがとう|有難う|有り難う)(?:ございま(?:す|した)|御座いま(?:す|した))?"
    r"|(?:thanks|thankyou)(?:all)?forwatching(?:the(?:live)?stream)?"
    r"|(?:谢谢|感谢)(?:大家|您|你们)?的?观看(?:本次|这次|我的)?(?:直播|视频)?)"
)
_WATCH_PREFIX = re.compile(_WATCH)
_SENTENCE = re.compile(r"[^。！？!?.\n]*[。！？!?.\n]+|[^。！？!?.\n]+")


def _is_outro(key, preview):
    if not key:
        return False
    if (
        preview
        and (prefix := _WATCH_PREFIX.match(key))
        and "ありがとうございました".startswith(key[prefix.end() :])
    ):
        return True
    # A decoder can concatenate several copies with no spaces or punctuation.
    pos = 0
    while match := _OUTRO.match(key, pos):
        pos = match.end()
    return pos == len(key)


class SpeechGuard:
    """Filter known outro errors and repeated long finals per speaker.

    Drafts never consume the final. A different utterance, pause/reset or
    expired time window lets a speaker repeat a line intentionally.
    """

    def __init__(self, enabled=True):
        self.enabled = enabled
        self._last = {}

    def reset(self):
        self._last.clear()

    def filter(self, text, *, preview=False, speaker=""):
        text = (text or "").strip()
        if not self.enabled:
            self.reset()
            return text
        text = "".join(
            part for part in _SENTENCE.findall(text) if not _is_outro(_key(part), preview)
        ).strip()
        key = _key(text)
        if not key:
            return ""
        now = time.monotonic()
        previous, when = self._last.get(speaker, ("", 0))
        if not preview:
            if len(self._last) >= 64 and speaker not in self._last:
                self._last.pop(next(iter(self._last)))
            self._last[speaker] = (key, now)
        if len(key) >= 10 and key == previous and now - when < 12.0:
            return ""
        return text
