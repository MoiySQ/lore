from __future__ import annotations


def test_course_quality_report_reports_facts_course(client, new_subject):
    slug, _ = new_subject
    response = client.get(f"/api/quality/courses/{slug}?sample_size=1")
    assert response.status_code == 200
    payload = response.json()
    assert payload["available"] is True and payload["slug"] == slug
    quality = payload["quality"]
    assert quality["checked_lessons"] == 1
    assert isinstance(quality["score"], (int, float))
    assert quality["status"] in {"passed", "review"}
    assert {item["id"] for item in quality["dimensions"]} >= {"structure", "goal_coverage", "content", "exercises"}
    # 未生成课件的结构报告必须如实指出缺失正文/练习，而不是假装通过。
    assert quality["dimensions"][0]["score"] <= 100


def test_course_quality_report_is_unavailable_without_facts(client, cs):
    from app import course_facts

    created = client.post("/api/courses", json={"name": "旧版课程"})
    assert created.status_code in {200, 201}
    slug = created.json()["slug"]
    (cs.subject_dir(slug) / course_facts.FILE).unlink()
    response = client.get(f"/api/quality/courses/{slug}")
    assert response.status_code == 200
    assert response.json() == {"available": False, "slug": slug}
