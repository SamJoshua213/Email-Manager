# Email Manager

A Python CLI that reads your IMAP inbox, sorts every message into one of five
buckets, and prints a single short digest: what needs an answer today, what is
waiting on someone else, what is a bill, what is noise, and which senders you
should unsubscribe from.

Read-only by default. Nothing is moved, labelled or deleted unless you pass
`--apply`.

```
# Email Manager digest - Tue 15 Dec 2026, 13:13

Scanned **35** message(s) in `INBOX` since 08 Dec 2026. **35 new** since the last run, 0 already reported.

`Needs a reply: 7 | Bills & payments: 7 | Notifications & receipts: 10 | Newsletters & promos: 9 | Other: 2`

## Do today (11)

- **Anjali P S** - Call me when you get a minute - 4h ago
  - asks a question; request phrasing: can you
- **Anand Rao** - Project review slot - 7h ago
  - VIP sender; asks a question
- **Placement Cell VIT** - Interview shortlist - Zoho - 12h ago
  - asks a question; request phrasing: confirm your attendance, can you

## Waiting on someone else (1)

- **Sam Joshua** - Internship application - next steps - 1d ago
  - you sent this; nothing back in the mailbox yet

## Bills & payments (3)

- **Netflix** - Your membership renews on 20 Dec - 3d ago
  - bill keywords: subscription; money amount present
```

## Why this is useful

An inbox is a queue with no priority. Forty new messages hide the two that need
a reply and the one bill that is due on Friday. Email Manager answers one question
in one screen: what do I actually have to do today.

It also costs nothing to trust. It only ever reads, it keeps its own SQLite file
instead of touching your mail, and every classification carries the reason it
was made, so a wrong sort is visible instead of mysterious.

## What it does

- Connects to any IMAP server over SSL with `imaplib` from the standard library.
- Fetches a folder and a window (`--since 7`, `--folder INBOX`).
- Parses RFC822 with the `email` package: multipart bodies, HTML-only mail,
  encoded subjects, attachments skipped.
- Classifies each message into `needs_reply`, `bills`, `notifications`,
  `newsletters` or `other` using transparent rules you can edit.
- Detects `List-Unsubscribe` senders and lists them with counts. It never
  unsubscribes for you.
- Stores every message it has seen in SQLite, so the second run of the day
  reports only what is new.
- Renders the digest as Markdown (default) and as plain text.
- Optionally labels or moves messages with `--apply`, with `--dry-run` to
  preview first.

## How it decides

Rules run in this order. The first match wins, and the reason is recorded on the
message and printed in the digest.

| Order | Bucket | Fires when |
|---|---|---|
| 1 | `other` | The sender matches `rules.ignore_senders` |
| 2 | `needs_reply` | A real person (not bulk, not automated, not a no-reply address) wrote to you, and there is a question mark, a VIP sender, or request phrasing like "please confirm" |
| 3 | `bills` | Bill vocabulary plus a money amount or a phrase like "amount due" or "invoice" |
| 4 | `notifications` | Transactional vocabulary: receipt, shipped, verification code, appointment, security alert |
| 5 | `newsletters` | `List-Unsubscribe`, `List-Id`, `Precedence: bulk`, or promo vocabulary |
| 6 | `other` | Nothing matched |

Keywords match on word boundaries, so `emi` does not fire inside `premium`.
Bulk mail can never land in `needs_reply`, even when the subject asks a
question, which is what marketing mail does.

## Quickstart

```bash
# 1. install (no runtime dependencies beyond Python 3.9+)
python3 -m pip install -e .
#    pip needs setuptools 61 or newer for the pyproject metadata.
#    On an old pip: python3 -m pip install --upgrade pip, or skip the install
#    and run everything as "python3 -m email_manager" from the project folder.

# 2. write a starter config
email-manager --init                  # writes ~/.email-manager/config.json

# 3. edit host and username, then export the app password
export EMAIL_MANAGER_PASSWORD='abcd efgh ijkl mnop'

# 4. check the login and the folder list
email-manager --test-connection

# 5. read your inbox
email-manager --digest
```

The password is never stored in the config file. Only the name of the
environment variable is, under `imap.password_env`.

### Gmail app password

1. Turn on 2-Step Verification: <https://myaccount.google.com/security>
2. Create an app password: <https://myaccount.google.com/apppasswords>
3. Use it as `EMAIL_MANAGER_PASSWORD`. Host `imap.gmail.com`, port 993, SSL on.
4. Your normal Google password will be rejected. That is expected.

### Outlook and Microsoft 365 app password

1. Turn on two-step verification: <https://account.microsoft.com/security>
2. Create an app password under "Additional security options".
3. Host `outlook.office365.com`, port 993, SSL on.
4. Personal accounts and work accounts with modern auth may block IMAP entirely.
   If `--test-connection` reports a login failure with a valid app password,
   ask your admin whether IMAP is enabled for the account.

### Other providers

Fastmail: `imap.fastmail.com`, 993, SSL. Yahoo: `imap.mail.yahoo.com`, 993, SSL.
Proton Mail needs Proton Bridge on `127.0.0.1:1143` with SSL off.

## Commands

| Flag | What it does |
|---|---|
| `--digest` | Produce the digest. This is the default action. |
| `--since 7` or `--since 2025-12-01` | Window in days, or an explicit start date |
| `--folder INBOX` | Folder to read |
| `--apply` | Label or move messages, per `apply.mode` |
| `--dry-run` | With `--apply`, print the plan and change nothing |
| `--stats` | What the local store has seen, plus top unsubscribe candidates |
| `--test-connection` | Log in, list folders, parse one message |
| `--init` | Write a starter config |
| `--out digest.md` | Also write the digest to a file |
| `--json` | Print a JSON summary instead of the digest |
| `--no-store` | Do not read or write the SQLite store |
| `-v` | Debug logging to stderr |

Logs go to `~/.email-manager/email-manager.log`.

### Read-only by default

```bash
email-manager --digest --apply --dry-run    # show what would change
email-manager --digest --apply              # label in the mailbox
```

`apply.mode` is `label` (add an IMAP keyword such as `EmailManager/bills`) or
`move` (copy to the folder in `apply.folders`, then flag the original deleted).
`needs_reply` and `other` are never touched. With `--apply`, the digest prints
how many changes landed and how many failed.

## Configuration

`~/.email-manager/config.json`. Missing keys fall back to the defaults, so a
two-line config is valid.

```json
{
  "imap": {
    "host": "imap.gmail.com",
    "port": 993,
    "ssl": true,
    "username": "you@gmail.com",
    "password_env": "EMAIL_MANAGER_PASSWORD",
    "folder": "INBOX",
    "timeout": 30,
    "max_messages": 500,
    "mock_dir": ""
  },
  "window": { "since_days": 7 },
  "rules": {
    "own_addresses": [],
    "vip_senders": ["prof@university.edu"],
    "ignore_senders": ["spam@example.com"],
    "bill_keywords": ["invoice", "amount due"],
    "notification_keywords": ["receipt", "verification code"],
    "newsletter_keywords": ["newsletter", "% off"],
    "reply_keywords": ["please confirm", "let me know"]
  },
  "llm": {
    "enabled": false,
    "provider": "ollama",
    "base_url": "http://localhost:11434",
    "model": "llama3.1",
    "timeout": 20
  },
  "digest": { "max_items_per_section": 8, "title": "Email Manager digest" },
  "apply": {
    "mode": "label",
    "keyword_prefix": "EmailManager",
    "folders": { "bills": "EmailManager/Bills" }
  },
  "store": { "path": "~/.email-manager/email-manager.db" },
  "logging": { "path": "~/.email-manager/email-manager.log", "level": "INFO" }
}
```

| Key | Meaning |
|---|---|
| `imap.host`, `imap.port`, `imap.ssl` | Server, port and TLS. 993 with SSL for almost everyone. |
| `imap.username` | Login. Also treated as one of your own addresses. |
| `imap.password_env` | Name of the environment variable holding the app password. |
| `imap.timeout` | Socket timeout in seconds. |
| `imap.max_messages` | Cap per folder per run, newest kept. |
| `imap.mock_dir` | Offline replay from a directory of `.eml` files, for demos and tests. |
| `window.since_days` | Default window when `--since` is not given. |
| `rules.own_addresses` | Your addresses, used to spot mail you sent. |
| `rules.vip_senders` | Addresses whose mail always counts as needing a reply. |
| `rules.*_keywords` | Vocabulary per bucket. Word-boundary matched. |
| `llm.enabled` | Off by default. When on, a local model may override the `other` bucket only. |
| `llm.provider` | `ollama` or `openai` (any OpenAI-compatible server). |
| `digest.max_items_per_section` | Truncation point, with an "...and N more" line. |
| `apply.mode` | `label` or `move`. |
| `store.path` | SQLite file of seen messages and classifications. |

### The local model hook

Off by default, and the rules stay in charge: the model is only asked about
messages that fell through to `other`. If the server is not running, the hook
logs a warning and the rule result stands. Nothing about a failed model call
can stop a digest.

```bash
ollama serve &
ollama pull llama3.1
# then set llm.enabled to true
```

## Scheduling

Cron, every morning at 8:

```cron
0 8 * * * EMAIL_MANAGER_PASSWORD='abcd efgh ijkl mnop' /usr/local/bin/email-manager --digest --out ~/digests/today.md >> ~/.email-manager/cron.log 2>&1
```

Better, keep the secret out of the crontab by putting it in an env file that
only you can read:

```bash
# ~/.email-manager/env
EMAIL_MANAGER_PASSWORD='abcd efgh ijkl mnop'
chmod 600 ~/.email-manager/env
```

```cron
0 8 * * * set -a; . $HOME/.email-manager/env; set +a; /usr/local/bin/email-manager --digest --out $HOME/digests/today.md
```

systemd user timer:

```ini
# ~/.config/systemd/user/email-manager.service
[Unit]
Description=Email Manager digest

[Service]
Type=oneshot
EnvironmentFile=%h/.email-manager/env
ExecStart=%h/.local/bin/email-manager --digest --out %h/digests/latest.md
```

```ini
# ~/.config/systemd/user/email-manager.timer
[Unit]
Description=Run Email Manager every morning

[Timer]
OnCalendar=*-*-* 08:00:00
Persistent=true

[Install]
WantedBy=timers.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now email-manager.timer
journalctl --user -u email-manager.service -n 20
```

## Offline demo

`demo/` holds a 35-message mailbox fixture as `.eml` files, so the whole
pipeline runs without a mail account. `demo/run_demo.sh` walks the lot: tests,
first digest, apply preview, second digest, a new message, stats and the error
paths.

```bash
bash demo/run_demo.sh                              # the whole walkthrough
python3 demo/make_fixture.py                       # write demo/mailbox/*.eml
python3 -m email_manager --config demo/demo-config.json --digest
python3 -m email_manager --config demo/demo-config.json --digest      # second run: 0 new
python3 demo/make_fixture.py --add-new
python3 -m email_manager --config demo/demo-config.json --digest      # one new message
```

## Tests

```bash
python3 -m pip install pytest
python3 -m pytest
```

90 tests cover the classifiers, the digest renderer, the IMAP parsing path
through a fake connection, the SQLite store, config validation and the CLI end
to end against the offline mailbox.

## Limitations

- IMAP only. No Gmail API, no Graph, no Exchange Web Services.
- Bodies are read as text. A bill that is only a PDF attachment is classified
  from its subject and headers, not its contents.
- Threading is header-based (`In-Reply-To`, `References`). A digest cannot know
  that you already answered something from another device, so "waiting on
  someone else" means "the last copy in this folder is yours", not a true
  thread state.
- `--apply` in `move` mode needs the destination folders to exist on the server.
- Rules are keyword based, so they will get the occasional message wrong. The
  reasons line in the digest is there so you can see why and fix the config.
- One mailbox per config file. Run it twice with two configs for two accounts.

## Layout

```
email_manager/
  config.py       config loading, defaults, validation
  models.py       Message model and mail-shape signals
  imap_client.py  imaplib wrapper, RFC822 parsing, fetch loop
  fixture.py      offline .eml replay mailbox
  classify.py     rule engine, one reason per decision
  digest.py       sections, Markdown and plain-text rendering
  store.py        SQLite: seen messages, classifications, runs
  llm.py          optional local model hook, off by default
  cli.py          argument parsing, apply plan, exit codes
tests/            90 pytest tests
demo/             35-message .eml fixture and demo config
```

Exit codes: `0` ok, `1` mailbox error, `2` config error, `3` login rejected,
`4` connection failed, `5` folder not found.

## License

MIT.
