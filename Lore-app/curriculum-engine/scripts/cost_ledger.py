from __future__ import annotations

import argparse
import json
import time
from contextlib import contextmanager
from uuid import uuid4
from pathlib import Path


class CostLedger:
    """Small file-backed ledger shared by every real-model evaluation script."""

    def __init__(self, path: Path, budget: float = 10.0):
        self.path = path
        self.budget = float(budget)

    def _read(self) -> dict:
        if not self.path.exists():
            return {"ledger_version": 2, "budget": self.budget, "events": []}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data.setdefault("ledger_version", 2)
        data.setdefault("budget", self.budget)
        data.setdefault("events", [])
        return data

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(self.path.suffix + ".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(self.path)

    @contextmanager
    def _lock(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        import os
        with self.path.with_suffix(self.path.suffix + ".lock").open("a+b") as handle:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                handle.seek(0)
                if os.name == "nt":
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(handle, fcntl.LOCK_UN)

    def reserve(self, amount: float, label: str) -> str:
        with self._lock():
            return self._reserve(amount, label)

    def _reserve(self, amount: float, label: str) -> str:
        amount = max(0.0, float(amount))
        data = self._read()
        reserved = sum(float(item.get("reserve", 0)) for item in data["events"]
                       if item.get("status") == "reserved")
        spent = sum(float(item.get("actual", 0)) for item in data["events"])
        if spent + reserved + amount > float(data["budget"]) + 1e-9:
            raise RuntimeError(
                f"budget exceeded: spent={spent:.4f}, reserved={reserved:.4f}, requested={amount:.4f}"
            )
        event_id = uuid4().hex
        data["events"].append({
            "id": event_id, "label": label, "reserve": amount, "actual": 0.0,
            "created_at": time.time(), "status": "reserved",
        })
        self._write(data)
        return event_id

    def settle(self, event_id: str, actual: float) -> None:
        with self._lock():
            self._settle(event_id, actual)

    def _settle(self, event_id: str, actual: float) -> None:
        data = self._read()
        event = next((item for item in data["events"] if item.get("id") == event_id), None)
        if event is None or event.get("status") != "reserved":
            raise RuntimeError(f"reservation not found: {event_id}")
        event["actual"] = max(0.0, float(actual))
        event["status"] = "settled"
        event["settled_at"] = time.time()
        self._write(data)


def main():
    parser = argparse.ArgumentParser(description="Conservative shared budget ledger for paid evaluation.")
    parser.add_argument("--ledger", type=Path, default=Path(".runs/cost-ledger.json"))
    parser.add_argument("--reserve", type=float, required=True)
    parser.add_argument("--actual", type=float, default=0)
    parser.add_argument("--budget", type=float, default=10)
    parser.add_argument("--label", default="call")
    parser.add_argument("--commit", action="store_true")
    parser.add_argument("--event-id")
    parser.add_argument("--settle", action="store_true",
                        help="Settle an existing reservation by --event-id.")
    args = parser.parse_args()
    args.ledger.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(args.ledger.read_text(encoding="utf-8")) if args.ledger.exists() else {"budget": args.budget, "events": []}
    if args.settle:
        if not args.event_id:
            raise SystemExit("--settle requires --event-id")
        event = next((item for item in data["events"] if item["id"] == args.event_id), None)
        if event is None or event["status"] != "reserved":
            raise SystemExit(f"reservation not found: {args.event_id}")
        event["actual"] = max(0.0, args.actual)
        event["status"] = "settled"
        event["settled_at"] = time.time()
        data["ledger_version"] = 2
        args.ledger.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"event_id": event["id"], "status": "settled",
                          "spent": sum(float(item["actual"]) for item in data["events"])},
                         ensure_ascii=False))
        return
    reserved = sum(float(event["reserve"]) for event in data["events"] if event["status"] == "reserved")
    spent = sum(float(event["actual"]) for event in data["events"])
    if args.reserve < 0 or spent + reserved + args.reserve > float(data["budget"]) + 1e-9:
        raise SystemExit(f"budget exceeded: spent={spent:.4f}, reserved={reserved:.4f}, requested={args.reserve:.4f}")
    event = {"id": args.event_id or uuid4().hex, "label": args.label, "reserve": args.reserve,
             "actual": args.actual, "created_at": time.time(),
             "status": "reserved" if not args.commit else "settled"}
    data["events"].append(event)
    args.ledger.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"budget": data["budget"], "event_id": event["id"], "spent": spent + args.actual,
                      "reserved": reserved + (0 if args.commit else args.reserve)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
