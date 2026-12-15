"""Shared test helpers: raw message builders and a fake IMAP connection."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from email.utils import format_datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from email_manager.imap_client import parse_message  # noqa: E402
from email_manager.models import Message  # noqa: E402

OWN = "sam.joshua@vitstudent.ac.in"


def build_raw(
    subject: str = "Hello",
    body: str = "Body text",
    from_name: str = "Test Sender",
    from_addr: str = "sender@example.com",
    to: str = OWN,
    extra_headers: dict | None = None,
    days_ago: float = 0.0,
    content_type: str = "text/plain; charset=utf-8",
) -> bytes:
    headers = {
        "From": f"{from_name} <{from_addr}>",
        "To": to,
        "Subject": subject,
        "Date": format_datetime(datetime.now() - timedelta(days=days_ago)),
        "Message-ID": f"<{abs(hash((subject, from_addr, days_ago)))}@test.local>",
        "MIME-Version": "1.0",
        "Content-Type": content_type,
    }
    headers.update(extra_headers or {})
    lines = "\n".join(f"{key}: {value}" for key, value in headers.items())
    return (lines + "\n\n" + body + "\n").encode("utf-8")


def build_message(**kwargs) -> Message:
    folder = kwargs.pop("folder", "INBOX")
    uid = kwargs.pop("uid", "1")
    return parse_message(build_raw(**kwargs), folder=folder, uid=uid)


@pytest.fixture
def make_message():
    return build_message


@pytest.fixture
def own_address():
    return OWN


class FakeIMAP:
    """Mimics the sliver of imaplib that fetch_from uses."""

    def __init__(self, folders: dict | None = None):
        self.folders = folders or {}
        self.selected = None
        self.stored: list = []
        self.copied: list = []
        self.fail_select = False
        self.fail_uids: set = set()

    def select(self, folder, readonly=True):
        if self.fail_select:
            return "NO", [b"not found"]
        if folder not in self.folders:
            return "NO", [b"not found"]
        self.selected = folder
        return "OK", [str(len(self.folders[folder])).encode()]

    def uid(self, command, *args):
        if command == "search":
            if self.selected is None:
                return "NO", [b""]
            return "OK", [b" ".join(self.folders[self.selected].keys())]
        if command == "fetch":
            uid, _spec = args
            if uid in self.fail_uids:
                return "OK", [None]
            raw = self.folders[self.selected][uid]
            return "OK", [(b"1 (RFC822 {1}", raw), b")"]
        if command == "store":
            self.stored.append(args)
            return "OK", [b""]
        if command == "copy":
            self.copied.append(args)
            return "OK", [b""]
        return "BAD", [b""]
