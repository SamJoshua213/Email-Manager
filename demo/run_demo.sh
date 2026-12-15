#!/usr/bin/env bash
# End-to-end demo: tests, first digest, apply preview, second digest, a new
# message, JSON summary, stats, three error paths, and config scaffolding.
# No mail account needed: it replays demo/mailbox/*.eml through the real CLI.
set -u
cd "$(dirname "$0")/.."

STATE=/tmp/email-manager-demo
CONFIG=demo/demo-config.json
run() { echo; echo "\$ $*"; "$@"; echo "exit=$?"; }
step() { echo; echo "=== $* ==="; }

step "1. test suite"
python3 -m pytest 2>&1 | grep -E "passed|failed|error"

step "2. build the 35-message fixture"
rm -rf "$STATE"; mkdir -p "$STATE"
rm -f demo/state.db demo/email-manager.log
run python3 demo/make_fixture.py

step "3. first digest (everything is new)"
start=$(date +%s%N)
python3 -m email_manager --config "$CONFIG" --digest --out "$STATE/digest-1.md" 2>/dev/null
end=$(date +%s%N)
echo "wall_ms=$(( (end - start) / 1000000 ))"

step "4. apply preview, nothing changed on disk"
python3 -m email_manager --config "$CONFIG" --digest --apply --dry-run 2>/dev/null | head -8
echo "exit=${PIPESTATUS[0]}"

step "5. second digest (nothing new)"
python3 -m email_manager --config "$CONFIG" --digest 2>/dev/null | head -6
echo "exit=${PIPESTATUS[0]}"

step "6. one new message arrives"
python3 demo/make_fixture.py --add-new
echo "\$ JSON summary of a fresh look at the mailbox (--no-store)"
python3 -m email_manager --config "$CONFIG" --json --no-store 2>/dev/null
echo "exit=${PIPESTATUS[0]}"
echo "\$ incremental digest"
python3 -m email_manager --config "$CONFIG" --digest 2>/dev/null | head -14
echo "exit=${PIPESTATUS[0]}"

step "7. stats"
python3 -m email_manager --config "$CONFIG" --stats 2>/dev/null
echo "exit=${PIPESTATUS[0]}"

step "8. error paths"
python3 - <<'PY'
import json
base = json.load(open("demo/demo-config.json"))
nopw = json.loads(json.dumps(base))
nopw["imap"]["mock_dir"] = ""
nopw["imap"]["password_env"] = "EMAIL_MANAGER_NOT_SET"
json.dump(nopw, open("/tmp/email-manager-demo/no-password.json", "w"))
refused = json.loads(json.dumps(base))
refused["imap"].update({"mock_dir": "", "host": "127.0.0.1", "port": 1,
                        "username": "x@y.z", "timeout": 5})
json.dump(refused, open("/tmp/email-manager-demo/refused.json", "w"))
PY
echo "\$ no app password in the environment:"
python3 -m email_manager --config "$STATE/no-password.json" --digest 2>&1 | tail -1
echo "exit=${PIPESTATUS[0]}"
echo "\$ server refuses the connection:"
EMAIL_MANAGER_PASSWORD=dummy python3 -m email_manager --config "$STATE/refused.json" --digest 2>&1 | tail -1
echo "exit=${PIPESTATUS[0]}"
echo "\$ bad --since value:"
python3 -m email_manager --config "$CONFIG" --digest --since last-week 2>&1 | tail -1
echo "exit=${PIPESTATUS[0]}"

step "9. scaffold a config"
rm -f "$STATE/fresh.json"
python3 -m email_manager --config "$STATE/fresh.json" --init
echo "--- generated config, first lines ---"
head -12 "$STATE/fresh.json"
