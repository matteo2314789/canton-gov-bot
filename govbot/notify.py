"""Turns events into messages and delivers them (Telegram, or the console)."""

import html
import json
import re
import urllib.parse
import urllib.request

from .sources import USER_AGENT, parse_time


def esc(text):
    return html.escape(str(text), quote=False)


def link(url, text):
    return f'<a href="{html.escape(url)}">{esc(text)}</a>'


def fmt_time(value):
    t = parse_time(value)
    return t.strftime("%b %d, %Y %H:%M UTC") if t else "?"


def tally(votes):
    yes = sum(1 for v in votes.values() if v)
    no = sum(1 for v in votes.values() if not v)
    return f"{yes} for, {no} against"


def no_dashes(text):
    """House style: no em dashes in published messages, even when a source title has one."""
    return text.replace(" — ", ": ").replace("—", ", ")


def format_event(ev):
    """Return (Telegram HTML message, plain one-line summary for the history page)."""
    message, summary = _format(ev)
    return no_dashes(message), no_dashes(summary)


def _format(ev):
    src = ev["source"]
    if src in ("devfund", "cips"):
        where = "Dev Fund" if src == "devfund" else "CIP"
        pr = link(ev["url"], f"#{ev['number']} {ev['title']}")
        t = ev["type"]
        if t == "new":
            head = "🆕 New Dev Fund proposal" if src == "devfund" else "🆕 New CIP draft"
            body = f"{pr}\nby {esc(ev['author'])}"
        elif t == "merged":
            head = "✅ Dev Fund proposal approved" if src == "devfund" else "✅ CIP approved"
            body = pr
        elif t == "numbered":
            head = "🔢 CIP number assigned"
            body = pr
        elif t == "closed":
            head = f"❌ {where} PR closed without merge"
            body = pr
        else:
            label = ev["label"]
            names = {
                "champion-confirmed": "🤝 Champion confirmed",
                "needs-champion": "🔎 Looking for a champion",
                "gitvote/open": "🗳 Committee vote opened",
                "gitvote/passed": "✅ Committee vote passed",
                "gitvote/failed": "❌ Committee vote failed",
            }
            head = names.get(label, f"🏷 New status: {label}")
            body = pr
        return f"<b>{head}</b>\n{body}", f"{head}: #{ev['number']} {ev['title']}"

    # On-chain governance votes
    title = esc(ev["title"])
    reason = ev.get("reason") or ""
    if len(reason) > 300:
        reason = reason[:297] + "..."
    ref = f"\n{link(ev['reason_url'], 'Details')}" if ev.get("reason_url", "").startswith("http") else ""
    t = ev["type"]
    if t == "vote_opened":
        head = "🗳 New on-chain governance vote"
        body = (f"<b>{title}</b>\nRequested by {esc(ev['requester'])}\n"
                f"{esc(reason)}{ref}\nVoting closes {fmt_time(ev['vote_before'])}")
    elif t == "vote_cast":
        verb = "voted FOR" if ev["accept"] else "voted AGAINST"
        head = f"{'👍' if ev['accept'] else '👎'} {esc(ev['sv'])} {verb}"
        body = f"<b>{title}</b>\nTally: {tally(ev['votes'])}"
    elif t == "vote_deadline":
        head = "⏰ Vote closes in less than 24h"
        body = (f"<b>{title}</b>\nTally: {tally(ev['votes'])}\n"
                f"Closes {fmt_time(ev['vote_before'])}")
    else:  # vote_closed
        icons = {"accepted": "✅ Vote accepted", "rejected": "❌ Vote rejected",
                 "expired": "⌛ Vote expired", "closed": "🔒 Vote closed"}
        head = icons[ev["outcome"]]
        body = f"<b>{title}</b>\nFinal tally: {tally(ev['votes'])}"
        if ev.get("effective_at"):
            body += f"\nEffective {fmt_time(ev['effective_at'])}"
    return f"<b>{head}</b>\n{body}", f"{html.unescape(head)}: {ev['title']}"


class TelegramSender:
    def __init__(self, token, chat_id):
        self.url = f"https://api.telegram.org/bot{token}/sendMessage"
        self.chat_id = chat_id

    def send(self, text):
        data = urllib.parse.urlencode({
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        }).encode()
        req = urllib.request.Request(self.url, data=data, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as resp:
            if not json.loads(resp.read().decode()).get("ok"):
                raise RuntimeError("Telegram refused the message")


class ConsoleSender:
    def send(self, text):
        text = re.sub(r'<a href="([^"]+)">(.*?)</a>', r"\2 (\1)", text)
        print(html.unescape(text.replace("<b>", "").replace("</b>", "")))
        print("-" * 60)
