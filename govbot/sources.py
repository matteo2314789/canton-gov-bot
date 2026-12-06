"""Data sources watched by the bot.

Each watcher compares what it fetches with the saved state and returns a list
of events (plain dicts). On the first run a watcher only records what exists,
so the channel is not flooded with old items.
"""

import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

USER_AGENT = "canton-gov-bot/0.1"


def http_json(url, token=None, body=None, timeout=30):
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def now_utc():
    return datetime.now(timezone.utc)


def parse_time(value):
    if not value:
        return None
    value = value.replace("Z", "+00:00")
    # Daml timestamps can carry microseconds with more digits than Python accepts.
    if "." in value:
        head, tail = value.split(".", 1)
        frac = "".join(c for c in tail if c.isdigit())
        rest = tail[len(frac):]
        value = f"{head}.{frac[:6]}{rest}"
    return datetime.fromisoformat(value)


# ---------------------------------------------------------------- GitHub ---

class GitHubWatcher:
    """Watches pull requests of a GitHub repo.

    kind = "devfund": Canton Development Fund proposals (new proposal,
    champion found, GitVote opened / closed, approved).
    kind = "cips": Canton Improvement Proposals (new draft, merged).
    """

    API = "https://api.github.com/repos/{repo}/pulls?state=all&sort=updated&direction=desc&per_page=50"

    def __init__(self, repo, kind, token=None):
        self.repo = repo
        self.kind = kind
        self.token = token

    def relevant(self, pr):
        title = pr["title"].lower()
        if self.kind == "devfund":
            labels = [lb["name"] for lb in pr["labels"]]
            return title.startswith("proposal") or any(lb.startswith("rfp-") for lb in labels)
        if "readme" in title:
            return False
        return "cip" in title or title.startswith("proposal")

    def poll(self, state):
        key = f"github:{self.repo}"
        first_run = key not in state
        known = state.setdefault(key, {})
        events = []
        for pr in http_json(self.API.format(repo=self.repo), self.token):
            if not self.relevant(pr):
                continue
            num = str(pr["number"])
            labels = sorted(lb["name"] for lb in pr["labels"])
            cur = {
                "state": pr["state"],
                "merged": bool(pr.get("merged_at")),
                "labels": labels,
            }
            prev = known.get(num)
            known[num] = cur
            if first_run:
                continue
            base = {
                "source": self.kind,
                "title": pr["title"],
                "url": pr["html_url"],
                "author": pr["user"]["login"],
                "number": pr["number"],
            }
            if prev is None:
                events.append({**base, "type": "new"})
                prev = {"state": "open", "merged": False, "labels": []}
            added = set(labels) - set(prev["labels"])
            for label in sorted(added):
                if label in ("champion-confirmed", "needs-champion") or label.startswith("gitvote/"):
                    events.append({**base, "type": "label", "label": label})
            if cur["merged"] and not prev["merged"]:
                if self.kind == "devfund":
                    events.append({**base, "type": "merged"})
                elif "approv" in pr["title"].lower():
                    events.append({**base, "type": "merged"})
                elif re.search(r"cip-\d{4}", pr["title"].lower()):
                    events.append({**base, "type": "numbered"})
            elif cur["state"] == "closed" and prev["state"] == "open" and not cur["merged"]:
                events.append({**base, "type": "closed"})
        return events


# ------------------------------------------------------------ Scan (votes) ---

ACTION_NAMES = {
    "SRARC_AddSv": "Add a Super Validator",
    "SRARC_OffboardSv": "Offboard a Super Validator",
    "SRARC_SetConfig": "Change DSO rules config",
    "SRARC_UpdateSvRewardWeight": "Update SV reward weight",
    "SRARC_GrantFeaturedAppRight": "Grant Featured App right",
    "SRARC_RevokeFeaturedAppRight": "Revoke Featured App right",
    "SRARC_UpdateFeaturedAppRight": "Update Featured App right",
    "SRARC_CreateUnclaimedRewardsBurnInstruction": "Burn unclaimed rewards",
    "CRARC_SetConfig": "Change Canton Coin config",
    "CRARC_AddFutureAmuletConfigSchedule": "Schedule a Canton Coin config change",
    "CRARC_UpdateFutureAmuletConfigSchedule": "Update a scheduled Canton Coin config change",
    "CRARC_RemoveFutureAmuletConfigSchedule": "Cancel a scheduled Canton Coin config change",
}


def daml_map(value):
    """Daml Map as a Python dict; JSON encodings use either an object or [k, v] pairs."""
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    return {k: v for k, v in value}


def daml_optional(value):
    """Optional values may be null, the value itself, or {"Some": value}."""
    if isinstance(value, dict) and set(value) == {"Some"}:
        return value["Some"]
    return value


def action_tag(action):
    """Innermost constructor name of the nested ActionRequiringConfirmation variant."""
    tag = None
    node = action
    while isinstance(node, dict) and "tag" in node:
        tag = node["tag"]
        inner = node.get("value")
        if isinstance(inner, dict):
            nested = [v for v in inner.values() if isinstance(v, dict) and "tag" in v]
            node = nested[0] if nested else None
        else:
            node = None
    return tag or "Unknown action"


def action_label(tag):
    if tag in ACTION_NAMES:
        return ACTION_NAMES[tag]
    return tag.split("_", 1)[-1]


def summarize_request(contract):
    p = contract["payload"]
    tracking = daml_optional(p.get("trackingCid")) or contract["contract_id"]
    votes = {}
    for name, vote in daml_map(p.get("votes")).items():
        votes[name] = bool(vote.get("accept"))
    reason = p.get("reason") or {}
    return tracking, {
        "requester": p.get("requester", "?"),
        "action": action_tag(p.get("action")),
        "reason": (reason.get("body") or "").strip(),
        "reason_url": (reason.get("url") or "").strip(),
        "vote_before": p.get("voteBefore"),
        "votes": votes,
    }


class ScanWatcher:
    """Watches on-chain governance votes of the Global Synchronizer through a Scan API.

    Scan instances only answer allowlisted IPs, so `scan_url` is the Scan of an
    SV that allowlisted this bot (or a validator's own access), for example
    https://scan.sv-1.global.canton.network.sync.global/api/scan
    """

    def __init__(self, scan_url, deadline_hours=24, fixture=None):
        self.scan_url = scan_url.rstrip("/") if scan_url else None
        self.deadline_hours = deadline_hours
        self.fixture = fixture

    def fetch_requests(self):
        if self.fixture:
            return self.fixture["vote_requests"]
        return http_json(f"{self.scan_url}/v1/vote-requests")["vote_requests"]

    def fetch_result(self, tracking, action):
        """Find the closed result of a vote request that left the open list."""
        if self.fixture:
            results = self.fixture.get("vote_results", [])
        else:
            body = {"page_size": 100, "filters": {"action_name": action}}
            results = http_json(f"{self.scan_url}/v1/vote-results", body=body)["vote_results"]
        for item in reversed(results):
            res = item["vote_result"]
            req = res.get("request", {})
            if daml_optional(req.get("trackingCid")) == tracking:
                return res
        return None

    def poll(self, state):
        key = "scan:votes"
        first_run = key not in state
        known = state.setdefault(key, {})
        events = []
        open_now = {}
        for contract in self.fetch_requests():
            tracking, req = summarize_request(contract)
            open_now[tracking] = req
            prev = known.get(tracking)
            base = {"source": "vote", "tracking": tracking, **req,
                    "title": action_label(req["action"])}
            if prev is None:
                known[tracking] = {**req, "warned": False}
                if not first_run:
                    events.append({**base, "type": "vote_opened"})
                continue
            for sv, accept in req["votes"].items():
                if prev["votes"].get(sv) != accept:
                    events.append({**base, "type": "vote_cast", "sv": sv, "accept": accept})
            deadline = parse_time(req["vote_before"])
            warned = prev.get("warned", False)
            if (not warned and deadline
                    and deadline - now_utc() < timedelta(hours=self.deadline_hours)):
                events.append({**base, "type": "vote_deadline"})
                warned = True
            known[tracking] = {**req, "warned": warned}

        for tracking in list(known):
            if tracking in open_now:
                continue
            prev = known.pop(tracking)
            base = {"source": "vote", "tracking": tracking, **prev,
                    "title": action_label(prev["action"])}
            result = self.fetch_result(tracking, prev["action"])
            outcome, effective = "closed", None
            if result:
                out = result.get("outcome", {})
                tag = out.get("tag", "")
                if tag == "VRO_Accepted":
                    outcome = "accepted"
                    effective = (out.get("value") or {}).get("effectiveAt")
                elif tag == "VRO_Rejected":
                    outcome = "rejected"
                elif tag == "VRO_Expired":
                    outcome = "expired"
                base["votes"] = {name: bool(v.get("accept")) for name, v in
                                 daml_map(result.get("request", {}).get("votes")).items()}
            events.append({**base, "type": "vote_closed", "outcome": outcome,
                           "effective_at": effective})
        return events
