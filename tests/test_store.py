"""Store tests: dedupe, stats, history, unsubscribe counts."""

from __future__ import annotations

from datetime import datetime, timedelta

from conftest import OWN, build_message

from email_manager.classify import classify
from email_manager.config import DEFAULT_RULES
from email_manager.store import Store


def pair(**kwargs):
    msg = build_message(**kwargs)
    return msg, classify(msg, DEFAULT_RULES, [OWN])


def test_record_and_is_known(tmp_path):
    store = Store(str(tmp_path / "db.sqlite"))
    msg, cls = pair(subject="Hello", body="Can you confirm?")
    assert store.is_known(msg.key) is False
    store.record(msg, cls)
    assert store.is_known(msg.key) is True
    store.close()


def test_known_keys_batch(tmp_path):
    store = Store(str(tmp_path / "db.sqlite"))
    first, c1 = pair(subject="one")
    second, c2 = pair(subject="two")
    third, _ = pair(subject="three")
    store.record(first, c1)
    store.record(second, c2)
    known = store.known_keys([first.key, second.key, third.key])
    assert set(known) == {first.key.lower(), second.key.lower()}
    assert store.known_keys([]) == []
    store.close()


def test_second_run_is_not_new(tmp_path):
    db = str(tmp_path / "db.sqlite")
    store = Store(db)
    pairs = [pair(subject="Can you confirm?"), pair(subject="Your receipt",
                                                   from_addr="no-reply@shop.com",
                                                   body="receipt Rs 20")]
    store.record_many(pairs)
    store.close()

    reopened = Store(db)
    known = reopened.known_keys([m.key for m, _ in pairs])
    assert len(known) == 2
    reopened.close()


def test_report_count_increments(tmp_path):
    store = Store(str(tmp_path / "db.sqlite"))
    msg, cls = pair(subject="repeat")
    store.record(msg, cls)
    store.record(msg, cls)
    row = store.history(limit=1)[0]
    assert row["report_count"] == 2
    store.close()


def test_stats(tmp_path):
    store = Store(str(tmp_path / "db.sqlite"))
    store.record_many([pair(subject="Can you confirm?"),
                       pair(subject="Bill", from_addr="billing@x.in",
                            body="Amount due Rs 400")])
    stats = store.stats()
    assert stats["messages"] == 2
    assert sum(stats["by_bucket"].values()) == 2
    assert stats["runs"] == 0
    store.close()


def test_runs_recorded(tmp_path):
    store = Store(str(tmp_path / "db.sqlite"))
    run_id = store.start_run("INBOX")
    store.finish_run(run_id, scanned=10, new_count=4, applied=1)
    stats = store.stats()
    assert stats["runs"] == 1
    assert stats["last_run"]["scanned"] == 10
    assert stats["last_run"]["new_count"] == 4
    assert stats["last_run"]["applied"] == 1
    store.close()


def test_history_filter_by_bucket(tmp_path):
    store = Store(str(tmp_path / "db.sqlite"))
    store.record_many([pair(subject="Can you confirm?"),
                       pair(subject="Bill", from_addr="billing@x.in",
                            body="Amount due Rs 400")])
    bills = store.history(bucket="bills")
    assert len(bills) == 1
    assert bills[0]["bucket"] == "bills"
    store.close()


def test_unsubscribe_candidates(tmp_path):
    store = Store(str(tmp_path / "db.sqlite"))
    pairs = [
        pair(subject="news one", from_addr="news@list.com",
             extra_headers={"List-Unsubscribe": "<https://list.com/u>"}),
        pair(subject="news two", from_addr="news@list.com",
             extra_headers={"List-Unsubscribe": "<https://list.com/u>"}),
        pair(subject="plain", from_addr="human@x.com", body="Can you confirm?"),
    ]
    store.record_many(pairs)
    candidates = store.unsubscribe_candidates()
    assert candidates == [{"sender": "news@list.com", "count": 2}]
    store.close()


def test_store_creates_parent_directory(tmp_path):
    nested = tmp_path / "a" / "b" / "db.sqlite"
    store = Store(str(nested))
    store.record(*pair(subject="x"))
    assert nested.exists()
    store.close()


def test_reasons_are_persisted(tmp_path):
    store = Store(str(tmp_path / "db.sqlite"))
    msg, cls = pair(subject="Can you confirm?", body="Can you confirm?")
    store.record(msg, cls)
    row = store.history(limit=1)[0]
    assert "question" in row["reasons"]
    store.close()
