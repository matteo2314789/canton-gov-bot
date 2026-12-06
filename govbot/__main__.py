"""Canton governance alert bot.

    python -m govbot            run forever, polling every POLL_MINUTES
    python -m govbot --once     one poll, then exit (for cron / systemd timers)
    python -m govbot --demo     replay the sample data in demo/ to show the messages

Settings come from environment variables or a .env file next to this package,
see .env.example.
"""

import argparse
import json
import os
import sys
import time
import traceback
from datetime import timedelta
from pathlib import Path

from .history import History
from .notify import ConsoleSender, TelegramSender, format_event
from .sources import GitHubWatcher, ScanWatcher, now_utc

ROOT = Path(__file__).resolve().parent.parent


def load_env(path):
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def load_state(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_state(path, state):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    tmp.replace(path)


def build_sender():
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    return TelegramSender(token, chat) if token and chat else ConsoleSender()


def run_poll(watchers, state_path, sender, history):
    state = load_state(state_path)
    stamp = now_utc().strftime("%Y-%m-%d %H:%M UTC")
    for watcher in watchers:
        try:
            events = watcher.poll(state)
        except Exception as exc:  # one failing source must not stop the others
            print(f"[{stamp}] {type(watcher).__name__} failed: {exc}", file=sys.stderr)
            continue
        for ev in events:
            message, summary = format_event(ev)
            try:
                sender.send(message)
            except Exception as exc:
                print(f"[{stamp}] send failed: {exc}", file=sys.stderr)
            history.append(stamp, ev, summary)
        save_state(state_path, state)  # after each source, so a crash never replays alerts
    history.build_page(stamp)


def demo():
    """Shows every message type using recorded sample data, without touching the network."""
    text = (ROOT / "demo" / "sample.json").read_text(encoding="utf-8")
    for marker, delta in (("IN_6H", timedelta(hours=6)), ("IN_5D", timedelta(days=5))):
        text = text.replace(marker, (now_utc() + delta).strftime("%Y-%m-%dT%H:%M:%SZ"))
    sample = json.loads(text)
    sender = ConsoleSender()
    history = History(ROOT / "demo" / "site")
    history.log.unlink(missing_ok=True)
    state = {}
    stamp = now_utc().strftime("%Y-%m-%d %H:%M UTC")
    for step in sample["steps"]:
        print(f"\n===== {step['label']} =====\n")
        watcher = ScanWatcher(None, fixture=step)
        for ev in watcher.poll(state):
            message, summary = format_event(ev)
            sender.send(message)
            history.append(stamp, ev, summary)
    for ev in sample["github_events"]:
        message, summary = format_event(ev)
        sender.send(message)
        history.append(stamp, ev, summary)
    history.build_page(stamp)
    print(f"\nHistory page written to {history.folder / 'index.html'}")


def main():
    parser = argparse.ArgumentParser(description="Canton governance alert bot")
    parser.add_argument("--once", action="store_true", help="poll once and exit")
    parser.add_argument("--demo", action="store_true", help="show sample alerts, no network")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if args.demo:
        demo()
        return

    load_env(ROOT / ".env")
    gh_token = os.environ.get("GITHUB_TOKEN") or None
    watchers = [
        GitHubWatcher(os.environ.get("DEVFUND_REPO", "canton-foundation/canton-dev-fund"), "devfund", gh_token),
        GitHubWatcher(os.environ.get("CIPS_REPO", "canton-foundation/cips"), "cips", gh_token),
    ]
    if os.environ.get("SCAN_URL"):
        watchers.append(ScanWatcher(os.environ["SCAN_URL"]))
    else:
        print("SCAN_URL not set: on-chain votes are not watched (GitHub sources only).")

    data = ROOT / "data"
    data.mkdir(exist_ok=True)
    state_path = data / "state.json"
    history = History(ROOT / "site")
    sender = build_sender()
    minutes = float(os.environ.get("POLL_MINUTES", "10"))

    while True:
        try:
            run_poll(watchers, state_path, sender, history)
        except Exception:
            traceback.print_exc()
        if args.once:
            break
        time.sleep(minutes * 60)


if __name__ == "__main__":
    main()
