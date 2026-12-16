"""Preserve graph data alongside a readable fallback for the export engine."""
from __future__ import annotations

from base64 import b64encode
from html import escape
import re
from unicodedata import east_asian_width

_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
_ID = r"[a-z][a-z0-9_-]{0,23}"
_NODE = re.compile(rf"({_ID})\s*\|\s*(start|step|decision|end)\s*\|\s*([^|]+)(?:\|\s*([^|]+))?")
_EDGE = re.compile(rf"({_ID})\s*->\s*({_ID})(?:\s*\|\s*([^|]+))?")


def render_flows(markdown: str) -> str:
    lines = markdown.split("\n")
    output = []
    start = None
    fence = ""
    is_flow = False
    for index, line in enumerate(lines):
        match = _FENCE.fullmatch(line)
        if match is None:
            if not is_flow:
                output.append(line)
            continue
        marker, info = match.groups()
        if start is None:
            start, fence, is_flow = index, marker, info.strip() == "course-flow"
            if not is_flow:
                output.append(line)
        elif marker[0] == fence[0] and len(marker) >= len(fence) and not info.strip():
            if is_flow:
                output.extend(_directive(lines[start + 1:index]) or lines[start:index + 1])
            else:
                output.append(line)
            start, is_flow = None, False
        elif not is_flow:
            output.append(line)
    if is_flow and start is not None:
        output.extend(lines[start:])
    return "\n".join(output)


def _directive(lines: list[str]) -> list[str]:
    labels = [" ".join(line.split()) for line in lines if line.strip()]
    if not 3 <= len(labels) <= 21 or len(labels[0]) > 60:
        return []
    if any(line.startswith((":::", "```", "~~~")) or len(line) > 130 for line in labels):
        return []
    title, *steps = labels
    transcript = _transcript(steps)
    if not transcript:
        return []
    payload = b64encode("\n".join(labels).encode()).decode("ascii")
    # The upstream engine validates its own directives and supports inline SVG.
    rows = [row for entry in transcript for row in _wrap(entry)]
    height = 22 * len(rows) + 20
    svg = [f'<svg viewBox="0 0 668 {height}" aria-hidden="true">', f"<desc>lore-flow:{payload}</desc>"]
    svg.extend(
        f'<text x="14" y="{26 + index * 22}" font-family="monospace" font-size="15" fill="currentColor">{escape(row)}</text>'
        for index, row in enumerate(rows)
    )
    svg.append("</svg>")
    return [
        "::: svg",
        f"alt: {title}。{' '.join(transcript)}",
        f"caption: {title}",
        "",
        *svg,
        ":::",
    ]


def _wrap(text: str, limit: int = 68):
    start = width = 0
    for index, char in enumerate(text):
        advance = 2 if east_asian_width(char) in ("F", "W") else 1
        if width + advance > limit:
            yield text[start:index]
            start, width = index, 0
        width += advance
    yield text[start:]


def _transcript(steps: list[str]) -> list[str]:
    if all("|" not in step and "->" not in step for step in steps):
        if len(steps) > 8 or any(len(step) > 48 for step in steps):
            return []
        return [f"{index}. {step}" for index, step in enumerate(steps, 1)]

    nodes: dict[str, tuple[str, str]] = {}
    edges: dict[tuple[str, str], str] = {}
    for step in steps:
        if node := _NODE.fullmatch(step):
            key, _, title, detail = node.groups()
            title, detail = title.strip(), (detail or "").strip()
            if key in nodes or not title or len(title) > 48 or len(detail) > 64:
                return []
            nodes[key] = (title, detail)
        elif edge := _EDGE.fullmatch(step):
            origin, target, label = edge.groups()
            label = (label or "").strip()
            if (origin, target) in edges or len(label) > 24:
                return []
            edges[origin, target] = label
        else:
            return []
    if not (2 <= len(nodes) <= 8 and 1 <= len(edges) <= 12):
        return []
    if any(origin not in nodes or target not in nodes for origin, target in edges):
        return []
    transcript = []
    for key, (title, detail) in nodes.items():
        entry = f"{title}（{detail}）" if detail else title
        links = [
            f"{label} → {nodes[target][0]}" if label else f"→ {nodes[target][0]}"
            for (origin, target), label in edges.items() if origin == key
        ]
        if links:
            entry += "　" + "；".join(links)
        transcript.append(f"• {entry}")
    return transcript
