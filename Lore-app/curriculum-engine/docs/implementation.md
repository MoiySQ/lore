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

### 2.1 长课稳定性调优（2026-12-23）

- `workspace._declared_output_blocks` 只接受带输出语言标签的围栏（`text/txt/console/output/plaintext`），不再把紧邻的 `python` 代码闭合围栏误判为输出声明；新增回归用例后引擎测试 137 项全部通过。
- `structure_first_use` 在节点声明 `introduces` 时仍会扫描该课 `demo` 中出现的结构，`first.setdefault` 以真实首次使用为准；避免“本课示范已经用到 else，却被判为提前使用”。
- `planned_content_errors` 对含 Tab 的契约 token 同时按原文与可视化写法（`[Tab]`、`<Tab>`、`（Tab）`、`⇥`、`\t`）匹配，避免合理图示被当作改写了练习数据。
- `_planned_tokens` 不再按 ASCII 逗号拆分预期数字（`坏行行号2,3,5,7,9` 保持为一个结果），并排除预期/核对描述，避免把计划中的结果说明误当成必须逐字出现在 `practice` 的样本数据。
- 长课批量生成时若计划沿用此前课时的练习数据（“用第N课练习的……”），`previous` 上下文现在携带各前置课时计划中的 `原练习` 原文；大纲提示词要求练习自包含，内容提示词要求先查前课材料、修复提示词要求保留 planned 已明确的预期结果并修正输入数据，评审提示词不再建议改写 planned 明确写出的预期输出。
- 评审提示词明确 workspace 字符串的行数计算规则（末尾 `\n` 是最后一行结束符，中间连续两个 `\n` 才产生空行），要求评审逐行核对实算 stdout/report 后才能报告缺行，避免对完整材料误判。
- 大纲确定性校验新增 `python_outline_data_errors`：从 `planned.practice` 提取 `N行：...` 数据示例，逐行推算空行/Tab 编辑、有效行数、坏行号；当计划声明的行数、有效行数或坏行号与输入数据自相矛盾时，在生成前报错并要求修正计划，而不是把矛盾留给作者和评审反复拉扯。
- 工作区回放修正：`canonicalize_workspace` 与 `workspace_verification` 在回放 `other.txt` 等变体时，按声明先把变体改名为程序读取的主输入 `data.txt` 再运行，不再把“文件名不同”误报成 FileNotFoundError 并改写正确输出；评审同时收到回放实测的 `stdout`/`report` 与匹配结果。
- 生成与修复提示词要求复习课完整贴出当前 `main.py`（即使计划写“保持不变”）；复习课沿用上一课主程序逻辑，空坏行时终端保留历史输出“坏行行号：”（空串）而 `report.txt` 写“坏行行号：无”；评审与修复提示阻止为迎合输出描述而修改历史代码。`planned.practice` 中“临时改名并恢复”等流程动作由确定性契约检查（生成内容缺改名/替换，或缺少“恢复/改回/还原”即判改写计划）与评审双重把关；计划正文中出现多个文件（如 `other.txt` 的“共4行”）时，行数断言只核对主输入文件。`strip()` 示意只需在真正讲授该方法的正文里精确解释，复习课复用代码不强制重讲。
- 评审提示明确：带 workspace 的示范数据由引擎在示范前自动插入可见换行/Tab 图示与精确 PowerShell 写入命令，课件解释中写“系统会在示范前准备好 data.txt/输入材料”并省略重复手工创建步骤属于合法表述，不得因此判 blocking；只有计划明确要求学员亲手建文件或练习要求自行修改/改名/恢复而正文未给步骤时才检查手动步骤。
- `tests/test_trials.py` 覆盖输出围栏识别、首次使用扫描、Tab 契约归一化、计划算术自洽、改名恢复流程、其他文件行数忽略、复习课 strip 解释与改名回退语义。
- 2026-12-23 真实验证：`deepseek-v4.1-flash-1214` 生成 Python 24 课长课（8 批×3 课，`qwen3.8-flash` 独立评审），最终 `complete=true`、`release_approved=true`、`lessons=24`、`minimum_review_score=95`、结构校验 `passed=true score=1.0`、`unresolved=[]`；运行产物在 `.runs/stage3-long-v47`（不入库）。
- 2026-12-23 清链后的后端真实模型回归（`backend/scripts/verify_course_compiler.py python --all`，隔离目录 `lore-compiler-all-b44657cf`）：`deepseek-v4.1-flash-1214` 生成并验证全部 3 课，`status=ready`、`engine_score=1.0`、`engine_findings=0`、质量评估 `status=passed score=100`、`checked_lessons=3`、`exercise_count=9`，全部阅读正文、练习即时反馈与验收入口通过；16 次请求、73.45 秒、0 次修订。

### 2.2 大纲审校驱动的有界课时增长（2026-12-23）

- 真实失败日志暴露的闭环缺口：自动契约的 `lesson_count` 为 `None`，`PlanningStrategy` 曾把 7 条复合 `must_have` 当作 7 课、每课 45 分钟；独立审校在 load 维度反复要求拆课或删改 `must_have`，但固定课数大纲规则禁止增减课时，修订角色只能原样返回 7 课，最终 5 轮审校以 `outline_review` 失败。
- 契约反推：`course_planning.lesson_scope_units` 把 `must_have` 中的“与/和/及/以及/、/；/，”等复合主题拆成可独立教学的能力单元；自动课数按单元数取值并限制在 12–120 之间。该示例的 AI 攻防双主线目标得到 22 个能力单元，对应 22 课。
- 独立审校新增可选字段 `additional_lessons`（0–8）：仅当审校明确以 load 阻断指出某课在 `minutes_per_lesson` 内无法完成必需内容、且通过删减/压缩/后移仍无法解决时，允许建议新增课时。全课增长上限为 `max(2, min(8, 初始课数 // 4))`，且总课数不超过 120；`contract.must_have` 不能借加课改变。
- 后端 `course_pipeline.plan` 仅在用户目标未显式写死课数（`requested_count(goal) is None`）时把 `allow_lesson_growth=True` 传给 `plan_with_engine`；用户说“固定 7 课”等明确要求时保持锁定并禁用增长。获批后 `reverse_plan` 更新合同课时、把 `lesson_change` 与增长后的课时数交给修订角色按拆分说明重排全部大纲，后续 `facts_from_plan`、编译、验收绑定与 `CourseFacts` 均按新课时生成；每轮仍有总上限与 `outline_contract_errors` 结构校验兜底。
- 另外把 `repair_rule` 纳入模型响应缓存键，避免提示词/修订规则升级后仍命中旧缓存得到旧结论；独立审校若对同一份未修改大纲连续两轮给出相同阻断问题，直接返回明确的 `outline_review` 失败而不是空转剩余审校轮次。
- 2026-12-23 下午进一步修复真实复测暴露的审校边界与增长闭环问题：
  - 明确“大纲不是课件”：`environments[].setup` 只对环境依赖与操作可复现性负责（选定的一套镜像/标签、端口映射、库、模型、数据集、路径与命令），本课要运行的训练/采集/审计脚本、应用骨架、漏洞样例、阈值和公式由后续课件生成阶段的 demo/practice/recover 与材料给出。审校不得因 setup 未内嵌脚本全文、阈值或公式而标 environment/assessment blocking，也不得要求把完整脚本源码塞进 setup；只有缺少必需依赖、模型、数据、权限能力，或安装/启动/端口命令明显不可用，才可判环境阻断。
  - 大纲提示词要求环境只选一套确定的工具/镜像/模型并让端口、登录方式与启动命令和所选版本匹配，同时保留全部必需能力（不可为简化换成静态 nginx 之类更弱的环境）；发现端口/命令错误时指出具体错误并给出正确命令。
  - 审校提示在允许增长时要求“拆课/加课必须在 `additional_lessons` 填新增课数”；`_review_requests_lesson_split` 识别“拆分为独立课时/拆到独立课时/拆成两节/新增一课”等表达并排除“无需拆课/不建议拆分为两课/不得新增课时”等否定句。
  - 审校循环改为 `while review_round < review_rounds`：某轮批准增长（包括原定最后一轮）时为该轮追加一次修订+审校机会并重设规划预算，不再在批准后立即抛 `outline_review`；用户/合同锁定课数时审校规则明确 `additional_lessons` 必须为 0。
- 2026-12-23 18:37 真实复测（用户原始 `e1c6a1f3-...` 任务的“AI 攻防与信息安全双主线”目标，`deepseek-v4.1-flash-1214`，隔离 root `lore-compiler-ai-rmv4q408`，任务 `fb1811ba-657a-4447-8b08-68cbdb9b72dd`）：审校驱动的有界增长真实发生 22→24→26→27 课（上限 5），6 次修订、17 次规划请求、22 次总请求、411.87 秒、估算费用 $0.1379；最终 `status=ready`、`outline_count=27`、`engine_score=1.0`、`engine_findings=0`、`coherence=100`，首课阅读、3 道练习与 1 个验收入口通过，27 课均在同一能力闭包中并覆盖 4 个阶段验收点；该轮 `quality=80.7 review` 仅因默认只生成首课、其余 26 课无正文 (可加 `--all-lessons` 全量生成)，不是规划失败。

### 2.3 逐课生成闭环补强（2026-12-23 晚）

- **确定性判分**：`activities` 角色明确要求选项答案键唯一且 `answer_key` 的 0 起算下标与 `correct` 互相对应；`validate_activities` 同时检查答案键下标与正确选项一致性，避免审校误报和练习判分错误。`selected` 只能是答案键之一或空串。
- **跨段一致性返修**：当语义复核指出 `explain` / `example` 与权威任务（`activities`）矛盾且被指字段未改动时，不再直接报“未改动被指出的字段”，而是把解释与示例两段连同 `activities` 的判分依据一起交给模型核对并整体重写冲突段落，再以 `explain+example` 为被审对象复核；若仍无改动则明确失败，避免空转重试。
- **活动规则确定性检查**：同一组 `activities` 因复核而重试时，除原样重放外也接受返回题目、正确项、答案键、选项集合与解析完全一致的结果，防止模型在题面未变时触发无意义返修。
- **对自身产出的反思**：用户目标要求“总结/反思/改进”时，课程必须真实包含反思任务、验收与练习内容；`course_facts` / `course_compiler` 的确定性检查与修复提示会拦截缺少反思环节的产物。
- **真实性否定句**：`课程不随课发放样例文件` 这类否定表述不再被当成“随课发放附件”的虚假能力声明。
- **长交付物**：`OutputField.value` 上限提升到 8000 字符，允许结课整理课提交多行成果记录，不再把完整交付摘要判成超长。
- **长课实测**：`deepseek-v4.1-flash-1214`（交叉评审 `qwen3.8-flash`）续跑 30 课 Python 课程至 30/30 完成，最终 `ready`、质量 `100`、连贯性 `100`、结构校验 `1.0`，覆盖 30 个能力与 4 个阶段验收；总请求 199、返修 43、估算费用约 $0.445、耗时约 908 秒。该轮 30 课均由反推大纲驱动，课程含 90 道练习与 4 个阶段验收。

接入后端后的真实模型端到端验证（2026-12-22，`backend/scripts/verify_course_compiler.py python --all`，使用本机桌面设置中的 `deepseek-v4.1-flash-1214`，隔离临时目录 `lore-compiler-iaer2dlm`）：

- 首次真实运行在 `reverse_outline` 返回空回复（`finish_reason=length`，3960 个 completion tokens 全部被模型的 reasoning 流用完）；`reverse_assess` 也因 4200 预算触发过一次截断重试。提高两个反推角色的输出预算（`reverse_assess=9000`，`reverse_outline=max(12000+课数×400, …)`，上限 30000，含 `test_model_runtime.py` 断言）后恢复任务成功。
- 结果为 `status=ready`、`completed_lessons=3`、结构校验通过并写入 `course-facts.json`；经 API 实际检查了 3 课阅读正文、9 道练习的即时反馈、3 个验收入口，`engine_findings=0`、`engine_score=1.0`、`coherence_score=100`、质量评估 `status=passed score=100`、`checked_lessons=3`、`exercise_count=9`、`checkpoint_count=3`。该轮 20 次请求、约 9.56 万 token、估算费用约 $0.052（含一次失败重试与一次缓存命中）。

## 3. 桌面接入

后端 `app/course_pipeline.py` 的 `plan()` 已切换为反推链：

1. `PlanningStrategy.select` 决定深度、路线与课数（1–120）。
2. `course_reverse.plan_with_engine` 通过 `Run` 做结构化模型调用：`reverse_assess`（结课实作与可观察证据/失败条件/检查项）→ `reverse_outline`（每课目标、前置、示范、练习、证据、恢复、覆盖检查项，以及课程核心术语 terms 与本地实践环境 environments，每课声明首次讲解术语 terms 与使用环境 environment）→ `reverse_review`（独立审校，返回 findings 与可选 additional_lessons；阻断项 evidence 必须逐字引用 outline/assessment/contract 的真实原文或序列化 JSON 片段，否则先行返修）。若有阻断项，把当前大纲（current_outline）与阻断意见一起交给 `reverse_outline` 修订后进入下一轮审校，初始最多 5 轮；每次批准增长会为当前轮追加一轮“修订+审校”并重设规划预算。阻断意见落在 assessment 上时先修订 assessment 再重写大纲；审校仅在能力既不在 contract.known、更早课也不在本课 terms 时判缺少前置，load 以 demo/practice 在 minutes_per_lesson 内可完成为准；冲突时 load 优先（删减或后移，不向已满课堆叠新前置与步骤）。当合同/用户未锁定课数且审校指出 load 阻断、现有课时确实无法容纳必需内容时，按 2.2 节的有界增长机制批准新增课时并要求按拆分说明重排大纲；否则维持原课时。同一份未修改大纲连续出现相同阻断，或审校轮次耗尽后仍有阻断，抛 `ReverseError("outline_review", ...)`，HTTP 422 且不写半成品。
3. 本地 `compile_reverse` 先做确定性反推审计（课数、先修顺序与闭包、检查项唯一绑定与最终验收归属、阶段承接、术语与环境声明/引用完整性），再调引擎 `design_curriculum` 与 `validate_curriculum`；不通过抛 `ReverseError("engine_reject", ...)` 或对应 `outline_*` 错误码，不写入半成品。
4. `facts_from_plan` 把引擎计划投影为 `CourseFacts`（能力、课时、验收、术语表与课时环境），经 `plan_quality` 与 `run_curriculum_gate` 后写入 `course-facts.json`。

课件链沿用原逐课生成结构，但 scope 与节点来自新的 `CourseFacts`：`activities` → 语义复核 → `explain` / `example` → 复核与至多两轮修复 → `LessonSpec` → `course_validation_runtime.validate_lesson_spec` → `course_compiler.publish`。已验证 24 课、30 课、3 课类型都能在新链生成；无 `course-facts.json` 的历史课程保持只读回退（`curriculum.yaml`）。

### 3.1 用户可见错误与运行日志

- 课程任务只向 UI 返回稳定的错误码与面向用户的说明（`errors.course_user_error` / `COURSE_CODE_*`）；校验 finding、审校评审细节、异常堆栈与技术性日志不进入公开响应。
- 每个课程任务的运行期记录追加写入 `data/runtime-logs/course-jobs/<job-id>.jsonl`（`app/runtime_log.py`），包含阶段事件、模型调用摘要、异常堆栈与校验/质量结果；沿用脱敏规则，单行超过 40000 字符截断。任务失败时由后台保留完整记录供排查。
- 任务详情与列表接口经 `course_jobs.public_job` 清洗；`/api/course-jobs/{id}/runtime-log` 下载该任务的日志文本，AI 开课历史中的失败任务提供“下载运行日志”按钮。没有日志文件的历史任务回退导出数据库中的已脱敏运行记录。

`preset/skills/course-compiler/SKILL.md` 增加了 `reverse_assess` / `reverse_outline` / `reverse_review` 三个角色规范；`Run.call` 用 JSON Schema 约束输出并在 Schema/事实校验失败时做有限修复，推理模型输出预算不足（空回复/截断）时自动放宽并重试。`course_model_router.py` 把这三个角色归入深度模型角色；`model_calling.py` 为 `reverse_assess`（9000）、`reverse_outline`（随课数缩放，上限 30000）与 `reverse_review`（18000–24000）设定输出预算；`reverse_review` 在推理耗尽预算时最多放宽一次（18k→27k），仍无结论则快速失败并提示压缩审校范围。`lce_adapter.py` 负责引擎计划与 `CourseFacts` 的双向投影（含术语与环境）；`course_runtime.py` 对三个反推角色做形状归一化。旧的分阶段提案链（`course_stages.py`、`Proposal` 提案路径、`lce_shadow_mode` 实验开关）已移除；`MilestonePlan` 仍作为 `CourseFacts.plan` 的数据模型保留。

## 4. 兼容与边界

- 旧课程、旧学习记录与 `curriculum.yaml` 只读兼容；`verified` 在缺少 `course-facts.json` 时回退检查旧路径。旧的课程生成与学习交互链（`/api/courses/learn`、`/api/courses/generate`、`course_planning.generate_course`、`CourseStudio` 回退分支等）已移除，不再有浏览器端的课程与学习入口。
- 模型产生的任何能力/课时/证据都要经过 Schema 校验与引擎校验，未通过不落盘。
- 真实模型调用只在显式 `--real` 或桌面用户配置的模型中发生；测试统一使用 `LORE_E2E_FIXTURE=1` 固定回复，不调用真实模型、不访问用户学习数据。
- 实操类课程的环境与执行验证仍受本机隔离能力限制，不能隔离时如实标记未验证，不宣称绕过限制。
