from __future__ import annotations

from graphlib import TopologicalSorter

from .schemas import Finding, Request


def reduce_edges(graph: dict) -> dict:
    """Edges point from a skill to its prerequisites. Preserve reachability."""
    ancestors = {}
    try:
        order = list(TopologicalSorter(graph).static_order())
    except Exception:
        return {key: list(deps) for key, deps in graph.items()}
    for key in order:
        parents = graph.get(key, [])
        ancestors[key] = set(parents).union(*(ancestors[p] for p in parents))
    return {k: [p for p in deps if not any(p in ancestors[q] for q in deps if q != p)]
            for k, deps in graph.items()}


class Conflict(Exception):
    def __init__(self, code, node, detail):
        self.issue = Finding(code=code, node=node, detail=detail)


def closure(request: Request):
    nodes = {c.id: c for c in request.capabilities}
    known = request.learner.mastered()
    unavailable = set(request.learner.unavailable)
    if len(nodes) != len(request.capabilities):
        raise Conflict("duplicate_id", "", "能力 ID 必须唯一")

    def visit(key, trail, selected):
        if key in known or key in selected:
            return
        if key in trail:
            raise Conflict("cycle", key, " → ".join((*trail, key)))
        if key not in nodes:
            raise Conflict("missing", key, f"缺少必要能力 {key}")
        node = nodes[key]
        blocked = unavailable.intersection(node.needs)
        if blocked:
            raise Conflict("resource", key, f"不可用资源 {sorted(blocked)}，需更换路径或补足设备")
        for p in node.requires:
            visit(p, (*trail, key), selected)
        candidates, errors = [], []
        for group in node.alternatives or [[]]:
            branch = selected.copy()
            try:
                for p in group:
                    visit(p, (*trail, key), branch)
            except Conflict as exc:
                errors.append(exc)
                continue
            candidates.append((sum(nodes[k].minutes for k in branch), group, branch))
        if not candidates:
            raise errors[0]
        _, group, branch = min(candidates, key=lambda row: row[0])
        selected.update(branch)
        selected[key] = list(dict.fromkeys(p for p in node.requires + group if p not in known))

    chosen = {}
    for target in request.assessment.targets:
        visit(target, (), chosen)
    return chosen


def schedule(graph, nodes, *, continuity=True):
    """Prioritize long downstream chains, then reuse the previous result."""
    paths, downstream = {}, {}
    for k in TopologicalSorter(graph).static_order():
        paths[k] = max((paths[p] for p in graph[k]), key=len, default=[]) + [k]
    for k in reversed(paths):
        downstream[k] = 1 + max((downstream[t] for t in downstream if k in graph[t]), default=0)
    order = []
    remaining = set(graph)
    rank = {k: i for i, k in enumerate(nodes)}
    while remaining:
        ready = (k for k in remaining if not remaining.intersection(graph[k]))
        def priority(k):
            reuse = bool(order and set(nodes[order[-1]].creates).intersection(nodes[k].uses))
            return (-int(continuity and reuse), -downstream[k], len(nodes[k].terminology), rank[k])
        selected = min(ready, key=priority)
        order.append(selected)
        remaining.remove(selected)
    return order, max(paths.values(), key=len, default=[])
