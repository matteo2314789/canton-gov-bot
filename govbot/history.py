"""Event history: an append-only JSON Lines log and a static HTML page built from it."""

import html
import json
from pathlib import Path

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Canton Governance Feed</title>
<style>
  body {{ font-family: system-ui, sans-serif; max-width: 760px; margin: 2rem auto; padding: 0 1rem;
         color: #1a1a1a; background: #fafafa; }}
  h1 {{ font-size: 1.4rem; margin-bottom: .2rem; }}
  .sub {{ color: #666; margin-top: 0; }}
  .filters button {{ border: 1px solid #ccc; background: #fff; border-radius: 999px;
                    padding: .3rem .8rem; margin: 0 .3rem .6rem 0; cursor: pointer; }}
  .filters button.on {{ background: #1a1a1a; color: #fff; border-color: #1a1a1a; }}
  ul {{ list-style: none; padding: 0; }}
  li {{ background: #fff; border: 1px solid #e5e5e5; border-radius: 8px; padding: .7rem .9rem;
        margin-bottom: .5rem; }}
  .meta {{ color: #777; font-size: .8rem; }}
  a {{ color: #0a58ca; }}
</style>
</head>
<body>
<h1>Canton Governance Feed</h1>
<p class="sub">On-chain votes, Dev Fund proposals and CIPs, in one place. Updated {updated}.</p>
<div class="filters">
  <button class="on" data-f="all">All</button>
  <button data-f="vote">On-chain votes</button>
  <button data-f="devfund">Dev Fund</button>
  <button data-f="cips">CIPs</button>
</div>
<ul id="feed">
{items}
</ul>
<script>
  document.querySelectorAll('.filters button').forEach(b => b.onclick = () => {{
    document.querySelectorAll('.filters button').forEach(x => x.classList.toggle('on', x === b));
    document.querySelectorAll('#feed li').forEach(li =>
      li.hidden = b.dataset.f !== 'all' && li.dataset.src !== b.dataset.f);
  }});
</script>
</body>
</html>
"""

SOURCE_NAMES = {"vote": "On-chain vote", "devfund": "Dev Fund", "cips": "CIP"}


class History:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.log = self.folder / "events.jsonl"

    def append(self, at, event, summary):
        url = event.get("url") or event.get("reason_url") or ""
        row = {"at": at, "source": event["source"], "summary": summary, "url": url}
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def build_page(self, updated, limit=300):
        rows = []
        if self.log.exists():
            rows = [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines() if line]
        items = []
        for r in reversed(rows[-limit:]):
            text = html.escape(r["summary"])
            if r["url"].startswith("http"):
                text = f'<a href="{html.escape(r["url"])}">{text}</a>'
            src = SOURCE_NAMES.get(r["source"], r["source"])
            items.append(f'<li data-src="{html.escape(r["source"])}">{text}'
                         f'<div class="meta">{html.escape(src)} · {html.escape(r["at"])}</div></li>')
        if not items:
            items.append("<li>No events yet.</li>")
        page = PAGE.format(updated=html.escape(updated), items="\n".join(items))
        (self.folder / "index.html").write_text(page, encoding="utf-8")
