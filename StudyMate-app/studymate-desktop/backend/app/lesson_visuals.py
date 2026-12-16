"""Convert model-authored flow steps into the reader's native figure format."""
from __future__ import annotations

from html import escape
import re

_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")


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
                output.extend(_figure(lines[start + 1:index]) or lines[start:index + 1])
            else:
                output.append(line)
            start, is_flow = None, False
        elif not is_flow:
            output.append(line)
    if is_flow and start is not None:
        output.extend(lines[start:])
    return "\n".join(output)


def _figure(lines: list[str]) -> list[str]:
    labels = [" ".join(line.split()).translate(str.maketrans("<>", "＜＞")) for line in lines if line.strip()]
    if not 3 <= len(labels) <= 6 or len(labels[0]) > 52 or any(len(step) > 22 for step in labels[1:]):
        return []
    title, *steps = labels
    height = 60 * len(steps) - 16
    svg = [f'<svg viewBox="0 0 360 {height}" aria-hidden="true">']
    for index, step in enumerate(steps):
        y = index * 60 + 2
        if index:
            svg.append(f'<path d="M180 {y - 21}v15m-4 -5 4 5 4 -5" fill="none" stroke="currentColor"/>')
        svg.extend([
            f'<rect x="14" y="{y}" width="332" height="38" rx="9" fill="currentColor" fill-opacity="0.06" stroke="currentColor" stroke-opacity="0.4"/>',
            f'<text x="180" y="{y + 24}" font-size="15" fill="currentColor" text-anchor="middle">{escape(step)}</text>',
        ])
    svg.append("</svg>")
    return ["::: svg", f"alt: {title}。依次是{'、'.join(steps)}", f"caption: {title}", "", *svg, ":::"]
