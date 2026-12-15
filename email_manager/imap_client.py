"""IMAP fetching and RFC822 parsing, built on stdlib imaplib and email."""

from __future__ import annotations

import imaplib
import logging
import socket
import ssl as ssl_module
from datetime import date
from email import message_from_bytes
from email.header import decode_header, make_header
from email.utils import getaddresses
from email.message import Message as EmailMessage
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional

from .config import ImapConfig
from .models import Message, parse_addresses, parse_date

log = logging.getLogger(__name__)


class MailError(Exception):
    """Base error for anything that goes wrong talking to the mailbox."""


class AuthError(MailError):
    """Bad username or app password."""


class ConnectionError(MailError):  # noqa: A001 - deliberately shadows the builtin
    """Could not reach the server at all."""


class FolderError(MailError):
    """The folder does not exist or cannot be opened."""


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "head", "title"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.chunks: List[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in self.SKIP:
            self._skip_depth += 1
        elif tag in ("br", "p", "div", "tr", "li"):
            self.chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP and self._skip_depth:
            self._skip_depth -= 1
        elif tag in ("p", "div", "tr", "li"):
            self.chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth and data.strip():
            self.chunks.append(data.strip() + " ")

    def text(self) -> str:
        raw = "".join(self.chunks)
        lines = [" ".join(line.split()) for line in raw.splitlines()]
        return "\n".join(line for line in lines if line)


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # malformed markup should never kill a run
        return html
    return parser.text()


def decode_header_value(raw: Optional[str]) -> str:
    if not raw:
        return ""
    try:
        return str(make_header(decode_header(raw)))
    except (UnicodeDecodeError, LookupError, ValueError):
        return raw


def _part_text(part: EmailMessage) -> str:
    payload = part.get_payload(decode=True)
    if payload is None:
        return ""
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, errors="replace")
    except (LookupError, TypeError):
        return payload.decode("utf-8", errors="replace")


def extract_body(msg: EmailMessage, limit: int = 6000) -> str:
    """Prefer text/plain; fall back to a stripped text/html part."""
    plain: List[str] = []
    html: List[str] = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype = (part.get_content_type() or "").lower()
        disposition = (part.get("Content-Disposition") or "").lower()
        if "attachment" in disposition:
            continue
        if ctype == "text/plain":
            plain.append(_part_text(part))
        elif ctype == "text/html":
            html.append(html_to_text(_part_text(part)))
    body = "\n".join(chunk for chunk in plain if chunk.strip())
    if not body.strip():
        body = "\n".join(chunk for chunk in html if chunk.strip())
    return body[:limit]


def parse_message(raw: bytes, folder: str = "INBOX", uid: str = "0") -> Message:
    msg = message_from_bytes(raw)
    headers: Dict[str, str] = {}
    for name, value in msg.items():
        key = name.lower()
        if key not in headers:
            headers[key] = decode_header_value(value)
    from_pairs = parse_addresses(msg.get("From", ""))
    display_name = ""
    for name, addr in getaddresses([msg.get("From", "") or ""]):
        if addr:
            display_name = decode_header_value(name).strip().strip('"')
            break
    return Message(
        uid=str(uid),
        folder=folder,
        message_id=(msg.get("Message-ID") or "").strip(),
        subject=decode_header_value(msg.get("Subject", "")),
        from_name=display_name,
        from_addr=from_pairs[0] if from_pairs else "",
        to_addrs=parse_addresses(msg.get("To", "")),
        cc_addrs=parse_addresses(msg.get("Cc", "")),
        date=parse_date(msg.get("Date")),
        body=extract_body(msg),
        headers=headers,
        size=len(raw),
    )


def _fetch_payload(items: Any) -> Optional[bytes]:
    for item in items or []:
        if isinstance(item, tuple) and len(item) > 1 and isinstance(item[1], bytes):
            return item[1]
    return None


def fetch_from(
    conn: Any,
    folder: str,
    since: date,
    limit: int = 500,
    logger: Optional[logging.Logger] = None,
) -> List[Message]:
    """Fetch messages newer than ``since`` from ``folder``.

    ``conn`` is anything with imaplib's shape (select/uid), which is what the
    tests hand it.
    """
    logger = logger or log
    try:
        status, _ = conn.select(folder, readonly=True)
    except Exception as exc:  # noqa: BLE001 - imaplib raises bare exceptions
        raise FolderError(f"could not open folder {folder!r}: {exc}") from exc
    if status != "OK":
        raise FolderError(f"could not open folder {folder!r} (server said {status})")

    criteria = f"(SINCE {since.strftime('%d-%b-%Y')})"
    status, data = conn.uid("search", criteria)
    if status != "OK":
        raise MailError(f"search failed in {folder!r}: {status}")
    raw_uids = data[0] if data and data[0] else b""
    uids = raw_uids.split() if isinstance(raw_uids, bytes) else []
    if limit and len(uids) > limit:
        logger.info("folder %s has %d matches, keeping newest %d", folder, len(uids), limit)
        uids = uids[-limit:]

    messages: List[Message] = []
    for uid in uids:
        try:
            status, payload = conn.uid("fetch", uid, "(RFC822)")
        except Exception as exc:  # noqa: BLE001
            logger.warning("fetch failed for uid %s: %s", uid, exc)
            continue
        if status != "OK":
            logger.warning("fetch returned %s for uid %s", status, uid)
            continue
        raw = _fetch_payload(payload)
        if not raw:
            logger.warning("empty body for uid %s", uid)
            continue
        try:
            messages.append(parse_message(raw, folder=folder, uid=uid.decode("ascii", "replace")))
        except Exception as exc:  # noqa: BLE001 - one bad message must not stop the run
            logger.warning("could not parse uid %s: %s", uid, exc)
    return messages


class ImapMailbox:
    """Thin, read-only wrapper over imaplib with explicit error types."""

    def __init__(self, cfg: ImapConfig, password: str, logger: Optional[logging.Logger] = None):
        self.cfg = cfg
        self._password = password
        self.log = logger or log
        self.conn: Optional[imaplib.IMAP4] = None

    def connect(self) -> None:
        try:
            if self.cfg.ssl:
                self.conn = imaplib.IMAP4_SSL(
                    self.cfg.host, self.cfg.port, timeout=self.cfg.timeout
                )
            else:
                self.conn = imaplib.IMAP4(
                    self.cfg.host, self.cfg.port, timeout=self.cfg.timeout
                )
        except (socket.timeout, TimeoutError) as exc:
            raise ConnectionError(
                f"timed out connecting to {self.cfg.host}:{self.cfg.port} after "
                f"{self.cfg.timeout}s"
            ) from exc
        except ssl_module.SSLError as exc:
            raise ConnectionError(f"TLS handshake with {self.cfg.host} failed: {exc}") from exc
        except (OSError, imaplib.IMAP4.error) as exc:
            raise ConnectionError(
                f"could not connect to {self.cfg.host}:{self.cfg.port}: {exc}"
            ) from exc
        try:
            self.conn.login(self.cfg.username, self._password)
        except imaplib.IMAP4.error as exc:
            raise AuthError(
                f"login rejected for {self.cfg.username}. For Gmail and Outlook you "
                f"must use an app password, not your normal account password. ({exc})"
            ) from exc
        except (socket.timeout, TimeoutError) as exc:
            raise ConnectionError(f"login timed out: {exc}") from exc

    def close(self) -> None:
        if not self.conn:
            return
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001 - closing a dead connection is fine
            pass
        try:
            self.conn.logout()
        except Exception:  # noqa: BLE001
            pass
        self.conn = None

    def __enter__(self) -> "ImapMailbox":
        self.connect()
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def list_folders(self) -> List[str]:
        if not self.conn:
            raise MailError("not connected")
        status, data = self.conn.list()
        if status != "OK":
            raise MailError(f"LIST failed: {status}")
        names = []
        for item in data or []:
            if not isinstance(item, bytes):
                continue
            text = item.decode("utf-8", "replace")
            names.append(text.rsplit(' "." ', 1)[-1].strip('"') if ' "." ' in text else text)
        return names

    def fetch(self, folder: str, since: date, limit: Optional[int] = None) -> List[Message]:
        if not self.conn:
            raise MailError("not connected")
        return fetch_from(
            self.conn, folder, since, limit=limit or self.cfg.max_messages, logger=self.log
        )

    def add_keyword(self, uid: str, keyword: str) -> None:
        if not self.conn:
            raise MailError("not connected")
        status, _ = self.conn.uid("store", uid, "+FLAGS", f"({keyword})")
        if status != "OK":
            raise MailError(f"could not label uid {uid} with {keyword}: {status}")

    def move(self, uid: str, destination: str) -> None:
        if not self.conn:
            raise MailError("not connected")
        status, _ = self.conn.uid("copy", uid, destination)
        if status != "OK":
            raise MailError(f"could not copy uid {uid} to {destination}: {status}")
        status, _ = self.conn.uid("store", uid, "+FLAGS", "(\\Deleted)")
        if status != "OK":
            raise MailError(f"could not delete uid {uid} after copy: {status}")
