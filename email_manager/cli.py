"""Command line interface for Email Manager."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from . import __version__
from .classify import Classification, classify
from .config import Config, ConfigError, load_config, write_example
from .digest import Digest, build_digest, render_markdown, render_text
from .fixture import FixtureMailbox
from .imap_client import (
    AuthError,
    ConnectionError,
    FolderError,
    ImapMailbox,
    MailError,
)
from .llm import refine
from .store import Store

DEFAULT_CONFIG = "~/.email-manager/config.json"

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_CONFIG = 2
EXIT_AUTH = 3
EXIT_CONNECTION = 4
EXIT_FOLDER = 5

log = logging.getLogger("email_manager")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="email-manager",
        description="Read an IMAP inbox, sort it into buckets, and print one short digest.",
    )
    parser.add_argument("--config", default=DEFAULT_CONFIG, help="config file path")
    parser.add_argument("--init", action="store_true", help="write a starter config file")
    parser.add_argument("--test-connection", action="store_true", help="log in and list folders")
    parser.add_argument("--digest", action="store_true", help="produce the digest (default action)")
    parser.add_argument("--stats", action="store_true", help="show what the local store has seen")
    parser.add_argument("--since", help="window in days (7) or an ISO date (2025-12-01)")
    parser.add_argument("--folder", help="folder to read (default from config)")
    parser.add_argument("--apply", action="store_true", help="label or move messages in the mailbox")
    parser.add_argument("--dry-run", action="store_true", help="with --apply, show the plan only")
    parser.add_argument("--out", help="also write the digest to this file")
    parser.add_argument("--json", action="store_true", help="print a JSON summary instead of the digest")
    parser.add_argument("--no-store", action="store_true", help="do not touch the SQLite store")
    parser.add_argument("--verbose", "-v", action="store_true", help="debug logging to stderr")
    parser.add_argument("--version", action="version", version=f"email-manager {__version__}")
    return parser


def setup_logging(cfg: Optional[Config], verbose: bool = False) -> None:
    handlers: List[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if cfg is not None:
        try:
            log_path = Path(cfg.resolved_log_path())
            log_path.parent.mkdir(parents=True, exist_ok=True)
            handlers.append(logging.FileHandler(log_path, encoding="utf-8"))
        except OSError as exc:  # unwritable log path must not stop the run
            print(f"warning: could not open log file: {exc}", file=sys.stderr)
    level = logging.DEBUG if verbose else getattr(logging, (cfg.log_level if cfg else "INFO"), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )


def resolve_since(value: Optional[str], default_days: int) -> date:
    today = date.today()
    if not value:
        return today - timedelta(days=default_days)
    text = str(value).strip()
    if text.isdigit():
        return today - timedelta(days=int(text))
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ConfigError(
            f"--since must be a number of days or an ISO date like 2025-12-01, got {value!r}"
        ) from exc


def plan_actions(digest: Digest, cfg: Config) -> List[Dict[str, Any]]:
    """Work out what --apply would do, without doing it."""
    plan: List[Dict[str, Any]] = []
    for item in digest.new_items:
        bucket = item.classification.bucket
        if bucket in ("needs_reply", "other"):
            continue
        if cfg.apply_mode == "move":
            destination = cfg.apply_folders.get(bucket)
            if not destination:
                continue
            plan.append(
                {
                    "uid": item.message.uid,
                    "subject": item.subject,
                    "bucket": bucket,
                    "action": "move",
                    "target": destination,
                }
            )
        else:
            plan.append(
                {
                    "uid": item.message.uid,
                    "subject": item.subject,
                    "bucket": bucket,
                    "action": "label",
                    "target": f"{cfg.keyword_prefix}/{bucket.replace('_', '-')}",
                }
            )
    return plan


def render_plan(plan: Sequence[Dict[str, Any]]) -> str:
    if not plan:
        return "Nothing to apply: no new messages outside the reply bucket."
    lines = [f"{len(plan)} message(s) would change:"]
    for entry in plan:
        lines.append(f"  [{entry['action']:>5}] {entry['bucket']:<14} {entry['subject'][:60]}")
        lines.append(f"          -> {entry['target']}")
    return "\n".join(lines)


def execute_plan(mailbox: Any, plan: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    applied, failed = 0, []
    for entry in plan:
        try:
            if entry["action"] == "move":
                mailbox.move(entry["uid"], entry["target"])
            else:
                mailbox.add_keyword(entry["uid"], entry["target"])
            applied += 1
        except MailError as exc:
            log.warning("apply failed for %s: %s", entry["subject"], exc)
            failed.append({"subject": entry["subject"], "error": str(exc)})
    return {"applied": applied, "failed": failed}


def make_mailbox(cfg: Config):
    """Live IMAP normally, or an offline .eml replay when imap.mock_dir is set."""
    if cfg.imap.mock_dir:
        log.info("offline replay from %s", cfg.imap.mock_dir)
        return FixtureMailbox(cfg.imap.mock_dir)
    return ImapMailbox(cfg.imap, cfg.imap.password())


def run_digest(args: argparse.Namespace, cfg: Config) -> int:
    folder = args.folder or cfg.imap.folder
    since = resolve_since(args.since, cfg.since_days)

    # A dry run must not consume the "new" state it is previewing.
    quiet_state = args.no_store or args.dry_run
    store: Optional[Store] = None if quiet_state else Store(cfg.resolved_store_path())
    run_id = store.start_run(folder) if store else None

    mailbox = make_mailbox(cfg)
    mailbox.connect()
    try:
        messages = mailbox.fetch(folder, since, limit=cfg.imap.max_messages)
        log.info("fetched %d message(s) from %s since %s", len(messages), folder, since)

        classifications: List[Classification] = []
        for msg in messages:
            cls = classify(msg, cfg.rules, cfg.own_addresses)
            if cfg.llm.enabled:
                override = refine(msg, cfg.llm, cls.bucket)
                if override:
                    cls = replace(cls, bucket=override, source="llm")
            classifications.append(cls)

        known = store.known_keys([m.key for m in messages]) if store else []
        digest = build_digest(
            messages,
            classifications,
            known_keys=known,
            own_addresses=cfg.own_addresses,
            folder=folder,
            since=since,
            max_items=cfg.max_items_per_section,
            title=cfg.digest_title,
        )

        plan = plan_actions(digest, cfg) if args.apply else []
        applied = {"applied": 0, "failed": []}
        if args.apply:
            if args.dry_run:
                print(render_plan(plan))
                print()
            else:
                applied = execute_plan(mailbox, plan)
                print(f"applied {applied['applied']} change(s), {len(applied['failed'])} failed\n")
    finally:
        mailbox.close()

    markdown = render_markdown(digest)
    text = render_text(digest)
    if args.out:
        out_path = Path(args.out).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(markdown, encoding="utf-8")
        log.info("digest written to %s", out_path)

    if store:
        store.record_many(list(zip(messages, classifications)))
        if run_id is not None:
            store.finish_run(run_id, digest.scanned, digest.new_count, applied["applied"])

    if args.json:
        print(
            json.dumps(
                {
                    "folder": folder,
                    "since": since.isoformat(),
                    "scanned": digest.scanned,
                    "new": digest.new_count,
                    "already_reported": digest.already_reported,
                    "counts": digest.counts,
                    "sections": {k: len(v) for k, v in digest.sections.items()},
                    "unsubscribe_candidates": digest.unsubscribe,
                    "applied": applied["applied"],
                },
                indent=2,
            )
        )
    else:
        print(markdown if args.digest or not args.json else text)
    if store:
        store.close()
    return EXIT_OK


def run_stats(cfg: Config) -> int:
    store = Store(cfg.resolved_store_path())
    stats = store.stats()
    print(f"Store: {stats['db_path']}")
    print(f"Messages remembered: {stats['messages']}")
    for bucket, count in sorted(stats["by_bucket"].items()):
        print(f"  {bucket:<16}{count}")
    print(f"Runs recorded: {stats['runs']}")
    last = stats["last_run"]
    if last:
        print(
            f"Last run: {last.get('finished_at') or last.get('started_at')} "
            f"folder={last.get('folder')} scanned={last.get('scanned')} new={last.get('new_count')}"
        )
    candidates = store.unsubscribe_candidates(5)
    if candidates:
        print("Top unsubscribe candidates:")
        for row in candidates:
            print(f"  {row['sender']}: {row['count']}")
    store.close()
    return EXIT_OK


def run_test_connection(cfg: Config) -> int:
    mailbox = make_mailbox(cfg)
    mailbox.connect()
    try:
        folders = mailbox.list_folders()
        print(f"Connected to {cfg.imap.host}:{cfg.imap.port} as {cfg.imap.username}")
        print(f"{len(folders)} folder(s):")
        for name in folders[:20]:
            print(f"  {name}")
        messages = mailbox.fetch(cfg.imap.folder, date.today() - timedelta(days=cfg.since_days), limit=1)
        print(f"Read test on {cfg.imap.folder}: {len(messages)} message(s) parsed")
    finally:
        mailbox.close()
    return EXIT_OK


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.init:
        try:
            path = write_example(args.config)
        except ConfigError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return EXIT_CONFIG
        print(f"Wrote starter config to {path}")
        print("Next: fill in imap.host, imap.username, then export your app password:")
        print("  export EMAIL_MANAGER_PASSWORD='your app password'")
        print("  email-manager --test-connection")
        return EXIT_OK

    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        setup_logging(None, args.verbose)
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_CONFIG

    setup_logging(cfg, args.verbose)

    try:
        if args.stats:
            return run_stats(cfg)
        if args.test_connection:
            return run_test_connection(cfg)
        return run_digest(args, cfg)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    except AuthError as exc:
        print(f"login failed: {exc}", file=sys.stderr)
        return EXIT_AUTH
    except FolderError as exc:
        print(f"folder error: {exc}", file=sys.stderr)
        return EXIT_FOLDER
    except ConnectionError as exc:
        print(f"connection failed: {exc}", file=sys.stderr)
        return EXIT_CONNECTION
    except MailError as exc:
        print(f"mailbox error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
