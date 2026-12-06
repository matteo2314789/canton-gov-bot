# Canton Governance Bot

Open-source alerts for Canton Network governance, in one feed.

**Live channel: [t.me/canton_gov_alerts](https://t.me/canton_gov_alerts)**

- **On-chain votes** of the Global Synchronizer (Super Validator vote requests): new vote, each SV vote cast with the running tally, a reminder 24h before the deadline, and the final result (accepted, rejected, expired) with its effective date.
- **Canton Development Fund** proposals: new proposal, champion confirmed or needed, committee vote (GitVote) opened and closed, proposal approved.
- **CIPs** (Canton Improvement Proposals): new draft, CIP number assigned, CIP approved.

Alerts go to a Telegram channel or group. Every alert is also written to a static history page (`site/index.html`) with filters per source.

No dependencies: Python 3.9+ standard library only.

## Quick start

```bash
python -m govbot --demo     # shows every alert type with sample data, no network
cp .env.example .env        # then fill in the Telegram settings
python -m govbot --once     # one poll (the first one only records the current state)
python -m govbot            # runs forever, polling every POLL_MINUTES
```

## Data sources

| Source | Endpoint | Access |
|---|---|---|
| On-chain votes | Scan API `GET /v1/vote-requests`, `POST /v1/vote-results` | Scan answers allowlisted IPs only: set `SCAN_URL` to the Scan of an SV that allowlisted the bot |
| Dev Fund | GitHub API, `canton-foundation/canton-dev-fund` pull requests and labels | Public |
| CIPs | GitHub API, `canton-foundation/cips` pull requests | Public |

Vote payloads follow the Daml template `Splice.DsoRules:VoteRequest` and results follow `DsoRules_CloseVoteRequestResult`. Votes are tracked across updates by their `trackingCid`, since each vote cast archives the contract and creates a new one.

## Running as a service (Linux, systemd user unit)

```ini
[Unit]
Description=Canton governance bot

[Service]
WorkingDirectory=%h/canton-gov-bot
ExecStart=/usr/bin/python3 -m govbot
Restart=always
RestartSec=30

[Install]
WantedBy=default.target
```

## License

Apache-2.0
