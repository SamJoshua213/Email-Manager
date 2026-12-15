"""Message model shared by the fetcher, classifier, digest and store."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import getaddresses, parsedate_to_datetime
from typing import Dict, List, Optional

_SUBJECT_PREFIX = re.compile(r"^\s*(?:(?:re|fw|fwd|aw|sv)\s*:\s*)+", re.IGNORECASE)
_WS = re.compile(r"\s+")
_NO_REPLY = re.compile(
    r"^(no-?reply|do-?not-?reply|notifications?|notify|mailer-daemon|postmaster|"
    r"bounce|automated|alerts?|newsletter|updates?|hello|info|support|team)[@.+-]",
    re.IGNORECASE,
)
BULK_PRECEDENCE = {"bulk", "list", "junk"}


def strip_subject_prefix(subject: str) -> str:
    """Drop Re:/Fwd: prefixes so threads compare cleanly."""
    return _SUBJECT_PREFIX.sub("", subject or "").strip()


def normalise_whitespace(text: str) -> str:
    return _WS.sub(" ", text or "").strip()


def parse_addresses(raw: str) -> List[str]:
    return [addr.lower() for _, addr in getaddresses([raw or ""]) if addr]


def parse_date(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    try:
        parsed = parsedate_to_datetime(raw)
    except (TypeError, ValueError, IndexError):
        return None
    return parsed


@dataclass
class Message:
    """One fetched message, already parsed out of raw RFC822 bytes."""

    uid: str
    folder: str = "INBOX"
    message_id: str = ""
    subject: str = ""
    from_name: str = ""
    from_addr: str = ""
    to_addrs: List[str] = field(default_factory=list)
    cc_addrs: List[str] = field(default_factory=list)
    date: Optional[datetime] = None
    body: str = ""
    headers: Dict[str, str] = field(default_factory=dict)
    size: int = 0

    # -- header helpers -------------------------------------------------
    def header(self, name: str) -> str:
        return self.headers.get(name.lower(), "")

    @property
    def clean_subject(self) -> str:
        return strip_subject_prefix(self.subject)

    @property
    def key(self) -> str:
        """Stable identity across runs and folders."""
        if self.message_id:
            return self.message_id.strip().lower()
        return f"{self.folder}:{self.uid}"

    @property
    def preview(self) -> str:
        return normalise_whitespace(self.body)[:180]

    # -- mail-shape signals ---------------------------------------------
    @property
    def has_list_unsubscribe(self) -> bool:
        return bool(self.header("list-unsubscribe"))

    @property
    def unsubscribe_target(self) -> str:
        """Best usable unsubscribe destination: https first, else mailto."""
        raw = self.header("list-unsubscribe")
        if not raw:
            return ""
        for pattern in (r"<(https?://[^>]+)>", r"<(mailto:[^>]+)>"):
            match = re.search(pattern, raw, re.IGNORECASE)
            if match:
                return match.group(1)
        return ""

    @property
    def is_bulk(self) -> bool:
        if self.has_list_unsubscribe or self.header("list-id"):
            return True
        if self.header("precedence").strip().lower() in BULK_PRECEDENCE:
            return True
        for name in ("x-mailchimp-campaign", "x-campaign-id", "x-sg-eid", "feedback-id",
                     "x-newsletter", "x-mailer-list"):
            if self.header(name):
                return True
        return False

    @property
    def is_automated(self) -> bool:
        auto = self.header("auto-submitted").strip().lower()
        if auto and auto != "no":
            return True
        return bool(self.header("x-autoreply") or self.header("x-auto-response-suppress"))

    @property
    def is_from_noreply(self) -> bool:
        return bool(_NO_REPLY.match(self.from_addr or ""))

    @property
    def is_thread_reply(self) -> bool:
        return bool(self.header("in-reply-to") or self.header("references"))

    def addressed_to(self, addresses: List[str]) -> bool:
        targets = {a.lower() for a in addresses if a}
        if not targets:
            return False
        seen = {a.lower() for a in self.to_addrs + self.cc_addrs}
        return bool(targets & seen)

    def age_days(self, now: Optional[datetime] = None) -> Optional[float]:
        if not self.date:
            return None
        ref = now or datetime.now(self.date.tzinfo)
        try:
            return (ref - self.date).total_seconds() / 86400.0
        except TypeError:
            return None
