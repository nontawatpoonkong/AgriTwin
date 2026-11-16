"""Camera credentials, kept outside the database and outside Git.

The camera account (created in the Tapo app: Device Settings > Advanced Settings > Camera Account)
is needed by the backend for ONVIF PTZ and by the media server for RTSP. It is written to a JSON file
whose path comes from CAMERA_SECRETS_FILE (default backend/secrets/camera_credentials.json, ignored
by Git). Protect the folder with file-system permissions so only the service account can read it.
No API ever returns these values, and they never appear in logs or error messages.

This is a deliberately simple store with no new package (AGENTS.md rule 9). Encryption at rest
(e.g. Windows DPAPI or the `cryptography` package) is a documented follow-up.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CameraCredentials:
    username: str
    password: str

    def __repr__(self) -> str:  # never print the password by accident
        return f"CameraCredentials(username={self.username!r}, password=***)"


class CameraSecretStore:
    _lock = threading.Lock()

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def _load(self) -> dict:
        if not self.path.exists():
            return {"version": 1, "cameras": {}}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data.setdefault("cameras", {})
        return data

    def get(self, device_id: str) -> CameraCredentials | None:
        entry = self._load()["cameras"].get(device_id)
        if not entry:
            return None
        return CameraCredentials(entry["username"], entry["password"])

    def has(self, device_id: str) -> bool:
        return device_id in self._load()["cameras"]

    def set(self, device_id: str, credentials: CameraCredentials) -> None:
        with self._lock:
            data = self._load()
            data["cameras"][device_id] = {"username": credentials.username, "password": credentials.password}
            self._write(data)

    def delete(self, device_id: str) -> None:
        with self._lock:
            data = self._load()
            if data["cameras"].pop(device_id, None) is not None:
                self._write(data)

    def _write(self, data: dict) -> None:
        """Write to a temporary file in the same folder, then replace, so a crash never leaves half a file."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".cameras-", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
