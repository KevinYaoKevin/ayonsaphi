"""Local JSON state files and an offline queue.

The box keeps working without Internet: messages that cannot be sent are kept
in a JSON-lines queue on the SD card and replayed when a link comes back.
State files are written atomically so the voice assistant and the local web
page never read a half-written file.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Iterable


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


class OfflineQueue:
    def __init__(self, path: Path, max_items: int = 5000):
        self.path = Path(path)
        self.max_items = max_items
        self.lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def push(self, topic: str, payload: dict) -> None:
        with self.lock:
            lines = self._read_lines()
            lines.append(json.dumps({"topic": topic, "payload": payload}, ensure_ascii=False))
            self._write_lines(lines[-self.max_items:])

    def drain(self) -> list[dict]:
        with self.lock:
            items = [json.loads(line) for line in self._read_lines() if line.strip()]
            self._write_lines([])
            return items

    def requeue(self, items: Iterable[dict]) -> None:
        with self.lock:
            lines = [json.dumps(i, ensure_ascii=False) for i in items] + self._read_lines()
            self._write_lines(lines[-self.max_items:])

    def __len__(self) -> int:
        with self.lock:
            return len([line for line in self._read_lines() if line.strip()])

    def _read_lines(self) -> list[str]:
        if not self.path.exists():
            return []
        return self.path.read_text(encoding="utf-8").splitlines()

    def _write_lines(self, lines: list[str]) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        os.replace(tmp, self.path)
