"""Deterministic lesson compiler. Only the manifest commits a publication."""
from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from typing import Literal, Self
from decimal import Decimal, InvalidOperation

from markdown_it import MarkdownIt
from pydantic import Field, field_validator, model_validator

from .course_validation import validate_publication
from .course_templates import compare_result
from .course_facts import VERSION, CourseFacts, Fact, Key, LessonKey, Text, canonical, digest, load
from .learning_contract import CHECKPOINT_ANCHOR
from .lesson_paths import lab_rel, lab_solution_rel, lesson_rel
from .yaml_out import dump_yaml
from . import embedded_python


class Choice(Fact):
    question: Text
    options: list[Text] = Field(min_length=2, max_length=5)
    correct: int = Field(ge=0, le=4, strict=True, description="唯一正确选项的下标，从 0 开始，必须小于选项数")
    hint: Text
    why: Text

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.correct >= len(self.options):
            raise ValueError(f"正确项下标越界，应从 0 到 {len(self.options)-1}，请重新核算正确项")
        seen = {}
        for index, option in enumerate(self.options):
            normalized = " ".join(option.split()).casefold()
            if normalized in seen:
                raise ValueError(f"选项重复，下标 {seen[normalized]} 和 {index} 仅大小写或空白不同，"
                                 "请替换为含义不同的干扰项，并重新核对唯一正确项")
            seen[normalized] = index
        return self


class Task(Fact):
    instruction: Text
    fixture: str = Field(min_length=1, max_length=4000)
    expected: str = Field(min_length=1, max_length=4000)
    hint: Text
    explanation: Text
    sample_code: str = Field(default="", max_length=6000)

    @model_validator(mode="after")
    def check(self) -> Self:
        if not self.fixture.strip() or not self.expected.strip():
            raise ValueError("输入与输出不能为空")
        return self


class OutputField(Fact):
    name: str = Field(min_length=1, max_length=50, pattern=r"^[^\r\n=]+$")
    meaning: Text
    # 程序的标准输出可以是多行文本（多个 print 或循环输出），因此 value 允许换行；
    # 单行数字/标签题仍只占一行，长度上限保持有界。
    value: str = Field(min_length=1, max_length=2000)


class ResultTask(Fact):
    instruction: Text
    fixture: str = Field(min_length=1, max_length=4000)
    outputs: list[OutputField] = Field(min_length=1, max_length=8)
    hint: Text
    explanation: Text
    sample_code: str = Field(default="", max_length=6000)
    answer_policy: Literal["exact_result", "tolerance_result"] = "exact_result"
    tolerance: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def check(self) -> Self:
        if len({field.name for field in self.outputs}) != len(self.outputs):
            raise ValueError("输出字段名称不能重复")
        if not self.fixture.strip() or any(not field.value.strip() for field in self.outputs):
            raise ValueError("输入与输出不能为空")
        if self.sample_code.strip():
            if len(self.outputs) != 1:
                raise ValueError(
                    "编程任务（sample_code 非空）的 outputs 只能有 1 个字段，"
                    "其 value 是示例程序的完整标准输出；不要把 stdout 与 exit_code 或标签拆成多项"
                )
            try:
                actual = embedded_python.run(self.sample_code)
            except (SyntaxError, embedded_python.RunnerError):
                actual = None
            if actual is not None:
                expected = self.outputs[0].value
                same = (actual.strip().replace("\r\n", "\n")
                        == expected.strip().replace("\r\n", "\n"))
                if not same:
                    raise ValueError(
                        f"apply.sample_code 实际输出为 {actual!r}，但 outputs 中 "
                        f"{self.outputs[0].name!r} 的标准值为 {expected!r}；"
                        "请把标准值改为程序完整标准输出（不含 output_text=、exit_code 等标签），并同步修订解析"
                    )
        # Reconcile explicit numeric assignments in the final explanation.
        # Do not infer answers from examples or run model-supplied code.
        for field in self.outputs:
            if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", field.value):
                continue
            pattern = (rf"(?<![A-Za-z0-9_]){re.escape(field.name)}\s*=\s*"
                       r"([+-]?\d+(?:\.\d+)?)(?=\s*(?:$|[,，。；;、\n`]))")
            values = re.findall(pattern, self.explanation)
            if values and Decimal(values[-1]) != Decimal(field.value):
                raise ValueError(f"{field.name} 的标准值与解析中最终给出的值不一致，请按输入重算并统一")
        if self.answer_policy == "tolerance_result":
            try:
                expected = Decimal(self.outputs[0].value) if len(self.outputs) == 1 else None
                tolerance = Decimal(self.tolerance or "")
            except (InvalidOperation, ValueError):
                expected = None
                tolerance = None
            if (expected is None or not expected.is_finite() or tolerance is None
                    or not tolerance.is_finite() or tolerance <= 0):
                raise ValueError("容差题必须提供唯一有限数值与正数绝对容差")
        elif self.tolerance is not None:
            raise ValueError("仅容差题允许设置误差范围")
        return self

    @property
    def expected(self) -> str:
        if len(self.outputs) == 1:
            return self.outputs[0].value
        return "\n".join(f"{field.name}={field.value}" for field in self.outputs)

    @property
    def submission(self) -> str:
        descriptions = "\n".join(f"- {field.name}：{field.meaning}" for field in self.outputs)
        if len(self.outputs) == 1:
            tolerance = f"\n允许绝对误差不超过 {self.tolerance}。" if self.tolerance else ""
            return f"只提交 {self.outputs[0].name} 的值，无需字段名称或额外说明。\n{descriptions}{tolerance}"
        template = "\n".join(f"{field.name}=<值>" for field in self.outputs)
        return f"按如下模板逐行提交，等号两侧不加空格。\n\n{block(template)}\n\n{descriptions}"


class Activities(Fact):
    quick: Choice
    apply: ResultTask
    challenge: Choice
    assessment: Task | None

    def validate_for(self, scope: dict) -> None:
        if bool(scope["lesson"]["checkpoint"]) != bool(self.assessment):
            raise ValueError("仅里程碑末课须有独立验收")
        if self.assessment and self.apply.fixture.strip() == self.assessment.fixture.strip():
            raise ValueError("独立验收必须更换输入")
        questions = {" ".join(item.question.split()).casefold() for item in (self.quick, self.challenge)}
        if len(questions) != 2:
            raise ValueError("快速自测和变式题重复")
        domain = scope.get("domain")
        domain_id = getattr(domain, "domain_id", None) or (
            domain.get("domain_id") if isinstance(domain, dict) else None
        )
        if domain_id == "programming" and not self.apply.sample_code.strip():
            taught = set(scope["lesson"].get("teaches") or [])
            building: list[str] = []
            for capability in scope.get("capabilities") or []:
                if isinstance(capability, dict):
                    cid, kind, name = (
                        capability.get("id"), capability.get("kind"), capability.get("name") or "",
                    )
                else:
                    cid = getattr(capability, "id", None)
                    kind = getattr(capability, "kind", None)
                    name = getattr(capability, "name", "") or ""
                if kind == "construction" and (not taught or cid in taught):
                    building.append(str(name or cid))
            if building:
                raise ValueError(
                    f"本课在编程领域教授构建类能力（{'、'.join(building[:3])}），apply 必须提供完整可运行的 "
                    "sample_code 编程实操，只比较示例程序的完整标准输出；禁止用空 sample_code 的纯文本填空代替编程任务"
                )


_markdown = MarkdownIt("commonmark")


def _validate_body(body: str) -> None:
    lines = body.split("\n")
    for token in _markdown.parse(body):
        if token.type == "fence":
            start, end = token.map
            # CommonMark accepts implicit EOF closure. Published lessons must
            # close the fence explicitly or the next exercise becomes code.
            if end <= start + 1 or not re.fullmatch(
                r"(?:[ \t]*>)*[ \t]*" + re.escape(token.markup[0]) + r"{%d,}\s*" % len(token.markup),
                lines[end - 1],
            ):
                raise ValueError("代码围栏未闭合")
            if token.info.strip().casefold().split()[:1] in (["python"], ["py"]):
                try:
                    ast.parse(token.content)
                except SyntaxError as exc:
                    raise ValueError(f"Python 示例语法错误，第 {start + 1 + (exc.lineno or 1)} 行") from exc
            lines[start:end] = [""] * (end - start)
        elif token.type == "heading_open" or any(
            child.type in {"link_open", "image"} or
            (child.type == "html_inline" and re.search(r"<a\b", child.content, re.I))
            for child in token.children or ()
        ) or (token.type == "html_block" and re.search(r"<a\b", token.content, re.I)):
            raise ValueError("标题、指令和导航由编译器生成，HTML 示例请使用行内代码或代码围栏")
    if any(re.match(r"^\s*(?:#{1,6}\s|:::)", line) for line in lines):
        raise ValueError("标题、指令和导航由编译器生成")
    prose = "\n".join(line for line in lines if not line.lstrip().startswith("|"))
    paragraphs = [" ".join(block.split()) for block in re.split(r"\n[ \t]*\n", prose) if block.strip()]
    substantive = [block for block in paragraphs if len(block) >= 55]
    if len(substantive) != len(set(substantive)):
        raise ValueError("正文有重复段落")
    if any(len(block) > 480 and not re.match(r"[-*+] |\d+[.)] ", block) for block in paragraphs):
        raise ValueError("正文有过长的连续段落")


class Section(Fact):
    title: str = Field(min_length=2, max_length=60, pattern=r"^[^\n\r#\[\]]+$")
    body: str = Field(min_length=60, max_length=6500)
    uses: list[Key] = Field(min_length=1)

    def validate_for(self, scope: dict) -> None:
        if missing := set(self.uses) - {c.id for c in scope["capabilities"]}:
            raise ValueError(f"未教授的能力 {sorted(missing)}。uses 只能从 {[c.id for c in scope['capabilities']]} 中逐字复制")
        if self.title.strip() in ("随堂自测", CHECKPOINT_ANCHOR):
            raise ValueError("章节名称与练习入口重复")
        _validate_body(self.body)


class Finding(Fact):
    target: Literal["explain", "example", "activities"]
    field: Literal["quick", "apply", "challenge", "assessment", "title", "body", "uses"]
    perspective: Text
    blocking: bool
    evidence: Text
    issue: Text
    fix: Text

    @model_validator(mode="after")
    def check_field(self) -> Self:
        activity = self.field in {"quick", "apply", "challenge", "assessment"}
        if activity != (self.target == "activities"):
            raise ValueError("评审字段必须属于指定对象")
        return self


class Review(Fact):
    findings: list[Finding] = Field(max_length=6)

    def grounded(self, objects: dict) -> Self:
        """Only a finding grounded in the submitted object can block publication."""
        ungrounded = []
        for finding in self.findings:
            if finding.target not in objects:
                raise ValueError(f"评审目标 {finding.target} 不属于本次指定对象")
            target = objects[finding.target]
            if isinstance(target, dict):
                value = target.get(finding.field)
            else:
                value = getattr(target, finding.field, None)
            def strings(item):
                if isinstance(item, str):
                    yield item
                elif isinstance(item, dict):
                    for child in item.values():
                        yield from strings(child)
                elif isinstance(item, list):
                    for child in item:
                        yield from strings(child)
            raw = value.model_dump() if isinstance(value, Fact) else value
            evidence = finding.evidence
            compact = lambda text: re.sub(r"\s+", "", text)
            verified = any(evidence in text for text in strings(raw))
            if not verified and isinstance(raw, (dict, list, str, int, float, bool)):
                serialized = canonical(raw)
                verified = evidence in serialized or compact(evidence) in compact(serialized)
            if not verified:
                # Reviewers sometimes include the field name while quoting a
                # scalar field. Accept that JSON fragment without accepting a
                # paraphrase of the value.
                wrapped = canonical({finding.field: raw})
                verified = evidence in wrapped or compact(evidence) in compact(wrapped)
            if finding.blocking and not verified:
                ungrounded.append(f"{finding.target}.{finding.field}")
        if ungrounded:
            fields = "、".join(dict.fromkeys(ungrounded))
            raise ValueError(f"{fields} 的阻断意见必须逐字引用该字段原文，请重新核对证据")
        return self


class LessonSpec(Fact):
    id: LessonKey
    source_hash: str
    explain: Section
    example: Section
    activities: Activities
    review: Review
    revisions: list[Finding] = Field(default_factory=list)
    lab_files: dict[str, str] = Field(default_factory=dict, max_length=30)

    @field_validator("lab_files")
    @classmethod
    def check_lab_files(cls, value: dict[str, str]) -> dict[str, str]:
        return check_lab_files(value)

    def validate_for(self, scope: dict) -> None:
        if self.id != scope["lesson"]["id"] or self.source_hash != digest(scope):
            raise ValueError("课程事实已变化")
        self.activities.validate_for(scope)
        for section in (self.explain, self.example):
            section.validate_for(scope)
        if self.explain.title == self.example.title:
            raise ValueError("章节名称重复")
        if set(scope["lesson"]["teaches"]) - set(self.explain.uses + self.example.uses):
            raise ValueError("本课能力未全部讲解")
        if any(f.blocking for f in self.review.findings):
            raise ValueError("评审仍有阻断项")


def check_lab_files(value: dict[str, str]) -> dict[str, str]:
    """Validate the text materials that are actually shipped with one lesson."""
    binary_suffixes = {
        ".exe", ".dll", ".sys", ".pdb", ".drv", ".ko", ".bin", ".iso", ".img",
        ".vmdk", ".vdi", ".ova", ".zip", ".7z", ".rar", ".gz", ".dmp", ".pcap", ".pcapng",
    }
    total = 0
    for name, data in value.items():
        if (not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,79}", name)
                or name.startswith("/") or ".." in name.split("/") or "\\" in name
                or name.casefold() == "readme.md"
                or any(name.casefold().endswith(suffix) for suffix in binary_suffixes)
                or name.casefold().startswith(".lore/")):
            raise ValueError("lab_files 路径必须是安全的相对路径，且不能覆盖 README.md")
        text = str(data or "")
        if len(text.encode("utf-8")) > 12000:
            raise ValueError(f"随课文件 {name} 超过 12KB 上限")
        total += len(text.encode("utf-8"))
    if total > 40000:
        raise ValueError("本课随课文件总计超过 40KB 上限")
    return value


class LabFiles(Fact):
    files: dict[str, str] = Field(default_factory=dict, max_length=30)

    @field_validator("files")
    @classmethod
    def check_files(cls, value: dict[str, str]) -> dict[str, str]:
        return check_lab_files(value)


class ArtifactManifest(Fact):
    compiler_version: str = VERSION
    lesson_id: LessonKey
    source_hash: str
    spec_hash: str
    artifacts: dict[str, str]


def paths(index: int, key: str) -> tuple[str, ...]:
    return (lesson_rel(index, key, "md"), lesson_rel(index, key, "quiz.json"),
            lab_rel(index), lab_solution_rel(index), f"specs/{key}.json")


def lab_asset_rel(index: int, name: str) -> str:
    return f"lab/{index:04d}-stage/{name}"


def manifest_path(key: str) -> str:
    return f"manifests/{key}.json"


legacy_manifest_path = "manifests/legacy-course.json"


def block(value: str) -> str:
    fence = "`" * max(3, 1 + max(map(len, re.findall("`+", value)), default=0))
    return f"{fence}\n{value}\n{fence}"


def render_body(body: str) -> str:
    # Accepted fence languages from the bundled engine's format contract.
    languages = set("cpp sh bash shell term html js javascript ts typescript json python py "
                    "text plain markdown md http yaml yml toml sql ini diff mermaid powershell java".split())
    lines = body.splitlines()
    for token in _markdown.parse(body):
        if token.type == "fence" and token.info.strip().lower() not in languages:
            start = token.map[0]
            lines[start] = lines[start].partition(token.markup)[0] + token.markup + "text"
    return "\n".join(lines)


def compile_files(scope: dict, spec: LessonSpec) -> dict[str, str]:
    spec.validate_for(scope)
    row = scope["lesson"]
    index, key = row["sequence"], row["id"]
    page, quiz, lab, solution, source = paths(index, key)
    activities = spec.activities
    anchor = "随堂自测"

    def choice(item: Choice, tier: str) -> dict:
        return dict(q=item.question, opts=item.options, ans=item.correct, hint=item.hint, why=item.why, tier=tier)

    def prompt(task: Task | ResultTask) -> str:
        submission = (task.submission if isinstance(task, ResultTask)
                      else "提交实际运行结果、作品内容或其他可复核证据，并逐项自查验收要求。")
        return f"{task.instruction}\n\n输入材料\n\n{block(task.fixture)}\n\n{submission}"

    task = activities.apply
    result = dict(q=prompt(task), tier="独立实操", hint=task.hint, kind="开放题",
                  answer=task.expected, expected_output=task.expected, why=task.explanation,
                  answer_policy=task.answer_policy, tolerance=task.tolerance,
                  criteria="结果与要求的格式一致", task_id=f"{key}.apply", fixture_id=f"{key}.apply.input")
    if task.sample_code:
        result["sample_code"] = task.sample_code
    bank = {anchor: [choice(activities.quick, "快速自测"), result, choice(activities.challenge, "进阶挑战")]}
    intro, demo = spec.explain, spec.example
    md = ["---\n" + dump_yaml({"title": row["title"], "goal": row["goal"]}).strip() + "\n---",
          f"## {intro.title}", render_body(intro.body), f"继续学习 [{demo.title}](#lesson-section-2)",
          f"## {demo.title}", render_body(demo.body)]
    md.extend(f"::: environment {environment_id}\n:::" for environment_id in row.get("environments", []))
    md.extend(f"::: plugin {tool.id}\n:::" for tool in row.get("embedded_tools", []))
    md.extend(["[进入随堂自测](#lesson-section-3)", f"## {anchor}", f"::: quiz L1 锚点：{anchor}\n:::"])
    check = row["checkpoint"]
    if check:
        task = activities.assessment
        criteria = check["evidence"]
        bank[CHECKPOINT_ANCHOR] = [dict(kind="开放题", q=prompt(task), criteria=criteria,
                                       answer=f"{task.expected}\n\n{task.explanation}",
                                       task_id=f"{key}.assessment", fixture_id=f"{key}.assessment.input")]
        md.extend([f"## {CHECKPOINT_ANCHOR}", check["task"], f"::: quiz L3 锚点：{CHECKPOINT_ANCHOR}\n:::"])
    else:
        criteria = result["criteria"]
    task_id = bank[CHECKPOINT_ANCHOR][0]["task_id"] if check else result["task_id"]
    md.append(f"[查看实操任务](../{lab})")
    brief = f"任务编号 `{task_id}`\n\n{prompt(task)}"
    guide = f"# 参考解\n\n{brief}\n\n## 预期结果\n\n{block(task.expected)}\n\n{task.explanation}"
    if task.sample_code:
        guide += f"\n\n## 参考示例\n\n{block(task.sample_code)}"
    files = {
        page: "\n\n".join(md) + "\n", quiz: canonical(bank), source: canonical(spec),
        lab: f"# 实操任务\n\n{brief}\n\n## 自查清单\n\n" + "\n".join(f"- {v}" for v in criteria.splitlines()),
        solution: guide,
    }
    for name, data in sorted(spec.lab_files.items()):
        files[lab_asset_rel(index, name)] = data
    return files


def verified(base: Path, index: int, key: str, facts: CourseFacts | None = None, *,
             outlines: list[dict] | None = None) -> bool:
    marker = base / manifest_path(key)
    try:
        if not marker.is_file():
            return _legacy_verified(base, index, key, facts)
        manifest = ArtifactManifest.model_validate_json(marker.read_bytes())
        facts = facts or load(base)
        if not facts or manifest.compiler_version != VERSION or manifest.lesson_id != key:
            return False
        scope = facts.scope(index, outlines=outlines)
        required = paths(index, key)
        spec = LessonSpec.model_validate_json((base / required[-1]).read_bytes())
        spec_ok = manifest.spec_hash == digest(spec)
        assets = [p for p in manifest.artifacts if p.startswith(f"lab/{index:04d}-stage/")]
        expected = set(required) | set(assets)
        return (scope["lesson"]["id"] == key and manifest.source_hash == digest(scope)
                and spec_ok
                and set(manifest.artifacts) == expected
                and all(digest((base / path).read_bytes()) == manifest.artifacts[path] for path in expected))
    except (OSError, ValueError, IndexError, KeyError):
        return False


def _legacy_verified(base: Path, index: int, key: str, facts: CourseFacts | None) -> bool:
    """Read-only integrity check for legacy markdown lessons migrated from YAML."""
    marker = base / legacy_manifest_path
    if not marker.is_file():
        return False
    record = json.loads(marker.read_text(encoding="utf-8"))
    facts = facts or load(base)
    if (not facts or record.get("version") != 1
            or record.get("facts_hash") != digest(facts)):
        return False
    artifacts = record.get("artifacts")
    if not isinstance(artifacts, dict):
        return False
    lesson = lesson_rel(index, key, "md")
    if lesson not in artifacts:
        return False
    expected = [lesson]
    quiz = lesson_rel(index, key, "quiz.json")
    if quiz in artifacts:
        expected.append(quiz)
    return all(
        (base / path).is_file() and digest((base / path).read_bytes()) == artifacts[path]
        for path in expected
    )


async def publish(base: Path, facts: CourseFacts, index: int, spec: LessonSpec) -> None:
    scope = facts.scope(index)
    files = compile_files(scope, spec)
    manifest = ArtifactManifest(lesson_id=spec.id, source_hash=spec.source_hash, spec_hash=digest(spec),
                                artifacts={path: digest(data.encode()) for path, data in files.items()})
    # The shared index is a projection, not part of a single lesson's artifact set.
    files["lab/README.md"] = "# 实操任务\n\n" + "\n".join(
        f"- [第 {i} 课]({lab_rel(i)[4:]})" for i in range(1, facts.contract.lessons + 1)
        if i == index or (base / lab_rel(i)).is_file())
    marker = manifest_path(spec.id)
    files[marker] = canonical(manifest)
    with TemporaryDirectory(dir=base, prefix=".compile-") as temp:
        stage = Path(temp)
        for path, data in files.items():
            (stage / path).parent.mkdir(parents=True, exist_ok=True)
            (stage / path).write_bytes(data.encode())
        problems = validate_publication(
            stage, facts, index, stage / paths(index, spec.id)[0], stage / paths(index, spec.id)[1]
        )
        if problems:
            raise ValueError("课程校验未通过 " + "、".join(str(p.get("message"))[:160] for p in problems[:8]))
        if load(base) != facts or not verified(stage, index, spec.id, facts):
            raise ValueError("课程版本已改变，取消发布")
        # Replace the marker last. On a filesystem error restore the previous publication.
        previous = stage / ".previous"
        promoted = []
        try:
            for path in files:
                destination = base / path
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.exists():
                    (previous / path).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(destination, previous / path)
                os.replace(stage / path, destination)
                promoted.append(path)
        except OSError:
            for path in reversed(promoted):
                if (previous / path).exists():
                    os.replace(previous / path, base / path)
                else:
                    (base / path).unlink(missing_ok=True)
            raise
