"""Digest building and rendering tests."""

from __future__ import annotations

from datetime import datetime, timedelta

from conftest import OWN, build_message

from email_manager.classify import classify
from email_manager.config import DEFAULT_RULES
from email_manager.digest import (
    build_digest,
    relative_time,
    render_markdown,
    render_text,
)


def pair(**kwargs):
    msg = build_message(**kwargs)
    return msg, classify(msg, DEFAULT_RULES, [OWN])


def sample():
    return [
        pair(subject="Can you confirm Thursday?", body="Can you confirm?", days_ago=0.2),
        pair(subject="Your Airtel bill", from_addr="billing@airtel.in",
             body="Amount due Rs 749 by 22 Dec", days_ago=1),
        pair(subject="Your receipt", from_addr="no-reply@shop.com",
             body="Receipt for Rs 200", days_ago=2),
        pair(subject="Weekly newsletter", from_addr="news@list.com",
             body="Sale this week", extra_headers={"List-Unsubscribe": "<https://list.com/u>"},
             days_ago=3),
        pair(subject="Re: internship", from_name="Sam", from_addr=OWN,
             to="suresh@techcorp.com", body="Attached, thanks", days_ago=1.5),
    ]


def make_digest(known=(), max_items=8):
    pairs = sample()
    return build_digest(
        [m for m, _ in pairs],
        [c for _, c in pairs],
        known_keys=list(known),
        own_addresses=[OWN],
        folder="INBOX",
        since=datetime.now().date() - timedelta(days=7),
        max_items=max_items,
    )


def test_counts_and_sections():
    digest = make_digest()
    assert digest.scanned == 5
    assert digest.new_count == 5
    assert digest.counts["needs_reply"] == 1
    assert digest.counts["bills"] == 1
    assert len(digest.sections["today"]) == 2  # reply + bill that says "due"
    assert len(digest.sections["waiting"]) == 1
    assert len(digest.sections["notifications"]) == 1
    assert len(digest.sections["ignored"]) == 1


def test_known_keys_are_not_new():
    pairs = sample()
    digest = build_digest(
        [m for m, _ in pairs],
        [c for _, c in pairs],
        known_keys=[m.key for m, _ in pairs[:3]],
        own_addresses=[OWN],
        folder="INBOX",
        since=datetime.now().date() - timedelta(days=7),
    )
    assert digest.new_count == 2
    assert digest.already_reported == 3
    # only unseen mail lands in sections
    assert sum(len(items) for items in digest.sections.values()) == 2


def test_unsubscribe_candidates_counted():
    pairs = sample() + [
        pair(subject="Another newsletter", from_addr="news@list.com",
             body="more", extra_headers={"List-Unsubscribe": "<https://list.com/u>"})
    ]
    digest = build_digest(
        [m for m, _ in pairs],
        [c for _, c in pairs],
        own_addresses=[OWN],
        folder="INBOX",
        since=datetime.now().date() - timedelta(days=7),
    )
    assert digest.unsubscribe == [("news@list.com", 2)]


def test_render_markdown_has_all_sections():
    text = render_markdown(make_digest())
    assert "# Email Manager digest" in text
    assert "## Do today" in text
    assert "## Waiting on someone else" in text
    assert "## Notifications & receipts" in text
    assert "## Can be ignored" in text
    assert "## Unsubscribe candidates" in text
    assert "Read-only run" in text
    assert "Scanned **5**" in text


def test_render_text_is_plain():
    text = render_text(make_digest())
    assert "EMAIL MANAGER DIGEST" in text
    assert "**" not in text
    assert "DO TODAY" in text


def test_sections_truncate_with_more_line():
    pairs = [
        pair(subject=f"Can you confirm {i}?", body="Can you confirm?", days_ago=i * 0.1)
        for i in range(6)
    ]
    digest = build_digest(
        [m for m, _ in pairs],
        [c for _, c in pairs],
        own_addresses=[OWN],
        folder="INBOX",
        since=datetime.now().date() - timedelta(days=7),
        max_items=2,
    )
    assert "...and 4 more" in render_markdown(digest)


def test_relative_time():
    now = datetime.now()
    assert relative_time(now - timedelta(minutes=5), now) == "5m ago"
    assert relative_time(now - timedelta(hours=3), now) == "3h ago"
    assert relative_time(now - timedelta(days=2), now) == "2d ago"
    assert relative_time(None) == "no date"


def test_newest_first_ordering():
    digest = make_digest()
    stamps = [item.message.date for item in digest.items]
    assert stamps == sorted(stamps, reverse=True)


def test_empty_mailbox_renders_cleanly():
    digest = build_digest([], [], folder="INBOX", since=datetime.now().date())
    text = render_markdown(digest)
    assert "Scanned **0**" in text
    assert "Read-only run" in text
