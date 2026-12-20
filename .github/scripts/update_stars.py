"""Sample the repository's current Star count and render a self-contained chart."""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen

DOCS = Path(__file__).resolve().parents[2] / "docs"


def record(history: list[dict], day: date, count: int) -> list[dict]:
    samples = {}
    for item in [*history, {"date": day.isoformat(), "stars": count}]:
        observed = date.fromisoformat(item["date"])
        value = item["stars"]
        if observed > day or type(value) is not int or value < 0:
            raise ValueError("Invalid Star sample")
        samples[observed] = value
    return [{"date": d.isoformat(), "stars": samples[d]} for d in sorted(samples)]


def render(history: list[dict]) -> str:
    latest = date.fromisoformat(history[-1]["date"])
    start = latest - timedelta(days=364)
    series = [(date.fromisoformat(p["date"]), p["stars"]) for p in history
              if p["date"] >= start.isoformat()]
    first, initial = series[0]
    total = series[-1][1]
    peak = max(1, max(value for _, value in series))
    days = (latest - first).days
    change = f"净变化 {total - initial:+d}" if days else "首次采样"
    labels = {0, peak // 2, peak}
    grid = []
    for value in sorted(labels):
        y = 185 - 102 * value / peak
        grid.append(f'<path d="M62 {y:g}H756" stroke="#dbe3f2"/>'
                    f'<text x="48" y="{y + 5:g}" text-anchor="end">{value}</text>')
    line, dots = [], []
    for i, (day, value) in enumerate(series):
        x = 62 + 694 * (day - first).days / days if days else 409
        y = 185 - 102 * value / peak
        connected = i and day - series[i - 1][0] == timedelta(days=1)
        line.append(f'{"L" if connected else "M"}{x:.2f} {y:.2f}')
        if not connected or i == len(series) - 1 or len(series) <= 31:
            dots.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4" fill="#4054bd"/>')
    dates = (f'<text x="62" y="215">{first}</text>'
             f'<text x="756" y="215" text-anchor="end">{latest}</text>'
             if days else f'<text x="409" y="215" text-anchor="middle">{latest}</text>')
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 238" role="img" aria-labelledby="title">
<title id="title">Lore · {latest} UTC · {total} Stars · {change}</title>
<rect width="800" height="238" rx="16" fill="#f6f8fe"/>
<g font-family="Segoe UI, Microsoft YaHei, sans-serif" font-size="14" fill="#4a5975">
<text x="34" y="45" fill="#202c50" font-size="24" font-weight="700">Lore · {total} Stars</text>
<text x="756" y="44" text-anchor="end">{change} · {len(series)} 次采样 · UTC</text>
{"".join(grid)}
<path d="{' '.join(line)}" stroke="#4054bd" stroke-width="3" stroke-linejoin="round" fill="none"/>
{"".join(dots)}
{dates}
</g>
</svg>
"""


def main() -> None:
    repo = os.environ.get("GITHUB_REPOSITORY", "MoiySQ/lore")
    request = Request(f"https://api.github.com/repos/{repo}", headers={
        "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
        "User-Agent": "Lore-stars",
        "Accept": "application/vnd.github+json",
    })
    with urlopen(request, timeout=20) as response:
        count = json.load(response)["stargazers_count"]
    path = DOCS / "stars.json"
    history = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    updated = record(history, datetime.now(timezone.utc).date(), count)
    svg = render(updated)
    path.write_text(json.dumps(updated, indent=2) + "\n", encoding="utf-8", newline="\n")
    (DOCS / "stars.svg").write_text(svg, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
