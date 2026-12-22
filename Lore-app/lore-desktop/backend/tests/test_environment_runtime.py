from pathlib import Path
import json
import time
from urllib.request import urlopen

from app.course_facts import EnvironmentSpec
from app.environment_runtime import cleanup, health, provision, start, stop


def spec():
    return EnvironmentSpec(
        id="demo-lab",
        name="演示靶场",
        kind="web_lab",
        purpose="测试本地环境生命周期",
        runtime="Python",
    )


def wait_ready(base: Path, slug: str, item: EnvironmentSpec, timeout: float = 10.0):
    """Poll health while the spawned loopback server finishes booting."""
    deadline = time.monotonic() + timeout
    checked = health(base, slug, item)
    while checked["health"] != "ready" and time.monotonic() < deadline:
        time.sleep(0.05)
        checked = health(base, slug, item)
    return checked


def test_environment_lifecycle(tmp_path: Path):
    item = spec()
    configured = provision(tmp_path, "demo", item)
    assert configured["status"] == "configured"
    running = start(tmp_path, "demo", item)
    assert running["entry_url"].startswith("http://127.0.0.1:")
    checked = wait_ready(tmp_path, "demo", item)
    assert checked["health"] == "ready"
    with urlopen(running["entry_url"], timeout=2) as response:
        assert response.status == 200
        assert b"\xe8\xaf\xb7\xe6\xb1\x82" in response.read()
    stopped = stop(tmp_path, "demo", item)
    assert stopped["status"] == "offline"
    removed = cleanup(tmp_path, "demo", item)
    assert removed["removed"] is True


def test_same_environment_id_isolated_by_course_root(tmp_path: Path):
    item = spec()
    first = tmp_path / "course-a"
    second = tmp_path / "course-b"
    first.mkdir()
    second.mkdir()

    first_started = start(first, "course-a", item)
    second_started = start(second, "course-b", item)
    assert first_started["entry_url"] != second_started["entry_url"]

    assert wait_ready(first, "course-a", item)["health"] == "ready"
    assert wait_ready(second, "course-b", item)["health"] == "ready"
    stop(first, "course-a", item)
    stop(second, "course-b", item)


def test_health_does_not_adopt_unmanaged_pid(tmp_path: Path):
    item = spec()
    configured = provision(tmp_path, "demo", item)
    configured["pid"] = 1
    (tmp_path / ".lore" / "environments" / item.id / "state.json").write_text(
        json.dumps(configured), encoding="utf-8"
    )
    checked = health(tmp_path, "demo", item)
    assert checked["status"] == "offline"
