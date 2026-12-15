"""Config loading, defaults and validation for Email Manager."""

from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


class ConfigError(Exception):
    """Raised when the config file is missing, malformed or incomplete."""


DEFAULT_RULES: Dict[str, Any] = {
    "own_addresses": [],
    "vip_senders": [],
    "ignore_senders": [],
    "bill_keywords": [
        "invoice", "amount due", "payment due", "due date", "total due",
        "statement", "autopay", "auto-pay", "renewal", "subscription",
        "minimum due", "outstanding", "emi", "billing", "pay now",
    ],
    "notification_keywords": [
        "receipt", "order confirmation", "your order", "shipped",
        "out for delivery", "tracking", "verification code", "one-time code",
        "otp", "security alert", "password", "sign-in", "ticket",
        "booking confirmed", "itinerary", "application received", "appointment",
        "registered successfully", "delivered",
    ],
    "newsletter_keywords": [
        "newsletter", "webinar", "sale", "% off", "discount", "offer ends",
        "digest", "weekly roundup", "new arrivals", "limited time",
    ],
    "reply_keywords": [
        "can you", "could you", "please send", "please confirm", "let me know",
        "are you available", "do you have", "waiting for your", "need your",
        "your thoughts", "rsvp", "confirm your attendance",
    ],
}

DEFAULT_CONFIG: Dict[str, Any] = {
    "imap": {
        "host": "",
        "port": 993,
        "ssl": True,
        "username": "",
        "password_env": "EMAIL_MANAGER_PASSWORD",
        "folder": "INBOX",
        "timeout": 30,
        "max_messages": 500,
        "mock_dir": "",
    },
    "window": {"since_days": 7},
    "rules": DEFAULT_RULES,
    "llm": {
        "enabled": False,
        "provider": "ollama",
        "base_url": "http://localhost:11434",
        "model": "llama3.1",
        "timeout": 20,
    },
    "digest": {
        "max_items_per_section": 8,
        "title": "Email Manager digest",
    },
    "apply": {
        "mode": "label",
        "keyword_prefix": "EmailManager",
        "folders": {
            "bills": "EmailManager/Bills",
            "newsletters": "EmailManager/Newsletters",
        },
    },
    "store": {"path": "~/.email-manager/email-manager.db"},
    "logging": {"path": "~/.email-manager/email-manager.log", "level": "INFO"},
}


@dataclass
class ImapConfig:
    host: str
    port: int = 993
    ssl: bool = True
    username: str = ""
    password_env: str = "EMAIL_MANAGER_PASSWORD"
    folder: str = "INBOX"
    timeout: int = 30
    max_messages: int = 500
    mock_dir: str = ""

    def password(self) -> str:
        value = os.environ.get(self.password_env, "")
        if not value:
            raise ConfigError(
                f"Environment variable {self.password_env} is not set. "
                f"Export your IMAP app password first, for example: "
                f"export {self.password_env}='xxxx xxxx xxxx xxxx'"
            )
        return value


@dataclass
class LlmConfig:
    enabled: bool = False
    provider: str = "ollama"
    base_url: str = "http://localhost:11434"
    model: str = "llama3.1"
    timeout: int = 20


@dataclass
class Config:
    imap: ImapConfig
    rules: Dict[str, Any] = field(default_factory=lambda: copy.deepcopy(DEFAULT_RULES))
    llm: LlmConfig = field(default_factory=LlmConfig)
    since_days: int = 7
    max_items_per_section: int = 8
    digest_title: str = "Email Manager digest"
    apply_mode: str = "label"
    keyword_prefix: str = "EmailManager"
    apply_folders: Dict[str, str] = field(default_factory=dict)
    store_path: str = "~/.email-manager/email-manager.db"
    log_path: str = "~/.email-manager/email-manager.log"
    log_level: str = "INFO"
    path: Optional[str] = None

    @property
    def own_addresses(self) -> List[str]:
        explicit = [a.lower() for a in self.rules.get("own_addresses", [])]
        if self.imap.username and self.imap.username.lower() not in explicit:
            explicit.append(self.imap.username.lower())
        return explicit

    def resolved_store_path(self) -> str:
        return str(Path(self.store_path).expanduser())

    def resolved_log_path(self) -> str:
        return str(Path(self.log_path).expanduser())


def _merged(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Recursive dict merge: lists in the override replace, they do not append."""
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merged(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def example_config() -> Dict[str, Any]:
    """Starter config with placeholders a user has to replace."""
    raw = copy.deepcopy(DEFAULT_CONFIG)
    raw["imap"]["host"] = "imap.gmail.com"
    raw["imap"]["username"] = "you@example.com"
    return raw


def write_example(path: str) -> str:
    target = Path(path).expanduser()
    if target.exists():
        raise ConfigError(f"{target} already exists; not overwriting")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(example_config(), indent=2) + "\n", encoding="utf-8")
    return str(target)


def load_config(path: str) -> Config:
    target = Path(path).expanduser()
    if not target.exists():
        raise ConfigError(
            f"Config file not found: {target}. Run 'email-manager --init' to create one."
        )
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{target} is not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"{target} must contain a JSON object")
    return parse_config(raw, path=str(target))


def parse_config(raw: Dict[str, Any], path: Optional[str] = None) -> Config:
    merged = _merged(DEFAULT_CONFIG, raw)
    imap_raw = merged.get("imap") or {}
    if not isinstance(imap_raw, dict):
        raise ConfigError("'imap' must be an object")
    host = str(imap_raw.get("host") or "").strip()
    username = str(imap_raw.get("username") or "").strip()
    if not host:
        raise ConfigError("'imap.host' is required")
    if not username:
        raise ConfigError("'imap.username' is required")
    try:
        port = int(imap_raw.get("port", 993))
    except (TypeError, ValueError) as exc:
        raise ConfigError("'imap.port' must be a number") from exc
    if not 1 <= port <= 65535:
        raise ConfigError("'imap.port' must be between 1 and 65535")

    rules = merged.get("rules") or {}
    if not isinstance(rules, dict):
        raise ConfigError("'rules' must be an object")
    for key in ("bill_keywords", "notification_keywords", "newsletter_keywords",
                "reply_keywords", "vip_senders", "ignore_senders", "own_addresses"):
        value = rules.get(key, [])
        if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
            raise ConfigError(f"'rules.{key}' must be a list of strings")

    llm_raw = merged.get("llm") or {}
    if not isinstance(llm_raw, dict):
        raise ConfigError("'llm' must be an object")
    provider = str(llm_raw.get("provider", "ollama")).lower()
    if provider not in ("ollama", "openai"):
        raise ConfigError("'llm.provider' must be 'ollama' or 'openai'")

    apply_raw = merged.get("apply") or {}
    apply_mode = str(apply_raw.get("mode", "label")).lower()
    if apply_mode not in ("label", "move"):
        raise ConfigError("'apply.mode' must be 'label' or 'move'")

    window = merged.get("window") or {}
    try:
        since_days = int(window.get("since_days", 7))
    except (TypeError, ValueError) as exc:
        raise ConfigError("'window.since_days' must be a number") from exc
    if since_days < 0:
        raise ConfigError("'window.since_days' cannot be negative")

    digest_raw = merged.get("digest") or {}
    try:
        max_items = int(digest_raw.get("max_items_per_section", 8))
    except (TypeError, ValueError) as exc:
        raise ConfigError("'digest.max_items_per_section' must be a number") from exc

    store_raw = merged.get("store") or {}
    log_raw = merged.get("logging") or {}

    return Config(
        imap=ImapConfig(
            host=host,
            port=port,
            ssl=bool(imap_raw.get("ssl", True)),
            username=username,
            password_env=str(imap_raw.get("password_env", "EMAIL_MANAGER_PASSWORD")),
            folder=str(imap_raw.get("folder", "INBOX")),
            timeout=int(imap_raw.get("timeout", 30)),
            max_messages=int(imap_raw.get("max_messages", 500)),
            mock_dir=str(imap_raw.get("mock_dir") or ""),
        ),
        rules=rules,
        llm=LlmConfig(
            enabled=bool(llm_raw.get("enabled", False)),
            provider=provider,
            base_url=str(llm_raw.get("base_url", "http://localhost:11434")),
            model=str(llm_raw.get("model", "llama3.1")),
            timeout=int(llm_raw.get("timeout", 20)),
        ),
        since_days=since_days,
        max_items_per_section=max(1, max_items),
        digest_title=str(digest_raw.get("title", "Email Manager digest")),
        apply_mode=apply_mode,
        keyword_prefix=str(apply_raw.get("keyword_prefix", "EmailManager")),
        apply_folders={str(k): str(v) for k, v in (apply_raw.get("folders") or {}).items()},
        store_path=str(store_raw.get("path", "~/.email-manager/email-manager.db")),
        log_path=str(log_raw.get("path", "~/.email-manager/email-manager.log")),
        log_level=str(log_raw.get("level", "INFO")).upper(),
        path=path,
    )
