"""IMAP parsing path and fake-connection fetch tests."""

from __future__ import annotations

import pytest
from conftest import OWN, FakeIMAP, build_raw

from email_manager.fixture import FixtureMailbox
from email_manager.imap_client import (
    ConnectionError,
    FolderError,
    extract_body,
    fetch_from,
    html_to_text,
    parse_message,
)

import email as email_module
from datetime import date, timedelta


def test_parse_basic_fields():
    msg = parse_message(
        build_raw(
            subject="Project review slot",
            from_name="Anand Rao",
            from_addr="anand@vit.ac.in",
            body="Can you confirm?",
        )
    )
    assert msg.subject == "Project review slot"
    assert msg.from_addr == "anand@vit.ac.in"
    assert msg.from_name == "Anand Rao"
    assert OWN in msg.to_addrs
    assert "Can you confirm?" in msg.body
    assert msg.date is not None
    assert msg.message_id.startswith("<")


def test_encoded_subject_is_decoded():
    msg = parse_message(
        build_raw(subject="=?utf-8?q?Re=3A_=E0=AE=AA=E0=AE=B0=E0=AF=8D=E0=AE=9A=E0=AF=8D?= test")
    )
    assert "=?" not in msg.subject


def test_html_only_body_is_stripped():
    html = "<html><head><style>p{color:red}</style></head><body><p>Hello <b>Sam</b></p></body></html>"
    msg = parse_message(build_raw(body=html, content_type="text/html; charset=utf-8"))
    assert "Hello" in msg.body
    assert "<p>" not in msg.body
    assert "color:red" not in msg.body


def test_plain_part_wins_over_html():
    raw = (
        b"From: a@b.com\nTo: " + OWN.encode() + b"\nSubject: both\n"
        b'MIME-Version: 1.0\nContent-Type: multipart/alternative; boundary="XX"\n\n'
        b"--XX\nContent-Type: text/plain\n\nplain wins\n"
        b"--XX\nContent-Type: text/html\n\n<p>html loses</p>\n--XX--\n"
    )
    msg = parse_message(raw)
    assert "plain wins" in msg.body
    assert "html loses" not in msg.body


def test_attachment_is_skipped():
    raw = (
        b"From: a@b.com\nTo: " + OWN.encode() + b"\nSubject: with attachment\n"
        b'MIME-Version: 1.0\nContent-Type: multipart/mixed; boundary="YY"\n\n'
        b"--YY\nContent-Type: text/plain\n\nsee attached\n"
        b'--YY\nContent-Type: application/pdf\nContent-Disposition: attachment; filename="a.pdf"\n\n'
        b"%PDF-1.4 binary junk\n--YY--\n"
    )
    msg = parse_message(raw)
    assert "see attached" in msg.body
    assert "binary junk" not in msg.body


def test_header_helpers():
    msg = parse_message(
        build_raw(
            subject="Re: thread",
            extra_headers={
                "List-Unsubscribe": "<mailto:unsub@list.com>, <https://list.com/u>",
                "In-Reply-To": "<abc@x>",
            },
        )
    )
    assert msg.clean_subject == "thread"
    assert msg.is_bulk is True
    assert msg.unsubscribe_target == "https://list.com/u"
    assert msg.is_thread_reply is True


def test_mailto_only_unsubscribe():
    msg = parse_message(
        build_raw(extra_headers={"List-Unsubscribe": "<mailto:leave@list.com>"})
    )
    assert msg.unsubscribe_target == "mailto:leave@list.com"


def test_html_to_text_handles_broken_markup():
    assert "hi" in html_to_text("<p>hi<div><span>")

def test_extract_body_limits_length():
    msg = email_module.message_from_bytes(build_raw(body="x" * 9000))
    assert len(extract_body(msg, limit=100)) == 100


def test_fetch_from_fake_connection():
    conn = FakeIMAP({"INBOX": {b"1": build_raw(subject="one"), b"2": build_raw(subject="two")}})
    messages = fetch_from(conn, "INBOX", date.today() - timedelta(days=7))
    assert len(messages) == 2
    assert {m.subject for m in messages} == {"one", "two"}
    assert all(m.folder == "INBOX" for m in messages)


def test_fetch_from_respects_limit():
    conn = FakeIMAP({"INBOX": {b"1": build_raw(subject="one"), b"2": build_raw(subject="two")}})
    assert len(fetch_from(conn, "INBOX", date.today(), limit=1)) == 1


def test_fetch_from_missing_folder_raises():
    with pytest.raises(FolderError):
        fetch_from(FakeIMAP({}), "Archive", date.today())


def test_fetch_from_skips_unreadable_message():
    conn = FakeIMAP({"INBOX": {b"1": build_raw(subject="one"), b"2": b""}})
    conn.fail_uids = {b"2"}
    messages = fetch_from(conn, "INBOX", date.today() - timedelta(days=1))
    assert [m.subject for m in messages] == ["one"]


def test_fixture_mailbox_roundtrip(tmp_path):
    (tmp_path / "a.eml").write_bytes(build_raw(subject="fixture one"))
    (tmp_path / "b.eml").write_bytes(build_raw(subject="fixture two"))
    box = FixtureMailbox(str(tmp_path))
    box.connect()
    assert box.list_folders() == ["INBOX"]
    messages = box.fetch("INBOX", date.today() - timedelta(days=2))
    assert len(messages) == 2
    box.add_keyword("a", "EmailManager/bills")
    box.move("b", "EmailManager/Newsletters")
    assert box.actions == [
        {"uid": "a", "action": "label", "target": "EmailManager/bills"},
        {"uid": "b", "action": "move", "target": "EmailManager/Newsletters"},
    ]


def test_fixture_mailbox_rejects_missing_dir(tmp_path):
    with pytest.raises(ConnectionError):
        FixtureMailbox(str(tmp_path / "nope")).connect()


def test_bad_login_raises_auth_error(monkeypatch):
    import imaplib

    import email_manager.imap_client as module

    class Refusing:
        def __init__(self, *args, **kwargs):
            pass

        def login(self, user, password):
            raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")

    monkeypatch.setattr(module.imaplib, "IMAP4_SSL", Refusing)
    box = module.ImapMailbox(module.ImapConfig(host="h", username="u"), "wrong")
    with pytest.raises(module.AuthError) as excinfo:
        box.connect()
    assert "app password" in str(excinfo.value)


def test_unreachable_server_raises_connection_error(monkeypatch):
    import email_manager.imap_client as module

    def refuse(*args, **kwargs):
        raise OSError("Connection refused")

    monkeypatch.setattr(module.imaplib, "IMAP4_SSL", refuse)
    box = module.ImapMailbox(module.ImapConfig(host="127.0.0.1", port=1, username="u"), "pw")
    with pytest.raises(module.ConnectionError):
        box.connect()
