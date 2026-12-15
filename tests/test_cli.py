"""End-to-end CLI tests against an offline .eml mailbox."""

from __future__ import annotations

import json

import pytest
from conftest import OWN, build_raw

from email_manager.cli import EXIT_CONFIG, EXIT_OK, main, resolve_since


def write_mailbox(directory, count=6):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "01-reply.eml").write_bytes(
        build_raw(subject="Can you confirm Thursday?", from_name="Anand Rao",
                  from_addr="anand@vit.ac.in", body="Can you confirm Thursday 4pm?")
    )
    (directory / "02-bill.eml").write_bytes(
        build_raw(subject="Your Airtel bill", from_addr="billing@airtel.in",
                  body="Amount due Rs 749 by 22 Dec 2026.")
    )
    (directory / "03-receipt.eml").write_bytes(
        build_raw(subject="Your receipt", from_addr="no-reply@shop.com",
                  body="Receipt for Rs 200")
    )
    (directory / "04-news.eml").write_bytes(
        build_raw(subject="Weekly newsletter", from_addr="news@list.com",
                  body="Sale this week",
                  extra_headers={"List-Unsubscribe": "<https://list.com/u>"})
    )
    (directory / "05-sent.eml").write_bytes(
        build_raw(subject="Re: internship", from_name="Sam", from_addr=OWN,
                  to="suresh@techcorp.com", body="Attached, thanks")
    )
    for index in range(count - 5):
        (directory / f"9{index}.eml").write_bytes(
            build_raw(subject=f"Filler {index}", from_addr=f"f{index}@x.com",
                      body="nothing to see")
        )


@pytest.fixture
def config_file(tmp_path):
    mailbox = tmp_path / "mailbox"
    write_mailbox(mailbox)
    config = {
        "imap": {"host": "imap.example.com", "username": OWN,
                 "mock_dir": str(mailbox)},
        "store": {"path": str(tmp_path / "state.db")},
        "logging": {"path": str(tmp_path / "run.log"), "level": "WARNING"},
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return str(path)


def test_digest_end_to_end(config_file, capsys):
    assert main(["--config", config_file, "--digest"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "Email Manager digest" in out
    assert "Scanned **6**" in out
    assert "Anand Rao" in out
    assert "Do today" in out
    assert "Waiting on someone else" in out


def test_second_run_reports_nothing_new(config_file, capsys):
    assert main(["--config", config_file, "--digest"]) == EXIT_OK
    capsys.readouterr()
    assert main(["--config", config_file, "--digest"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "**0 new**" in out
    assert "6 already reported" in out


def test_json_summary(config_file, capsys):
    assert main(["--config", config_file, "--json"]) == EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert payload["scanned"] == 6
    assert payload["new"] == 6
    assert payload["counts"]["needs_reply"] >= 1
    assert payload["sections"]["waiting"] == 1


def test_apply_dry_run_prints_plan(config_file, capsys):
    assert main(["--config", config_file, "--digest", "--apply", "--dry-run"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "message(s) would change" in out
    assert "EmailManager/" in out


def test_apply_uses_fixture_actions(config_file, capsys):
    from email_manager import cli as cli_module

    captured = {}

    class Spy(cli_module.FixtureMailbox):
        def connect(self):
            super().connect()
            captured["box"] = self

    cli_module.FixtureMailbox = Spy
    try:
        assert main(["--config", config_file, "--digest", "--apply"]) == EXIT_OK
    finally:
        cli_module.FixtureMailbox = Spy  # leave patched inside this process only
    out = capsys.readouterr().out
    assert "applied" in out


def test_stats_after_run(config_file, capsys):
    main(["--config", config_file, "--digest"])
    capsys.readouterr()
    assert main(["--config", config_file, "--stats"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "Messages remembered: 6" in out
    assert "Runs recorded: 1" in out


def test_out_file_written(config_file, tmp_path, capsys):
    target = tmp_path / "digest.md"
    assert main(["--config", config_file, "--digest", "--out", str(target)]) == EXIT_OK
    assert target.exists()
    assert "Email Manager digest" in target.read_text(encoding="utf-8")


def test_bad_since_value(config_file, capsys):
    assert main(["--config", config_file, "--digest", "--since", "last-week"]) == EXIT_CONFIG
    assert "ISO date" in capsys.readouterr().err


def test_missing_config_file(tmp_path, capsys):
    assert main(["--config", str(tmp_path / "nope.json")]) == EXIT_CONFIG
    assert "--init" in capsys.readouterr().err


def test_init_writes_config(tmp_path, capsys):
    target = tmp_path / "fresh.json"
    assert main(["--config", str(target), "--init"]) == EXIT_OK
    assert target.exists()
    assert "EMAIL_MANAGER_PASSWORD" in capsys.readouterr().out


def test_test_connection_on_mock(config_file, capsys):
    assert main(["--config", config_file, "--test-connection"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "Connected to imap.example.com" in out
    assert "INBOX" in out


def test_resolve_since_days_and_date():
    from datetime import date, timedelta

    assert resolve_since("3", 7) == date.today() - timedelta(days=3)
    assert resolve_since("2025-12-01", 7).isoformat() == "2025-12-01"
    assert resolve_since(None, 7) == date.today() - timedelta(days=7)
