from pathlib import Path

from app.course_environments import cards, safe_entry_url, safe_workspace_path
from app.course_facts import EnvironmentSpec


def test_environment_entry_is_loopback_only():
    assert safe_entry_url("http://127.0.0.1:8000/lab") == "http://127.0.0.1:8000/lab"
    assert safe_entry_url("https://localhost:3000") == "https://localhost:3000"
    assert safe_entry_url("https://example.com/lab") is None
    assert safe_entry_url("file:///tmp/lab") is None
    assert safe_entry_url("http://user:pass@127.0.0.1:8000") is None


def test_environment_path_cannot_escape_course(tmp_path: Path):
    base = tmp_path / "course"
    base.mkdir()
    assert safe_workspace_path(base, "lab/index.html") == "lab/index.html"
    assert safe_workspace_path(base, "../outside") is None
    assert safe_workspace_path(base, str(tmp_path / "outside")) is None


def test_environment_card_reads_plugin_state(tmp_path: Path):
    base = tmp_path / "course"
    (base / ".lore" / "environments" / "lab").mkdir(parents=True)
    (base / ".lore" / "environments" / "lab" / "state.json").write_text(
        '{"status":"ready","entry_url":"http://127.0.0.1:8123"}', encoding="utf-8"
    )
    spec = EnvironmentSpec(
        id="lab", name="Web 靶场", kind="web_lab", purpose="练习请求验证",
        runtime="container", entry_path="lab/index.html",
    )
    result = cards(base, "demo", [spec])[0]
    assert result["status"] == "ready"
    assert result["entry_url"] == "http://127.0.0.1:8123"
    assert result["can_open"] is True
    assert result["entry_path"] == "lab/index.html"
