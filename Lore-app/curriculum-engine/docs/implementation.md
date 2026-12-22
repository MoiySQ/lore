# Lore Curriculum Engine 实施与验收

本文件记录课程反推引擎（LCE）已落地到桌面工程的现状。LCE 是独立包（`src/lore_curriculum/`），不导入桌面后端；两者只在后端 `app/lce_adapter.py` 通过纯 JSON 数据结构连接。

## 1. 独立设计与模拟

输入是可观察的结课成果与验收证据，引擎先反推必要能力闭包，再检查替代条件、资源、时间、先修顺序、活动重复与术语是否先解释后使用。

- `schemas.py`：`Request / AssessmentSpec / Capability / Term / EnvironmentRequirement / CurriculumPlan / LessonPlan` 等 Pydantic 模型，`record` 基类默认 `extra="forbid"`。
- `graph.py`：能力依赖闭包、拓扑排序、关键路径与传递关系。
- `reverse.py`：反向审计——从验收目标和证据逐项检查必要能力是否可达、证据是否可观察、是否存在无关内容。
- `engine.py`：`design` 生成计划（课时、分钟、环境、术语、活动），`validate` 产出每个维度的评分与 findings，`simulate` 重放学习者状态，`repair` 做有限的结构性修复，`explain` 解释节点的先修与证据。
- `binding.py` / `reverse.py`：把评估草稿（`ReverseAssessment`）和反推大纲（`ReverseOutline`）编译为引擎 `Request`，并做绑定检查（key 唯一、最终检查在最后一课、每个 requirement 都有 owner）。
- `workspace.py`：对 Python 文本工具类课程的材料做确定性核对——工作区文件、终端输出、报告文件与 `demo` 声明是否一致，支持故意错误演示区段与“边界一/二”变体的正确归属。
- `evaluation.py`：把 `validate` 与 `simulate` 的 findings 合并为报告，输出 `passed / score / coverage / findings / states`。
- `serialization.py`：计划规范化与稳定序列化（后端 `compile_outline` 使用）。

## 2. 真实模型调优与评测

调优与评测脚本在 `scripts/`：

- `real_model.py`：真实模型客户端，只接受阿里云百炼 `.cn-beijing.maas.aliyuncs.com` 的 DeepSeek/Qwen 端点，`temperature=0`、`json_object` 输出，记录 token 费用账本。
- `cost_ledger.py`：调用前预占、调用后按实际 token 结算，单轮费用上限内运行。
- `sample_courses.py`：端到端样课脚本。`outline` 先让模型产出结课实作，再反推大纲，经 `bind_assessment` → `outline_contract_errors` → `compile_outline` → 引擎 `design + evaluate` → 交叉评审（`reviewer` 必须是与主模型不同的评审模型）后写 `plan.json`。`generate_course` 以批次生成课件，每课经独立评审（阈值 85，无阻断项）、确定性材料校验、修复轮，再持久化。支持 `--resume` 从 `audit.json` 断点继续，以及只采纳已复核待定批次的 salvage 流程。
- `tune_engine.py`、`benchmark_engine.py`、`frozen_trials.py`：引擎自评、研究基准与冻结盲测。
- `wasi_replay.py`：可选的小型文本练习沙箱回放（无网络、无宿主可写挂载）。

真实长课结果（2026-12-22，`.runs/bound-v40/deepseek-v4.1-flash-1214/python/1/`）：

- 主模型 `deepseek-v4.1-flash-1214`，交叉评审 `qwen3.8-flash`，24 课 Python 本地文本工具（webtool）。
- `complete=true`、`release_approved=true`、`lessons=24`、`minimum_review_score=95`、结构校验 `passed=true score=1.0`、执行验证 `verified`、`unresolved={}`。
- 长课中暴露并修复的问题：评审对 `planned.demo` 单行伪代码摘要误判、答案材料里 strip 规则表述误判、工作区总行数/坏行行号声明误判、故意错误示范的中间输出被当成最终工作区声明、失败批次被误判后无法被 salvage。每个修复都有 `tests/test_trials.py` 回归用例（引擎测试 130 项全部通过）。

接入后端后的真实模型端到端验证（2026-12-22，`backend/scripts/verify_course_compiler.py python --all`，使用本机桌面设置中的 `deepseek-v4.1-flash-1214`，隔离临时目录 `lore-compiler-iaer2dlm`）：

- 首次真实运行在 `reverse_outline` 返回空回复（`finish_reason=length`，3960 个 completion tokens 全部被模型的 reasoning 流用完）；`reverse_assess` 也因 4200 预算触发过一次截断重试。提高两个反推角色的输出预算（`reverse_assess=9000`，`reverse_outline=max(12000+课数×400, …)`，上限 30000，含 `test_model_runtime.py` 断言）后恢复任务成功。
- 结果为 `status=ready`、`completed_lessons=3`、结构校验通过并写入 `course-facts.json`；经 API 实际检查了 3 课阅读正文、9 道练习的即时反馈、3 个验收入口，`engine_findings=0`、`engine_score=1.0`、`coherence_score=100`、质量评估 `status=passed score=100`、`checked_lessons=3`、`exercise_count=9`、`checkpoint_count=3`。该轮 20 次请求、约 9.56 万 token、估算费用约 $0.052（含一次失败重试与一次缓存命中）。

## 3. 桌面接入

后端 `app/course_pipeline.py` 的 `plan()` 已切换为反推链：

1. `PlanningStrategy.select` 决定深度、路线与课数（1–120）。
2. `course_reverse.plan_with_engine` 通过 `Run` 做结构化模型调用：`reverse_assess`（结课实作与可观察证据/失败条件/检查项）→ `reverse_outline`（每课目标、前置、示范、练习、证据、恢复、覆盖检查项，以及课程核心术语 terms 与本地实践环境 environments，每课声明首次讲解术语 terms 与使用环境 environment）→ `reverse_review`（独立审校，返回 findings；阻断项 evidence 必须逐字引用 outline/assessment/contract 的真实原文或序列化 JSON 片段，否则先行返修）。若有阻断项，把当前大纲（current_outline）与阻断意见一起交给 `reverse_outline` 修订后进入下一轮审校，最多 5 轮；阻断意见落在 assessment 上时先修订 assessment 再重写大纲；审校仅在能力既不在 contract.known、更早课也不在本课 terms 时判缺少前置，load 以 demo/practice 在 minutes_per_lesson 内可完成为准；冲突时 load 优先（删减或后移，不向已满课堆叠新前置与步骤）；5 轮后仍有阻断抛 `ReverseError("outline_review", ...)`，HTTP 422 且不写半成品。
3. 本地 `compile_reverse` 先做确定性反推审计（课数、先修顺序与闭包、检查项唯一绑定与最终验收归属、阶段承接、术语与环境声明/引用完整性），再调引擎 `design_curriculum` 与 `validate_curriculum`；不通过抛 `ReverseError("engine_reject", ...)` 或对应 `outline_*` 错误码，不写入半成品。
4. `facts_from_plan` 把引擎计划投影为 `CourseFacts`（能力、课时、验收、术语表与课时环境），经 `plan_quality` 与 `run_curriculum_gate` 后写入 `course-facts.json`。

课件链沿用原逐课生成结构，但 scope 与节点来自新的 `CourseFacts`：`activities` → 语义复核 → `explain` / `example` → 复核与至多两轮修复 → `LessonSpec` → `course_validation_runtime.validate_lesson_spec` → `course_compiler.publish`。已验证 24 课、30 课、3 课类型都能在新链生成；无 `course-facts.json` 的历史课程保持只读回退（`curriculum.yaml`）。

`preset/skills/course-compiler/SKILL.md` 增加了 `reverse_assess` / `reverse_outline` / `reverse_review` 三个角色规范；`Run.call` 用 JSON Schema 约束输出并在 Schema/事实校验失败时做有限修复，推理模型输出预算不足（空回复/截断）时自动放宽并重试。`course_model_router.py` 把这三个角色归入深度模型角色；`model_calling.py` 为 `reverse_assess`（9000）、`reverse_outline`（随课数缩放，上限 30000）与 `reverse_review`（18000–24000）设定输出预算；`reverse_review` 在推理耗尽预算时最多放宽一次（18k→27k），仍无结论则快速失败并提示压缩审校范围。`lce_adapter.py` 负责引擎计划与 `CourseFacts` 的双向投影（含术语与环境）；`course_runtime.py` 对三个反推角色做形状归一化。旧的分阶段提案链（`course_stages.py`、`Proposal` 提案路径、`lce_shadow_mode` 实验开关）已移除；`MilestonePlan` 仍作为 `CourseFacts.plan` 的数据模型保留。

## 4. 兼容与边界

- 旧课程、旧学习记录与 `curriculum.yaml` 只读兼容；`verified` 在缺少 `course-facts.json` 时回退检查旧路径。
- 模型产生的任何能力/课时/证据都要经过 Schema 校验与引擎校验，未通过不落盘。
- 真实模型调用只在显式 `--real` 或桌面用户配置的模型中发生；测试统一使用 `LORE_E2E_FIXTURE=1` 固定回复，不调用真实模型、不访问用户学习数据。
- 实操类课程的环境与执行验证仍受本机隔离能力限制，不能隔离时如实标记未验证，不宣称绕过限制。
