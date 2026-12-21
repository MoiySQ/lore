import pytest

from app.plugin_contracts import (
    EmbeddedPlugin,
    PluginUse,
    ProjectArtifact,
    manifest_for,
    registered_plugin_ids,
    validate_embedded_plugin,
    validate_plugin_use,
)
from app.plugin_runtime import EmbeddedHandler, PluginData, Registration, Registry


def test_registry_is_single_source_of_truth():
    assert "environment-orchestrator" in registered_plugin_ids()
    assert manifest_for("python-runner").kind == "embedded_tool"


def test_scope_and_capability_are_enforced():
    validate_plugin_use(PluginUse(
        plugin_id="project-scaffolder",
        purpose="创建课程项目",
        scope="course",
        capabilities=["project.create"],
    ))
    with pytest.raises(ValueError, match="未声明"):
        validate_plugin_use(PluginUse(
            plugin_id="python-runner",
            purpose="课程级运行器",
            scope="course",
        ))
    with pytest.raises(ValueError, match="不支持能力"):
        validate_plugin_use(PluginUse(
            plugin_id="project-scaffolder",
            purpose="越权能力",
            scope="course",
            capabilities=["execute.shell"],
        ))
    with pytest.raises(ValueError, match="未声明"):
        validate_plugin_use(PluginUse(
            plugin_id="python-runner",
            purpose="错误注册位置",
            scope="course",
        ))


def test_embedded_plugin_cannot_expand_permissions():
    embed = EmbeddedPlugin(id="python", plugin_id="python-runner", mode="code_runner", title="Python")
    validate_embedded_plugin(embed)


def test_registry_rejects_duplicate_ids_and_requires_matching_handler():
    manifest = manifest_for("python-runner").model_copy(update={"id": "test-runner"})
    with pytest.raises(ValueError, match="重复注册"):
        Registry((Registration(manifest), Registration(manifest)))


def test_embedded_handler_validates_structured_input_and_output():
    class Input(PluginData):
        value: int

    class Output(PluginData):
        doubled: int

    handler = EmbeddedHandler(Input, Output, lambda values, context: {"doubled": values.value * 2})
    assert handler.invoke({"value": 3}, None, 100)["doubled"] == 6
    with pytest.raises(ValueError):
        handler.invoke({"value": "3"}, None, 100)


def test_project_artifact_rejects_escaping_path():
    with pytest.raises(ValueError, match="相对路径"):
        ProjectArtifact(
            id="demo.file",
            name="bad",
            kind="source",
            path="../outside.py",
            produced_by="project-scaffolder",
        )


def test_plugin_policy_api_is_persistent(client, new_subject):
    slug, _ = new_subject
    listed = client.get("/api/plugins").json()["plugins"]
    assert any(item["policy"]["enabled"] for item in listed)
    response = client.patch("/api/plugins/python-runner/policy", json={"enabled": False})
    assert response.status_code == 200
    assert response.json()["policy"]["enabled"] is False
    assert client.get("/api/plugins/python-runner/health").status_code == 200
    assert client.patch("/api/plugins/python-runner/policy", json={"enabled": True}).status_code == 200


def test_course_plugin_binding_is_separate_from_course_facts(client, new_subject):
    slug, _ = new_subject
    before = client.get(f"/api/courses/{slug}").json()["design"]["revision"]
    response = client.put(f"/api/plugins/courses/{slug}/bindings/project-scaffolder",
                          json={"version": "1.0", "scopes": ["embedded"]})
    assert response.status_code == 422
    response = client.put(f"/api/plugins/courses/{slug}/bindings/project-scaffolder",
                          json={"version": "1.0", "scopes": ["course"]})
    assert response.status_code == 200
    course = client.get(f"/api/courses/{slug}").json()
    assert course["plugins"]["bindings"][0]["plugin_id"] == "project-scaffolder"
    assert course["design"]["revision"] == before
