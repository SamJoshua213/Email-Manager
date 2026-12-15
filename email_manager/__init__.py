"""Email Manager - read-only IMAP inbox triage that produces one short digest."""

__version__ = "1.0.0"

BUCKETS = ("needs_reply", "bills", "notifications", "newsletters", "other")

BUCKET_LABELS = {
    "needs_reply": "Needs a reply",
    "bills": "Bills & payments",
    "notifications": "Notifications & receipts",
    "newsletters": "Newsletters & promos",
    "other": "Other",
}
