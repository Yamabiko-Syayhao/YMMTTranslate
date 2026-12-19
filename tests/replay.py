"""Feed a 16 kHz WAV into the desktop at wall-clock speed. No device or API."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("wav", type=Path)
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--asr", choices=["balanced", "fast", "whisper"], default="balanced")
    parser.add_argument("--silence", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(
            os.environ,
            QT_QPA_PLATFORM="offscreen",
            YMMT17_HOME=tmp,
            YMMT17_TEST_ASR=args.asr,
            YMMT17_TEST_WAV=str(args.wav.resolve()),
        )
        if args.exe:
            run = [str(args.exe.resolve()), "--self-test"]
        else:
            run = [sys.executable, "-E", "-s", "-B", str(root / "desktop.py"), "--self-test"]
        t = time.monotonic()
        subprocess.run(run, cwd=root, env=env, check=True, timeout=95)
        path = Path(tmp) / "streaming-check.json"
        while not path.exists() and time.monotonic() - t < 95:
            time.sleep(0.1)
        time.sleep(0.2)
        report = json.loads(path.read_text("utf-8"))
        assert not report["error"], report["error"]
        events = report["events"]
        if args.silence:
            assert not any(e[2] or e[3] for e in events)
            print("Silence passed")
            return
        start = report["start_audio"]
        drafts = [e for e in events if not e[4] and e[2]]
        finals = [e for e in events if e[4] and e[2]]
        assert len({e[2] for e in drafts}) > 1, "Too few ASR updates"
        assert finals and all(e[3] for e in finals), "Missing final translation"
        assert len({e[3] for e in drafts if e[3] and e[0] < finals[0][0]}) >= 2
        assert report["visible_lines"] == len(finals)
        print(
            "Audio ready",
            round(start, 3),
            "s, first source",
            round(drafts[0][0] - start, 3),
            "s, first translation",
            round(next(e[0] for e in drafts if e[3]) - start, 3),
            "s, first final",
            round(finals[0][0] - start, 3),
            "s",
        )
        print(
            len(set(e[2] for e in drafts)), "distinct source drafts,", len(finals), "finished lines"
        )
        for _, _, src, dst, _ in finals:
            print(src, dst)


if __name__ == "__main__":
    main()
