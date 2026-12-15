#!/usr/bin/env python3
"""Generate a realistic 35-message mailbox fixture as .eml files.

The fixture is committed to demo/mailbox/ so the demo is reproducible offline.
Run with --add-new to drop one fresh message in, which is how the demo proves a
second run only reports what is new.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from email.utils import format_datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAILBOX = HERE / "mailbox"
OWN_ADDRESS = "sam.joshua@vitstudent.ac.in"

# (filename, display name, address, subject, body, days ago, extra headers)
MESSAGES = [
    ("01-prof-rao", "Anand Rao", "anand.rao@vitstudent.ac.in",
     "Re: Project review slot",
     "Sam,\n\nCan you confirm the Thursday 4pm slot for the project review? "
     "I need the final list of teams by tomorrow evening.\n\nThanks,\nAnand", 0.3,
     {"In-Reply-To": "<project-review-1@vitstudent.ac.in>",
      "References": "<project-review-1@vitstudent.ac.in>"}),
    ("02-priya", "Priya Menon", "priya.menon@gmail.com",
     "Are you free on Saturday?",
     "Hey! A few of us are going to Marina Beach on Saturday. Are you free? "
     "Let me know by Friday so I can book the cab.", 1.2, {}),
    ("03-placements", "Placement Cell VIT", "placements@vit.ac.in",
     "Interview shortlist - Zoho",
     "Dear student,\n\nYou have been shortlisted for the Zoho interview on 18 Dec. "
     "Can you confirm your attendance by 5pm today?\n\nRegards,\nPlacement Cell", 0.5, {}),
    ("04-amazon", "Amazon.in", "auto-confirm@amazon.in",
     "Your order has been dispatched",
     "Your order #402-9931 has been dispatched and will arrive tomorrow. "
     "Track your package from Your Orders.", 2.1, {}),
    ("05-airtel", "Airtel", "billing@airtel.in",
     "Your Airtel bill for November 2026",
     "Your bill for November 2026 is Rs 749. Amount due on 22 Dec 2026. "
     "Pay now to avoid late payment charges.", 3.2, {}),
    ("06-zomato", "Zomato", "no-reply@zomato.com",
     "Your order from Anandhas was delivered",
     "Your order was delivered. Total Rs 286. Thanks for ordering with Zomato.", 1.5, {}),
    ("07-verge", "The Verge", "newsletter@theverge.com",
     "The Verge Daily: chips, cars and chaos",
     "Today: the new silicon race, a robot that folds laundry, and the week in AI. "
     "Read online if this does not render.", 0.6,
     {"List-Unsubscribe": "<https://www.theverge.com/unsubscribe>",
      "List-Id": "daily.theverge.com"}),
    ("08-coursera", "Coursera", "updates@coursera.org",
     "New course recommendations for you",
     "Because you finished Python for Everybody, here are five courses we think "
     "you will like.", 2.7,
     {"List-Unsubscribe": "<https://www.coursera.org/unsubscribe>",
      "List-Id": "recommendations.coursera.org"}),
    ("09-github", "GitHub", "notifications@github.com",
     "Security alert: new sign-in to your account",
     "A new sign-in to your GitHub account was detected from a Windows device. "
     "If this was not you, secure your account now.", 0.8, {}),
    ("10-hdfc-card", "HDFC Bank", "alerts@hdfcbank.net",
     "Your credit card statement is ready",
     "Your statement for November 2026 is ready. Total due Rs 12,480 and minimum "
     "due Rs 2,340, payable by 28 Dec 2026.", 2.6, {}),
    ("11-tneb", "TNEB", "eb.billing@tnebnet.org",
     "Electricity bill for November 2026",
     "Your electricity bill for November 2026 is Rs 1,432. Due date 25 Dec 2026. "
     "Pay online to avoid disconnection.", 4.0, {}),
    ("12-swiggy-promo", "Swiggy", "promo@swiggy.in",
     "50% off this weekend only",
     "Order now and get 50% off up to Rs 120. Limited time offer, ends Sunday.", 1.9,
     {"List-Unsubscribe": "<https://www.swiggy.in/unsub>"}),
    ("13-linkedin", "LinkedIn", "messages-noreply@linkedin.com",
     "You have 3 new invitations",
     "You have 3 new invitations waiting. See who wants to connect with you.", 3.4,
     {"List-Unsubscribe": "<https://www.linkedin.com/unsub>"}),
    ("14-google", "Google", "no-reply@accounts.google.com",
     "Security alert",
     "We noticed a new sign-in on a Windows device. If this was not you, "
     "change your password now.", 1.1, {}),
    ("15-irctc", "IRCTC", "tickets@irctc.co.in",
     "Ticket booking confirmed - PNR 4829103",
     "Your booking is confirmed. PNR 4829103, Chennai to Bengaluru, 20 Dec 2026, "
     "coach S4 seat 32.", 5.5, {}),
    ("16-internshala", "Internshala", "no-reply@internshala.com",
     "New internships matching your profile",
     "Six new internships in backend development match your profile this week.", 4.2,
     {"List-Unsubscribe": "<https://internshala.com/unsub>"}),
    ("17-suresh", "Suresh Kumar", "suresh.kumar@techcorp.com",
     "Internship application - next steps",
     "Hi Sam,\n\nThanks for applying. Could you send your latest resume and a "
     "two-line note on why backend work interests you? Let me know by Friday.\n\n"
     "Suresh", 1.8, {}),
    ("18-netflix", "Netflix", "info@mailer.netflix.com",
     "Your membership renews on 20 Dec",
     "Your Netflix subscription renews on 20 Dec for Rs 649. Manage your "
     "membership any time.", 3.0, {}),
    ("19-medium", "Medium Daily Digest", "noreply@medium.com",
     "Today's highlights for you",
     "Five stories on Python, one on technical writing, and a thread on "
     "interview prep.", 0.7,
     {"List-Unsubscribe": "<https://medium.com/unsub>", "List-Id": "digest.medium.com"}),
    ("20-swiggy-receipt", "Swiggy", "no-reply@swiggy.in",
     "Your Swiggy order receipt",
     "Order total Rs 412. Your receipt is attached. Thanks for ordering.", 4.4, {}),
    ("21-clinic", "Meera Clinic", "frontdesk@meeraclinic.in",
     "Appointment confirmed - 18 Dec, 10:30",
     "Your appointment with Dr. Meera is confirmed for 18 Dec at 10:30. "
     "Please arrive ten minutes early.", 2.0, {}),
    ("22-ieee", "IEEE Student Branch", "ieee@vitstudent.ac.in",
     "Call for volunteers - TechFest 2026",
     "We need 12 volunteers for TechFest on 19-20 Dec. Are you available? "
     "Reply to this mail if you are interested.", 2.4, {}),
    ("23-quora", "Quora Digest", "digest-noreply@quora.com",
     "What are the best Python projects for a resume?",
     "Ten answers you might like, picked for you by Quora Digest.", 3.8,
     {"List-Unsubscribe": "<https://quora.com/unsub>"}),
    ("24-zerodha", "Zerodha", "no-reply@zerodha.com",
     "Your invoice and contract note for November",
     "Please find your invoice and contract note for November 2026 attached. "
     "Total brokerage charged Rs 48.", 6.0, {}),
    ("25-mom", "Anjali P S", "anjali.ps@gmail.com",
     "Call me when you get a minute",
     "Kanna, can you call me tonight? Nothing urgent, just wanted to talk about "
     "the trip.", 0.2, {}),
    ("26-spotify", "Spotify", "no-reply@spotify.com",
     "Your Premium receipt",
     "Your receipt for Premium Student, Rs 59, is attached to this mail.", 5.2, {}),
    ("27-unstop", "Unstop", "noreply@unstop.com",
     "Hackathon registrations are open",
     "Registrations for the winter hackathon close on 21 Dec. Team size two to four.", 2.2,
     {"List-Unsubscribe": "<https://unstop.com/unsub>"}),
    ("28-hdfc-sec", "HDFC Securities", "statements@hdfcsec.com",
     "Your monthly statement for November",
     "Your account statement for November 2026 is attached. Total charges Rs 112.", 4.8, {}),
    ("29-bluedart", "Blue Dart", "tracking@bluedart.com",
     "Shipment out for delivery",
     "Your shipment 77120394 is out for delivery today between 10am and 6pm.", 0.9, {}),
    ("30-figma", "Figma", "hello@figma.com",
     "Your invoice for December",
     "Your invoice for December is ready. Amount due Rs 0 on the free plan.", 3.6, {}),
    ("31-warden", "Hostel Warden", "warden@vit.ac.in",
     "Room inspection on Friday",
     "Please confirm your room will be available for inspection on Friday at 10am.", 1.4, {}),
    ("32-spotify-promo", "Spotify India", "promo@spotify.com",
     "3 months of Premium for Rs 99",
     "Come back to Premium. Three months for Rs 99, offer ends 31 Dec.", 3.1,
     {"List-Unsubscribe": "<https://spotify.com/unsub>"}),
    ("33-icici", "ICICI Bank", "no-reply@icicibank.com",
     "Complete your KYC verification",
     "Your KYC verification code is 482913. Do not share this code with anyone.", 2.9, {}),
    ("34-sam-sent", "Sam Joshua", OWN_ADDRESS,
     "Re: Internship application - next steps",
     "Hi Suresh,\n\nThank you. I have attached my resume and a short note on the "
     "backend work I have done.\n\nSam", 1.6,
     {"In-Reply-To": "<internship-1@techcorp.com>",
      "References": "<internship-1@techcorp.com>"}),
    ("35-arjun", "Arjun", "arjun.k@gmail.com",
     "this is us",
     "lol look at this pic from last week", 2.2, {}),
]

NEW_MESSAGE = ("36-extra", "Karthik R", "karthik.r@gmail.com",
               "Lab record submission - tomorrow",
               "Sam, can you send me the lab record for unit 3? I have to submit "
               "tomorrow morning.", 0.02, {})


def build(entry, index: int, now: datetime) -> str:
    filename, name, address, subject, body, days_ago, extra = entry
    sent = now - timedelta(days=days_ago)
    headers = {
        "From": f"{name} <{address}>",
        "To": OWN_ADDRESS,
        "Subject": subject,
        "Date": format_datetime(sent),
        "Message-ID": f"<{filename}-{index}@email-manager.demo>",
        "MIME-Version": "1.0",
        "Content-Type": "text/plain; charset=utf-8",
    }
    headers.update(extra)
    lines = [f"{key}: {value}" for key, value in headers.items()]
    return "\n".join(lines) + "\n\n" + body + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="write the demo mailbox fixture")
    parser.add_argument("--add-new", action="store_true", help="add one fresh message only")
    parser.add_argument("--dir", default=str(MAILBOX))
    args = parser.parse_args(argv)

    target = Path(args.dir)
    target.mkdir(parents=True, exist_ok=True)
    now = datetime.now()

    if args.add_new:
        entry = NEW_MESSAGE
        path = target / f"{entry[0]}.eml"
        path.write_text(build(entry, 99, now), encoding="utf-8")
        print(f"added {path.name}")
        return 0

    for path in target.glob("*.eml"):
        path.unlink()
    for index, entry in enumerate(MESSAGES, start=1):
        (target / f"{entry[0]}.eml").write_text(build(entry, index, now), encoding="utf-8")
    print(f"wrote {len(MESSAGES)} messages to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
