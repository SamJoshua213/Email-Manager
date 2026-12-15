"""Config parsing, validation and password handling tests."""

from __future__ import annotations

import json

import pytest

from email_manager.config import (
    ConfigError,
    example_config,
    load_config,
    parse_config,
    write_example,
)


def minimal(**overrides):
    raw = example_config()
    raw.update(overrides)
    return raw


def test_example_config_has_all_sections():
    raw = example_config()
    for section in ("imap", "window", "rules", "llm", "digest", "apply", "store", "logging"):
        assert section in raw


def test_llm_is_off_by_default():
    assert example_config()["llm"]["enabled"] is False


def test_parse_defaults_applied():
    cfg = parse_config({"imap": {"host": "imap.gmail.com", "username": "me@gmail.com"}})
    assert cfg.imap.port == 993
    assert cfg.imap.ssl is True
    assert cfg.since_days == 7
    assert cfg.llm.enabled is False
    assert cfg.apply_mode == "label"


def test_own_addresses_includes_username():
    cfg = parse_config({"imap": {"host": "h", "username": "Me@Example.com"}})
    assert "me@example.com" in cfg.own_addresses


def test_own_addresses_from_rules():
    cfg = parse_config(
        {"imap": {"host": "h", "username": "a@b.com"}, "rules": {"own_addresses": ["c@d.com"]}}
    )
    assert cfg.own_addresses == ["c@d.com", "a@b.com"]


def test_rules_merge_keeps_untouched_keys():
    cfg = parse_config(
        {"imap": {"host": "h", "username": "u"}, "rules": {"bill_keywords": ["rent"]}}
    )
    assert cfg.rules["bill_keywords"] == ["rent"]
    assert cfg.rules["notification_keywords"]  # default kept


def test_missing_host_rejected():
    with pytest.raises(ConfigError):
        parse_config({"imap": {"username": "u"}})


def test_missing_username_rejected():
    with pytest.raises(ConfigError):
        parse_config({"imap": {"host": "h"}})


def test_bad_port_rejected():
    with pytest.raises(ConfigError):
        parse_config({"imap": {"host": "h", "username": "u", "port": "not-a-port"}})


def test_port_range_checked():
    with pytest.raises(ConfigError):
        parse_config({"imap": {"host": "h", "username": "u", "port": 70000}})


def test_bad_llm_provider_rejected():
    with pytest.raises(ConfigError):
        parse_config({"imap": {"host": "h", "username": "u"}, "llm": {"provider": "gpt5"}})


def test_bad_apply_mode_rejected():
    with pytest.raises(ConfigError):
        parse_config({"imap": {"host": "h", "username": "u"}, "apply": {"mode": "delete"}})


def test_negative_window_rejected():
    with pytest.raises(ConfigError):
        parse_config({"imap": {"host": "h", "username": "u"}, "window": {"since_days": -1}})


def test_rules_must_be_string_lists():
    with pytest.raises(ConfigError):
        parse_config(
            {"imap": {"host": "h", "username": "u"}, "rules": {"bill_keywords": [1, 2]}}
        )


def test_password_read_from_env(monkeypatch):
    cfg = parse_config({"imap": {"host": "h", "username": "u", "password_env": "MT_TEST_PW"}})
    monkeypatch.delenv("MT_TEST_PW", raising=False)
    with pytest.raises(ConfigError) as excinfo:
        cfg.imap.password()
    assert "MT_TEST_PW" in str(excinfo.value)
    monkeypatch.setenv("MT_TEST_PW", "secret-app-password")
    assert cfg.imap.password() == "secret-app-password"


def test_password_never_in_config_file():
    """The config schema has no password field at all."""
    assert "password" not in example_config()["imap"]
    assert "password_env" in example_config()["imap"]


def test_write_example_and_load(tmp_path):
    path = tmp_path / "config.json"
    written = write_example(str(path))
    assert written.endswith("config.json")
    cfg = load_config(str(path))
    assert cfg.imap.host == "imap.gmail.com"
    assert cfg.path == str(path)


def test_write_example_refuses_overwrite(tmp_path):
    path = tmp_path / "config.json"
    write_example(str(path))
    with pytest.raises(ConfigError):
        write_example(str(path))


def test_load_missing_file(tmp_path):
    with pytest.raises(ConfigError) as excinfo:
        load_config(str(tmp_path / "nope.json"))
    assert "--init" in str(excinfo.value)


def test_load_bad_json(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(str(path))


def test_load_non_object_json(tmp_path):
    path = tmp_path / "list.json"
    path.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(str(path))


def test_resolved_paths_expand_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    cfg = parse_config({"imap": {"host": "h", "username": "u"}})
    assert str(tmp_path) in cfg.resolved_store_path()
    assert cfg.resolved_store_path().endswith("email-manager.db")


def test_mock_dir_accepted():
    cfg = parse_config({"imap": {"host": "h", "username": "u", "mock_dir": "demo/mailbox"}})
    assert cfg.imap.mock_dir == "demo/mailbox"
