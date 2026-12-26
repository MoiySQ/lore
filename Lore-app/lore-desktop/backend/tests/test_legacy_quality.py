from pathlib import Path
import shutil

from app import course_facts, course_upgrade

SEED = Path(__file__).resolve().parents[1] / "seed"


def test_mixed_conflict_keeps_original(tmp_path):
    base = tmp_path / "subjects" / "sample"
    base.mkdir(parents=True)
    raw = "nodes: [{id: a}, {id: b, prerequisites: [a]}]"
    (base / "curriculum.yaml").write_text(raw)
    facts = course_upgrade.convert({"nodes": [{"id": "a"}, {"id": "b"}]}, {}, "sample")
    course_facts.save(base, facts)
    assert "先修" in course_upgrade.migrate_subject(base, apply=True)
    assert (base / "curriculum.yaml").read_text() == raw
    assert course_facts.load(base) == facts


def test_seed_dependencies_and_report(tmp_path, client, cs):
    from app import course_compiler

    for slug in ("computer-networks", "linear-algebra"):
        base = cs.subject_dir(slug)
        shutil.copytree(SEED / slug, base, dirs_exist_ok=True)
        rows = course_facts.load(base).outlines()
        ids = [row["id"] for row in rows]
        fourth = ids[2:3] if slug == "computer-networks" else ids[1:2]
        assert [row["prerequisites"] for row in rows] == [[], ids[:1], ids[:2], fourth, ids[:4]]
        old = course_facts.load(base).model_copy(deep=True)
        for card in old.plan.capabilities:
            card.requires = []
        if slug == "computer-networks":
            for index, row in enumerate(rows[:3], 1):
                marker = base / course_compiler.manifest_path(row["id"])
                manifest = course_compiler.ArtifactManifest.model_validate_json(marker.read_bytes())
                manifest.source_hash = course_facts.digest(old.scope(index))
                marker.write_text(course_facts.canonical(manifest))
        course_facts.save(base, old)
        (base / "attempts.json").write_bytes(b"[]")
        (base / "progress.yaml").write_bytes(b"nodes: {}")
        assert course_upgrade.needs_upgrade(base)
        backup = course_upgrade.upgrade(base)
        assert course_facts.load(backup) == old
        assert course_facts.load(base).outlines() == rows
        for rel in ("progress.yaml", "attempts.json"):
            assert (base / rel).read_bytes() == (backup / rel).read_bytes()
        assert not course_upgrade.needs_upgrade(base)
    base = cs.subject_dir("computer-networks")

    def problems():
        report = client.get("/api/quality/courses/computer-networks").json()["quality"]
        return next(d["problems"] for d in report["dimensions"] if d["id"] == "content")

    assert all(course_compiler.verified(base, i, row["id"]) for i, row in
               enumerate(course_facts.load(base).outlines()[:3], 1))
    assert all("尚未生成" in msg for msg in problems())
    page = base / "lessons/0001-net.layers.md"
    page.write_bytes(b"changed")
    assert any("校验失败" in msg for msg in problems())
    page.unlink()
    assert any("正文文件缺失" in msg for msg in problems())


def test_spec_report(client, cs):
    import asyncio
    from app import course_compiler
    from tests.test_course_compiler import course, spec_for

    slug = client.post("/api/courses", json={"name": "规格课件"}).json()["slug"]
    base = cs.subject_dir(slug)
    facts = course()
    course_facts.save(base, facts)
    asyncio.run(course_compiler.publish(base, facts, 1, spec_for(facts.scope(1))))
    quality = client.get(f"/api/quality/courses/{slug}").json()["quality"]
    content = next(d for d in quality["dimensions"] if d["id"] == "content")
    assert content["problems"] == [facts.outlines()[1]["id"] + " 尚未生成课件"]
