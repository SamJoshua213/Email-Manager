"""Classifier tests: one bucket per shape of mail, plus the traps."""

from __future__ import annotations

from conftest import OWN, build_message

from email_manager.classify import (
    classify,
    is_waiting_on_someone,
    keyword_hits,
    needs_action_today,
    summarise,
)
from email_manager.config import DEFAULT_RULES

RULES = DEFAULT_RULES


def bucket(**kwargs) -> str:
    return classify(build_message(**kwargs), RULES, [OWN]).bucket


def test_human_question_needs_reply():
    cls = classify(
        build_message(subject="Project review slot", body="Can you confirm Thursday?"),
        RULES,
        [OWN],
    )
    assert cls.bucket == "needs_reply"
    assert any("question" in reason for reason in cls.reasons)


def test_request_phrasing_needs_reply_without_question_mark():
    cls = classify(
        build_message(subject="Room inspection", body="Please confirm your room is ready."),
        RULES,
        [OWN],
    )
    assert cls.bucket == "needs_reply"


def test_bill_with_amount():
    cls = classify(
        build_message(
            subject="Your Airtel bill for November",
            from_addr="billing@airtel.in",
            body="Your bill is Rs 749. Amount due on 22 Dec 2026.",
        ),
        RULES,
        [OWN],
    )
    assert cls.bucket == "bills"
    assert any("bill keywords" in reason for reason in cls.reasons)


def test_weak_bill_keyword_alone_is_not_a_bill():
    """One weak keyword and no money means it is not money owed."""
    plain = build_message(
        subject="Statement question", from_addr="hello@vendor.com",
        body="The statement you asked about is attached.",
    )
    assert classify(plain, RULES, [OWN]).bucket != "bills"


def test_invoice_alone_is_a_bill():
    """'invoice' is a strong phrase: someone is asking to be paid."""
    msg = build_message(subject="Invoice 2041", from_addr="hello@vendor.com",
                        body="Invoice attached.")
    assert classify(msg, RULES, [OWN]).bucket == "bills"


def test_receipt_is_a_notification_not_a_bill():
    cls = classify(
        build_message(
            subject="Your Premium receipt",
            from_addr="no-reply@spotify.com",
            body="Your receipt for Premium Student, Rs 59, is attached.",
        ),
        RULES,
        [OWN],
    )
    assert cls.bucket == "notifications"


def test_emi_does_not_match_premium():
    """The bug this rule exists for: 'emi' inside 'premium' made receipts bills."""
    assert keyword_hits("your premium plan", ["emi"]) == []
    assert keyword_hits("emi due tomorrow", ["emi"]) == ["emi"]


def test_newsletter_with_list_unsubscribe():
    cls = classify(
        build_message(
            subject="The Verge Daily",
            from_addr="newsletter@theverge.com",
            body="Today in tech.",
            extra_headers={"List-Unsubscribe": "<https://theverge.com/unsub>"},
        ),
        RULES,
        [OWN],
    )
    assert cls.bucket == "newsletters"
    assert cls.unsubscribe == "https://theverge.com/unsub"


def test_bulk_sender_asking_a_question_is_not_needs_reply():
    cls = classify(
        build_message(
            subject="Are you free this weekend?",
            from_addr="promo@store.com",
            body="Are you free? Book now.",
            extra_headers={"Precedence": "bulk"},
        ),
        RULES,
        [OWN],
    )
    assert cls.bucket == "newsletters"


def test_noreply_sender_never_needs_a_reply():
    cls = classify(
        build_message(
            subject="Can you confirm your booking?",
            from_addr="no-reply@airline.com",
            body="Can you confirm your booking?",
        ),
        RULES,
        [OWN],
    )
    assert cls.bucket != "needs_reply"


def test_vip_sender_without_question_still_needs_reply():
    rules = dict(RULES)
    rules["vip_senders"] = ["boss@techcorp.com"]
    cls = classify(
        build_message(subject="Notes", from_addr="boss@techcorp.com", body="See attached."),
        rules,
        [OWN],
    )
    assert cls.bucket == "needs_reply"
    assert "VIP sender" in cls.reasons


def test_ignore_senders_wins():
    rules = dict(RULES)
    rules["ignore_senders"] = ["spam@junk.com"]
    cls = classify(
        build_message(subject="Can you confirm?", from_addr="spam@junk.com"),
        rules,
        [OWN],
    )
    assert cls.bucket == "other"
    assert "ignored sender" in cls.reasons[0]


def test_mail_not_addressed_to_me_is_not_needs_reply():
    cls = classify(
        build_message(subject="Can you confirm?", to="someone-else@example.com"),
        RULES,
        [OWN],
    )
    assert cls.bucket != "needs_reply"


def test_auto_submitted_is_not_needs_reply():
    cls = classify(
        build_message(
            subject="Out of office: can you confirm?",
            body="I am away. Can you confirm?",
            extra_headers={"Auto-Submitted": "auto-replied"},
        ),
        RULES,
        [OWN],
    )
    assert cls.bucket != "needs_reply"


def test_unknown_mail_falls_to_other():
    assert bucket(subject="this is us", from_addr="arjun.k@gmail.com", body="lol look") == "other"


def test_reasons_always_recorded():
    cls = classify(build_message(subject="Hi", body="hello"), RULES, [OWN])
    assert cls.reasons and cls.score >= 0


def test_needs_action_today():
    msg = build_message(subject="Bill", body="Amount due tomorrow")
    cls = classify(msg, RULES, [OWN])
    assert needs_action_today(msg, cls) is True


def test_waiting_on_someone_detects_own_mail():
    sent = build_message(from_name="Sam", from_addr=OWN, to="suresh@techcorp.com", subject="Re: hi")
    other = build_message(from_addr="suresh@techcorp.com")
    assert is_waiting_on_someone(sent, [OWN]) is True
    assert is_waiting_on_someone(other, [OWN]) is False


def test_summarise_counts():
    messages = [
        build_message(subject="Can you confirm?", body="Can you?"),
        build_message(subject="Bill", from_addr="billing@x.in", body="Amount due Rs 500"),
    ]
    classes = [classify(m, RULES, [OWN]) for m in messages]
    counts = summarise(messages, classes)
    assert counts["total"] == 2
    assert sum(counts[b] for b in ("needs_reply", "bills", "notifications", "newsletters", "other")) == 2
