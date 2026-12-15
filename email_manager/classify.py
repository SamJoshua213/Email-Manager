"""Transparent rule-based classification. Every decision records its reasons."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from . import BUCKETS
from .models import Message, normalise_whitespace

MONEY = re.compile(r"(?:₹|rs\.?|inr|usd|\$|€|£)\s?\d[\d,.]*", re.IGNORECASE)
# Phrases that mean "money is owed" on their own, currency symbol or not.
STRONG_BILL_PHRASES = (
    "amount due", "payment due", "minimum due", "total due", "due date", "invoice",
)
BULK_HEADERS = ("list-id", "x-mailchimp-campaign", "x-campaign-id", "feedback-id")


@dataclass
class Classification:
    bucket: str
    reasons: List[str] = field(default_factory=list)
    score: int = 0
    unsubscribe: str = ""
    source: str = "rules"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "bucket": self.bucket,
            "reasons": list(self.reasons),
            "score": self.score,
            "unsubscribe": self.unsubscribe,
            "source": self.source,
        }


@lru_cache(maxsize=512)
def _keyword_pattern(needle: str) -> "re.Pattern[str]":
    return re.compile(r"(?<!\w)" + re.escape(needle) + r"(?!\w)")


def keyword_hits(text: str, keywords: Iterable[str]) -> List[str]:
    """Return keywords present in ``text``, matched on word boundaries.

    Boundaries matter: without them "emi" matches "premium" and every Spotify
    receipt looks like a bill.
    """
    found = []
    for keyword in keywords or []:
        needle = (keyword or "").strip().lower()
        if not needle:
            continue
        if _keyword_pattern(needle).search(text):
            found.append(needle)
    return sorted(set(found), key=len, reverse=True)


def bulk_signals(msg: Message) -> List[str]:
    signals = []
    if msg.has_list_unsubscribe:
        signals.append("List-Unsubscribe header")
    if msg.header("list-id"):
        signals.append("List-Id header")
    precedence = msg.header("precedence").strip().lower()
    if precedence in ("bulk", "list", "junk"):
        signals.append(f"Precedence: {precedence}")
    for name in BULK_HEADERS[1:]:
        if msg.header(name):
            signals.append(f"{name} header")
            break
    return signals


def classify(msg: Message, rules: Dict[str, Any], own_addresses: Sequence[str] = ()) -> Classification:
    """Assign one bucket. Order of checks is the precedence, and it is documented."""
    text = f"{msg.subject}\n{msg.body[:2000]}".lower()
    sender = (msg.from_addr or "").lower()

    for pattern in rules.get("ignore_senders", []) or []:
        needle = (pattern or "").strip().lower()
        if needle and needle in sender:
            return Classification("other", [f"ignored sender pattern {needle!r}"], 5)

    bill_hits = keyword_hits(text, rules.get("bill_keywords", []))
    notif_hits = keyword_hits(text, rules.get("notification_keywords", []))
    news_hits = keyword_hits(text, rules.get("newsletter_keywords", []))
    reply_hits = keyword_hits(text, rules.get("reply_keywords", []))
    vip = any((v or "").lower() in sender for v in rules.get("vip_senders", []) if v)
    direct = msg.addressed_to(list(own_addresses))
    asks = "?" in (msg.subject or "") or "?" in (msg.body or "")[:600]
    human = not msg.is_bulk and not msg.is_automated and not msg.is_from_noreply

    # 1. needs a reply: a real person, writing to you, wanting something.
    if human and direct and (vip or asks or reply_hits):
        reasons = []
        if vip:
            reasons.append("VIP sender")
        if asks:
            reasons.append("asks a question")
        if reply_hits:
            reasons.append("request phrasing: " + ", ".join(reply_hits[:2]))
        if msg.is_thread_reply:
            reasons.append("part of a thread")
        return Classification("needs_reply", reasons, 80 + 5 * len(reasons))

    # 2. bills and payments: bill vocabulary plus a money amount, or two signals.
    strong = any(phrase in text for phrase in STRONG_BILL_PHRASES)
    if bill_hits and (MONEY.search(text) or strong or len(bill_hits) >= 2):
        reasons = ["bill keywords: " + ", ".join(bill_hits[:3])]
        if MONEY.search(text):
            reasons.append("money amount present")
        elif strong:
            reasons.append("money is owed")
        return Classification("bills", reasons, 70 + 4 * len(bill_hits))

    # 3. notifications and receipts: transactional, machine-sent.
    if notif_hits:
        return Classification(
            "notifications",
            ["notification keywords: " + ", ".join(notif_hits[:3])],
            50 + 3 * len(notif_hits),
        )

    # 4. newsletters and promotions: bulk mail, or promo vocabulary.
    signals = bulk_signals(msg)
    if news_hits:
        signals.append("promo keywords: " + ", ".join(news_hits[:3]))
    if signals:
        return Classification(
            "newsletters", signals, 40 + 3 * len(signals), unsubscribe=msg.unsubscribe_target
        )

    # 5. everything else.
    if human and direct:
        return Classification("other", ["direct mail, no strong signal"], 20)
    return Classification("other", ["no rule matched"], 10)


def classify_all(
    messages: Sequence[Message],
    rules: Dict[str, Any],
    own_addresses: Sequence[str] = (),
) -> List[Tuple[Message, Classification]]:
    return [(msg, classify(msg, rules, own_addresses)) for msg in messages]


def needs_action_today(msg: Message, cls: Classification) -> bool:
    """Bills due soon and anything needing a reply count as today's work."""
    if cls.bucket == "needs_reply":
        return True
    if cls.bucket == "bills":
        text = f"{msg.subject} {msg.body[:600]}".lower()
        return any(word in text for word in ("due", "overdue", "pay now", "final notice"))
    return False


def is_waiting_on_someone(msg: Message, own_addresses: Sequence[str]) -> bool:
    """Mail you sent is work parked on another person."""
    own = {a.lower() for a in own_addresses if a}
    if not own:
        return False
    if (msg.from_addr or "").lower() in own:
        return True
    return msg.folder.lower() in ("sent", "sent items", "sent mail", "sent messages")


def summarise(messages: Sequence[Message], classifications: Sequence[Classification]) -> Dict[str, int]:
    counts: Dict[str, int] = {bucket: 0 for bucket in BUCKETS}
    for cls in classifications:
        counts[cls.bucket] = counts.get(cls.bucket, 0) + 1
    counts["total"] = len(classifications)
    return counts


def first_line(msg: Message, limit: int = 120) -> str:
    body = normalise_whitespace(msg.body)
    return body[:limit]
