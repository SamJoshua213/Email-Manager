"""Optional local-model hook. Off by default; rules stay the source of truth."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from . import BUCKETS
from .config import LlmConfig
from .models import Message

log = logging.getLogger(__name__)

PROMPT = (
    "You sort email. Reply with exactly one of these labels and nothing else: "
    "needs_reply, bills, notifications, newsletters, other.\n"
    "needs_reply = a person wants an answer from me.\n"
    "bills = money owed or paid, invoices, statements.\n"
    "notifications = receipts, shipping, codes, bookings, alerts.\n"
    "newsletters = bulk mail, marketing, digests.\n"
    "other = none of the above.\n\n"
    "From: {sender}\nSubject: {subject}\nBody:\n{body}\n\nLabel:"
)


def _post(url: str, payload: Dict[str, Any], timeout: int) -> Dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8", "replace"))


def parse_label(raw: str) -> Optional[str]:
    text = (raw or "").strip().lower()
    for bucket in BUCKETS:
        if bucket in text:
            return bucket
    return None


def refine(message: Message, cfg: LlmConfig, current: str = "other") -> Optional[str]:
    """Ask the local model for a second opinion. Returns None when unusable."""
    if not cfg.enabled:
        return None
    prompt = PROMPT.format(
        sender=message.from_addr or "unknown",
        subject=message.clean_subject,
        body=(message.body or "")[:1200],
    )
    try:
        if cfg.provider == "ollama":
            result = _post(
                cfg.base_url.rstrip("/") + "/api/generate",
                {"model": cfg.model, "prompt": prompt, "stream": False},
                cfg.timeout,
            )
            label = parse_label(result.get("response", ""))
        else:
            result = _post(
                cfg.base_url.rstrip("/") + "/v1/chat/completions",
                {
                    "model": cfg.model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0,
                    "max_tokens": 8,
                },
                cfg.timeout,
            )
            choices: List[Dict[str, Any]] = result.get("choices") or []
            content = ""
            if choices:
                content = (choices[0].get("message") or {}).get("content", "")
            label = parse_label(content)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError) as exc:
        log.warning("llm hook unavailable (%s); keeping rule result %r", exc, current)
        return None
    if label and label != current:
        log.info("llm hook overrode %r -> %r for %r", current, label, message.clean_subject)
        return label
    return None
