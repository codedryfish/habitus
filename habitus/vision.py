"""Isolate optional GPU dependencies and release the model between capture sessions."""

import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path

from .config import Config
from .db import Row


class LocalVision:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.process: subprocess.Popen[str] | None = None
        self.last_use = 0.0

    def close(self) -> None:
        p, self.process = self.process, None
        if p is None:
            return
        if p.stdin:
            p.stdin.close()
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        if p.stdout:
            p.stdout.close()

    def release_if_idle(self) -> None:
        if self.process and time.monotonic() - self.last_use >= self.cfg.vision_idle_seconds:
            self.close()

    def describe(self, path: Path) -> Row:
        if not self.cfg.vision_model or not self.cfg.vision_model.is_dir():
            raise ValueError("No local model directory")
        if self.process is None or self.process.poll() is not None:
            self.close()
            self.process = subprocess.Popen(
                [
                    str(self.cfg.vision_python or sys.executable),
                    "-I",
                    "-B",
                    str(Path(__file__).with_name("vision_worker.py")),
                    str(self.cfg.vision_model.resolve()),
                ],
                text=True,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env={
                    **os.environ,
                    "HF_HUB_OFFLINE": "1",
                    "TRANSFORMERS_OFFLINE": "1",
                    "HF_HUB_DISABLE_TELEMETRY": "1",
                    "DO_NOT_TRACK": "1",
                },
            )
        p = self.process
        assert p.stdin and p.stdout
        try:
            p.stdin.write(json.dumps(str(path.resolve())) + "\n")
            p.stdin.flush()
            if not select.select([p.stdout], [], [], self.cfg.vision_timeout)[0]:
                raise TimeoutError("Local photo analysis timed out")
            value = json.loads(p.stdout.readline())
            if not isinstance(value, dict):
                raise TypeError("Expected suggestions")
            return value
        except (ValueError, TypeError, OSError):
            self.close()
            raise
        finally:
            self.last_use = time.monotonic()
