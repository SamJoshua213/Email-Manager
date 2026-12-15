"""Digest construction and rendering (Markdown and plain text)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Dict, List, Optional, Sequence, Tuple

from . import BUCKET_LABELS, BUCKETS
from .classify import Classification, is_waiting_on_someone, needs_action_today
from .models import Message

SECTION_TITLES = {
    "today": "Do today",
    "waiting": "Waiting on someone else",
    "bills": "Bills & payments",
    "notifications": "Notifications & receipts",
    "ignored": "Can be ignored",
}


@dataclass
class DigestItem:
    message: Message
    classification: Classification
    is_new: bool = True

    @property
    def sender(self) -> str:
        name = (self.message.from_name or "").strip()
        if name and "@" not in name:
            return name.strip('"')
        return self.message.from_addr or "unknown sender"

    @property
    def subject(self) -> str:
        return self.message.clean_subject or "(no subject)"


@dataclass
class Digest:
    folder: str
    since: date
    scanned: int
    items: List[DigestItem]
    generated_at: datetime
    max_items: int = 8
    sections: Dict[str, List[DigestItem]] = field(default_factory=dict)
    counts: Dict[str, int] = field(default_factory=dict)
    unsubscribe: List[Tuple[str, int]] = field(default_factory=list)
    title: str = "Email Manager digest"

    @property
    def new_items(self) -> List[DigestItem]:
        return [item for item in self.items if item.is_new]

    @property
    def new_count(self) -> int:
        return len(self.new_items)

    @property
    def already_reported(self) -> int:
        return self.scanned - self.new_count


def relative_time(when: Optional[datetime], now: Optional[datetime] = None) -> str:
    if not when:
        return "no date"
    reference = now or datetime.now(when.tzinfo)
    try:
        delta = (reference - when).total_seconds()
    except TypeError:
        return when.strftime("%d %b")
    if delta < 0:
        return "just now"
    if delta < 3600:
        return f"{max(1, int(delta // 60))}m ago"
    if delta < 86400:
        return f"{int(delta // 3600)}h ago"
    days = int(delta // 86400)
    if days < 7:
        return f"{days}d ago"
    return when.strftime("%d %b")


def build_digest(
    messages: Sequence[Message],
    classifications: Sequence[Classification],
    known_keys: Sequence[str] = (),
    own_addresses: Sequence[str] = (),
    folder: str = "INBOX",
    since: Optional[date] = None,
    now: Optional[datetime] = None,
    max_items: int = 8,
    title: str = "Email Manager digest",
) -> Digest:
    known = {k.lower() for k in known_keys if k}
    items = [
        DigestItem(message=msg, classification=cls, is_new=(msg.key.lower() not in known))
        for msg, cls in zip(messages, classifications)
    ]
    items.sort(key=lambda item: item.message.date or datetime.min.replace(tzinfo=None), reverse=True)

    sections: Dict[str, List[DigestItem]] = {name: [] for name in SECTION_TITLES}
    counts = {bucket: 0 for bucket in BUCKETS}
    unsub_counter: Dict[str, int] = {}
    today_items: List[DigestItem] = []

    for item in items:
        counts[item.classification.bucket] = counts.get(item.classification.bucket, 0) + 1
        if not item.is_new:
            continue
        if is_waiting_on_someone(item.message, own_addresses):
            sections["waiting"].append(item)
            continue
        if needs_action_today(item.message, item.classification):
            today_items.append(item)
            continue
        if item.classification.bucket == "bills":
            sections["bills"].append(item)
        elif item.classification.bucket == "notifications":
            sections["notifications"].append(item)
        elif item.classification.bucket in ("newsletters", "other"):
            sections["ignored"].append(item)
            target = item.classification.unsubscribe or item.message.unsubscribe_target
            if target:
                who = item.message.from_addr or item.sender
                unsub_counter[who] = unsub_counter.get(who, 0) + 1
        else:
            sections["ignored"].append(item)

    sections["today"] = today_items
    ordered_unsub = sorted(unsub_counter.items(), key=lambda pair: (-pair[1], pair[0].lower()))

    return Digest(
        folder=folder,
        since=since or date.today(),
        scanned=len(items),
        items=items,
        generated_at=now or datetime.now(),
        max_items=max_items,
        sections=sections,
        counts=counts,
        unsubscribe=ordered_unsub,
        title=title,
    )


def _line_markdown(item: DigestItem, now: datetime, section: str = "") -> str:
    if section == "waiting":
        reason = "you sent this; nothing back in the mailbox yet"
    else:
        reason = "; ".join(item.classification.reasons[:2])
    stamp = relative_time(item.message.date, now)
    line = f"- **{item.sender}** - {item.subject} - {stamp}"
    if reason:
        line += f"\n  - {reason}"
    return line


def _line_text(item: DigestItem, now: datetime) -> str:
    stamp = relative_time(item.message.date, now)
    return f"  - {item.sender} | {item.subject} | {stamp}"


def _section_markdown(digest: Digest, name: str) -> List[str]:
    items = digest.sections.get(name, [])
    if not items:
        return []
    shown = items[: digest.max_items]
    out = [f"## {SECTION_TITLES[name]} ({len(items)})", ""]
    out.extend(_line_markdown(item, digest.generated_at, name) for item in shown)
    if len(items) > len(shown):
        out.append(f"- ...and {len(items) - len(shown)} more")
    out.append("")
    return out


def _section_text(digest: Digest, name: str) -> List[str]:
    items = digest.sections.get(name, [])
    if not items:
        return []
    shown = items[: digest.max_items]
    out = [f"{SECTION_TITLES[name].upper()} ({len(items)})"]
    out.extend(_line_text(item, digest.generated_at) for item in shown)
    if len(items) > len(shown):
        out.append(f"  - ...and {len(items) - len(shown)} more")
    out.append("")
    return out


def render_markdown(digest: Digest) -> str:
    stamp = digest.generated_at.strftime("%a %d %b %Y, %H:%M")
    out = [f"# {digest.title} - {stamp}", ""]
    out.append(
        f"Scanned **{digest.scanned}** message(s) in `{digest.folder}` since "
        f"{digest.since.strftime('%d %b %Y')}. **{digest.new_count} new** since the last run, "
        f"{digest.already_reported} already reported."
    )
    out.append("")
    counts = " | ".join(
        f"{BUCKET_LABELS[bucket]}: {digest.counts.get(bucket, 0)}" for bucket in BUCKETS
    )
    out.append(f"`{counts}`")
    out.append("")
    for name in ("today", "waiting", "bills", "notifications", "ignored"):
        out.extend(_section_markdown(digest, name))
    if digest.unsubscribe:
        out.append("## Unsubscribe candidates")
        out.append("")
        for sender, count in digest.unsubscribe:
            out.append(f"- {sender}: {count} message(s) with a List-Unsubscribe header")
        out.append("")
    out.append("_Read-only run. Nothing was moved, labelled or deleted._")
    return "\n".join(out).rstrip() + "\n"


def render_text(digest: Digest) -> str:
    stamp = digest.generated_at.strftime("%a %d %b %Y, %H:%M")
    rule = "=" * max(24, len(digest.title) + 20)
    out = [digest.title.upper(), stamp, rule]
    out.append(
        f"Scanned {digest.scanned} message(s) in {digest.folder} since "
        f"{digest.since.strftime('%d %b %Y')}."
    )
    out.append(f"{digest.new_count} new since last run, {digest.already_reported} already reported.")
    out.append("")
    for bucket in BUCKETS:
        out.append(f"  {BUCKET_LABELS[bucket]:<26}{digest.counts.get(bucket, 0)}")
    out.append("")
    for name in ("today", "waiting", "bills", "notifications", "ignored"):
        out.extend(_section_text(digest, name))
    if digest.unsubscribe:
        out.append("UNSUBSCRIBE CANDIDATES")
        for sender, count in digest.unsubscribe:
            out.append(f"  - {sender}: {count} message(s) with a List-Unsubscribe header")
        out.append("")
    out.append("Read-only run. Nothing was moved, labelled or deleted.")
    return "\n".join(out).rstrip() + "\n"
