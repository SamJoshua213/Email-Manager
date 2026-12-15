"""Offline replay mailbox: serves .eml files from a directory.

Used by the test suite and the demo so the whole pipeline (fetch -> classify ->
digest -> store -> apply) can run without a live server. Set ``imap.mock_dir``
in the config to use it.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from .imap_client import ConnectionError, FolderError, MailError, parse_message
from .models import Message


class FixtureMailbox:
    """Same surface as ImapMailbox, backed by a directory of .eml files."""

    def __init__(self, directory: str, logger: Optional[logging.Logger] = None):
        self.directory = Path(directory).expanduser()
        self.log = logger or logging.getLogger(__name__)
        self.messages: List[Message] = []
        self.actions: List[Dict[str, Any]] = []
        self.connected = False

    def connect(self) -> None:
        if not self.directory.is_dir():
            raise ConnectionError(f"mock_dir {self.directory} is not a directory")
        files = sorted(self.directory.glob("*.eml"))
        if not files:
            raise ConnectionError(f"mock_dir {self.directory} holds no .eml files")
        self.messages = []
        for path in files:
            try:
                self.messages.append(
                    parse_message(path.read_bytes(), folder="INBOX", uid=path.stem)
                )
            except Exception as exc:  # noqa: BLE001 - one bad file must not stop the run
                self.log.warning("skipping %s: %s", path.name, exc)
        self.connected = True

    def close(self) -> None:
        self.connected = False

    def __enter__(self) -> "FixtureMailbox":
        self.connect()
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def list_folders(self) -> List[str]:
        if not self.connected:
            raise MailError("not connected")
        return ["INBOX"]

    def fetch(self, folder: str, since: date, limit: Optional[int] = None) -> List[Message]:
        if not self.connected:
            raise MailError("not connected")
        if folder.upper() not in ("INBOX", "ALL"):
            raise FolderError(f"mock mailbox only has INBOX, not {folder!r}")
        selected = [
            msg for msg in self.messages
            if msg.date is None or msg.date.date() >= since
        ]
        selected.sort(key=lambda m: m.date.timestamp() if m.date else 0)
        if limit:
            selected = selected[-limit:]
        return selected

    def add_keyword(self, uid: str, keyword: str) -> None:
        self.actions.append({"uid": uid, "action": "label", "target": keyword})

    def move(self, uid: str, destination: str) -> None:
        self.actions.append({"uid": uid, "action": "move", "target": destination})
