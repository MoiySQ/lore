# Lore 的课程生成与学习运行时

后续功能取舍见[课程生成的产品方向与改动准则](../../docs/course-direction.md)。下文记录当前实现与开发验收方式。发行版目标是生成时由系统完成评审，普通学习者直接使用课件。

[产品示例](../../README.md#看看一门课怎样展开) · [本地开发与验证](README.md) · [课程角色规范](../preset/skills/course-compiler/SKILL.md)

以汇总 CSV 销售额为例。规划时要明确金额列、可用工具和独立验收要求。出题时确定一份新表和判分规则。讲解与示例只拿到任务说明和输出格式，示例另用一组数据。最后由编译器把课件、题目和答案写入同一版本。这样，换掉示例不会悄悄改变验收题的标准答案。

## 从目标到可阅读的课件

| 阶段 | 产物和约束 | 主要入口 |
| --- | --- | --- |
| 理解目标 | `LearningContract` 记录已知能力、环境、成果、限制、必学项与验收要求。用户给出的课数和时间限制参与范围计算。 | [规划策略](backend/app/course_planning.py)、[资料检索](backend/app/course_research.py) |
| 反推大纲 | `reverse_assess` 从交付成果反推验收检查项，`reverse_outline` 按验收证据反推每课能力、标题、示范、练习、证据与恢复安排，并声明课程核心术语（terms）与本地实践环境（environments），每课绑定首次讲解的术语与实际使用的环境。独立审校 `reverse_review` 检查大纲、验收与契约在术语、环境、先修、阶段容量和验收覆盖上是否一致：阻断项必须逐字引用原文证据；修订时把当前大纲与阻断意见一起交给 `reverse_outline`，补前置与术语、压缩或拆分超载内容，再审校；冲突时 load 优先（删减或后移，不向已满课堆叠新前置与步骤），审校把同课 terms 内首次讲解的能力视为正在教学而非缺少前置；最多审校 5 轮，仍有阻断则失败；阻断意见落在 assessment 上时先修订 assessment 再重写大纲。确定性引擎绑定检查项与课时，计算能力闭包、先修关系、顺序、时间预算、资源与环境约束，并模拟学习路径；不满足约束的提案先按规则返修。 | [反推编排](backend/app/course_reverse.py)、[引擎适配](backend/app/lce_adapter.py)、[反向审计](../curriculum-engine/src/lore_curriculum/reverse.py) |
| 投影与校验 | 引擎计划经校验后投影为 `CourseFacts`：里程碑含阶段成果与课时，课时引用能力，能力记录先修关系与需求编号。再检查能力依赖、需求覆盖和课程图；通过后保存 `course-facts.json`，从同一份事实生成大纲、图谱与单课上下文。 | [课程事实](backend/app/course_facts.py)、[质量检查](backend/app/course_gates.py)、[课程存储](backend/app/curriculum_store.py) |
| 设计课时 | `activities` 先产出快速自测、独立实操和进阶挑战。里程碑末课另有独立验收。编程领域教授构建类能力（`kind=construction`）的课时，`apply` 必须是带完整可运行 `sample_code` 的编程实操，只比较程序标准输出，禁止用空 `sample_code` 的纯文本填空替代。`explain` 和 `example` 各生成一个 `Section`，并核对引用的能力。 | [生成编排](backend/app/course_pipeline.py)、[角色数据结构](backend/app/course_compiler.py) |
| 复核与返修 | `review` 把问题定位到具体对象、字段和证据。示例或参考代码与课文规则冲突、缺少已声明校验、照抄示例得不到所述结果、概念口径自相矛盾等影响正确性或可复现性的问题必须标为阻断项，不能降格为建议放过。先修题目，再修受影响的讲解或示例。`activities`、`explain` 与 `example` 的局部修订只允许改被指出的字段，且必须真实改动这些字段（原样返回会被拒绝并带反馈重试），同时保持题面、材料、示例代码与输出口径一致。修改题目后重新核对两段课文。最多两轮内容返修，仍有阻断项则失败。 | [生成编排](backend/app/course_pipeline.py) |
| 编译与发布 | `LessonSpec` 生成课件、实操材料、参考解答与规格文件。示例代码先由受控运行时执行或做静态语法检查；没有产生自动执行动作时验证状态记为 `unverified`（未验证），不会记为 `passed`。临时目录通过校验后逐个替换文件，最后写入 `manifests/<课时 ID>.json`。文件操作出错时尝试回滚。 | [编译器](backend/app/course_compiler.py)、[发布校验](backend/app/course_validation.py)、[验证运行时](backend/app/course_validation_runtime.py) |
| 学习与验收 | 阅读页加载课件与练习。作答记录关联题目版本。完成验收课时还需核对前置课、材料与提交记录，进度在课程事务内更新。 | [阅读页](frontend/components/LessonReader.tsx)、[学习记录](backend/app/learning_activity.py)、[进度](backend/app/course_progress.py) |

## 哪些工作可以并行或复用

规划阶段为结构化模型调用循环：`reverse_assess` 先给出验收任务、证据、失败条件与检查项；`reverse_outline` 再按学习契约、验收证据和可选资料摘要反推课时、术语与环境；`reverse_review` 独立审校大纲并返回 findings，无阻断即通过；有阻断时把当前大纲与阻断意见（evidence/suggestion）带入下一轮 `reverse_outline` 修订并再审校，最多 5 轮，仍存在阻断则失败。课数与范围仍由[规划策略](backend/app/course_planning.py)决定，单门课程范围为 1 至 120 课。模型输出由 [Run 运行时](backend/app/course_runtime.py) 做 Schema 归一化与有限返修（空回复或截断时按需放宽输出预算），随后由独立引擎完成确定性校验和投影；失败会返回 422 并给出原因，不会写入半成品。

引擎位于 `Lore-app/curriculum-engine`，不导入桌面工程：`reverse.py` 检查从验收要求反推能力时的证据覆盖、替代条件与候选剪枝；`engine.py` 负责 `design / validate / simulate / repair / explain`；`binding.py` 把验收检查项绑定到唯一课时的证据所有者并要求最终检查落在最后一课；`workspace.py` 核对可执行材料、多输入变体与示范输出的字面一致性；`graph.py` 与 `evaluation.py` 处理依赖图、先后关系与分维度评分。适配层 `lce_adapter.py` 把 `CourseFacts` 反译成引擎请求，并把通过的引擎计划投影回 `CourseFacts`。课件生成、复核、编译与发布仍沿用原有链路与同一套发布校验。

只保留一套事实格式：`course-facts.json`（`course-compiler.4`）是课程大纲、进度与课件编译的唯一事实源；缺少事实文件、旧版 `course-compiler.3`、没有发布清单或没有匹配源码哈希的课件都不会被当作已发布课程展示。旧版仅含 `curriculum.yaml` 的课程先用 `backend/scripts/migrate_legacy_course_facts.py` 备份并迁移为事实文件（保留原有课时 ID 与标题），再删除旧解析、回退和兼容分支；迁移不会删除课件或学习进度。迁移脚本还会为手写的旧 `lessons/*.md` 生成 `manifests/legacy-course.json` 哈希清单，运行时仅以只读方式校验并展示这些历史课件，不再读取 `curriculum.yaml`。命令见[运行诊断](README.md#运行诊断)。

课件按课序生成，前面的材料需要先通过核验。同一课内，原理与示例可以并行写作。正常情况下每课经过出题、讲解、示例和联合复核四次角色调用。缓存命中、重试、拆分复核与返修都会改变实际请求数。联合复核的证据无效或遇到特定网关错误时，系统会分开检查题目和课文，保留阻断项。

[调用运行时](backend/app/course_runtime.py) 按编译器版本、模型配置、角色规则、Schema 和输入区分缓存。复用前重新校验对象，同时到达的相同请求可共享结果；独立审校带阻断项的失败结果不会写入缓存，重试一定重新请求审校。缺少 `Section.uses` 时可以从本课已确定的能力补全，缺失的题目或答案仍需模型修复。请求、输入和输出 token、耗时按生成单元计入预算。长课规划按阶段数调整请求上限。

资料检索（`course_research.py`）保存 `search_status`（`ok` / `partial` / `failed` / `disabled`）、每个查询的提供方、命中数与失败原因、每个来源的 `source_type` 与抓取日期、每个证据块的来源与摘录。资料是课程设计的参考输入，不替代事实校验；研究摘要按内容摘要缓存，只有有效来源和证据块进入后续大纲提示。课程详情会把检索状态、查询记录与证据来源原样投影给前端，某条查询失败时仍保留其他有效来源并显式标注缺口。

修改供应商兼容逻辑时，先区分[端点协议](backend/app/provider_adapters.py)、[模型能力与探测](backend/app/model_runtime.py)和[调用参数](backend/app/model_calling.py)。修改课程范围或学科要求时，分别检查规划策略与[领域策略](backend/app/course_domains.py)。这些策略共享同一套发布校验。

## 中断后从哪里继续

[课程任务](backend/app/course_jobs.py) 使用 `course-jobs-v2.sqlite3` 保存任务、模型选择、阶段、错误和完成课数。[任务轮询](frontend/lib/useCourseJobPolling.ts) 按任务 ID 读取状态。每个用户同时只能有一个排队、执行或取消中的任务。

| 发生的情况 | 处理方式 |
| --- | --- |
| 提交任务 | `PUT /api/course-jobs/{id}` 使用 UUID 标识请求。正常流转为 `queued → running → ready`。选择只生成首课时，`ready` 只表示本次请求的范围已完成。 |
| 主动停止 | 排队时可直接进入 `cancelled`。执行中先进入 `cancelling`，停止后进入 `cancelled`。 |
| 服务中断 | 重启后，原 `running` 任务重新排队，原 `cancelling` 任务标记为 `cancelled`。恢复时从第一课逐一核对清单、事实摘要和文件哈希，遇到第一节无效课时即停止计入完成数。 |
| 失败或取消 | `POST /api/course-jobs/{id}/retry` 可将 `failed` 或 `cancelled` 任务重新排队。换模型重试会改变调用缓存，已发布课件仍按清单核验。 |
| 单课重建 | 对指定课时请求重新生成，跳过该课原有产物的快速返回。新材料通过复核和编译后再替换。已完成任务不会回到排队状态。 |

## 质量报告、续跑与成本可观测

[课程任务](backend/app/course_jobs.py) 的公开 `metrics` 只暴露进度、token、估算费用、请求数与 `cost_by_stage`（`design` / `lessons` / `review` 三个阶段的请求数、耗时与估算费用），不向前端返回审校 findings、校验明细、修复记录、失败回执或原始调用记录；这些运行期诊断写入数据目录 `runtime-logs/course-jobs/<任务 ID>.log`，失败时由用户下载后发给开发者。任务页只在失败时显示面向学习者的提示（预算、质量检查或内部问题），并明确区分“下载运行日志”与“继续重试”；运行期异常不再直接显示代码细节。

`POST /api/course-jobs/estimate` 接收与创建课程任务相同的目标、范围、联网设置、模型与可选契约，使用和真正生成相同的 `PlanningStrategy`（课数与需求范围一致）返回预计节点数、本次生成节点数、请求数、token、耗时区间、费用区间或 `token_only`，并在界面「开始反推」前展示估算依据。任务详情也附带同一口径的 `estimate`。估算按模型价格表计算，仅作预算参考，实际扣费以服务商账单为准；生成完成后按阶段汇总实际调用费用，未配置价格的模型显示 token 估算。

课程概览中的「课程质量报告（按需检查）」调用本地 `GET /api/quality/courses/{slug}?sample_size=5`，由[课程门禁](backend/app/course_gates.py)按结构、目标覆盖、正文与练习抽样给出分维度评分、待改进项和状态，不调用大模型。缺少 `course-facts.json` 的旧版课程会返回不可用并提示。报告中的 `unverified` 表示该实操证据未在隔离环境执行（如纸笔、纯文本课程），是“未验证”而不是“已通过”；课件验证记录同样区分 `passed` 与 `unverified`，界面把没有自动执行证据的示例显示为「未验证」并说明未运行过示例代码。评分与问题清单只是复核线索，不能替代人工试学、独立复算和真实模型验证。

## 如何验收一门课

1. **检查覆盖与顺序。** 对照用户原话，把每项必学要求对应到课时和最终验收。抽取一条依赖链，检查新工具、术语和文件格式是否在首次使用前讲清楚。
2. **独立复算。** 用题面给出的输入推导结果。代码类示例经人工检查后在隔离环境运行，记录工具版本与输出。设计和管理类任务按交付证据评审，允许多种合理方案。
3. **换样本验收。** 先交一个已知错误的结果，再交正确结果，核对反馈、提示、草稿和验收记录。切换课程并重启，检查位置和作答是否属于原课程。
4. **验证恢复。** 在课间或复核阶段中断任务，记录任务 ID、最后一节有效课和恢复后的请求数。核对已发布课件、缺失材料与重试结果。
5. **分开统计质量与成本。** 按相同模型、目标、生成范围和检索设置比较冷启动与缓存复用。分别记录首课时间、整课时间、实际请求、缓存命中、返修和 token 用量，区分供应商返回值与估算值。

[真实模型验证脚本](backend/scripts/verify_course_compiler.py) 会检查课数、阅读材料、三道题的正误反馈和验收入口。脚本使用生成的答案测试判分路径。答案本身是否正确、示例能否在指定环境运行、引用是否可靠，仍需独立核实。运行条件和恢复命令见[桌面工程指南](README.md#真实模型与费用)。

## 学习路径展示：课程思维导图

- 课程页的“路线图谱”和聊天右栏课程图谱统一使用 `frontend/components/CourseMindMap.tsx` 渲染：以课程目标为根节点，向右展开阶段分支，再展开各课时节点；连接线用 SVG 贝塞尔曲线，节点、折叠、阶段筛选、状态图例与详情选中全部为可访问的 DOM 元素，不再依赖 Cytoscape 画布。
- 视口自适应（初始、窗口 resize、重置按钮）把整棵树放入画布并保留至少 28px 留白，缩放限制在 `0.35–1.1`；手动滚轮缩放、拖拽平移或双击聚焦课时后，窗口 resize 不再强制重置视口，只有点击“重置图谱视口”或课程/布局变化才重新适配。按钮位于画布内部时不会被画布的拖拽捕获吞掉 click。
- 课程页顶部 tab 仍为“路线图谱 / 已归档 / 随课资料”；聊天右栏的“图谱与大纲”默认显示大纲，可展开导图，右栏分屏与大纲折叠交互不变。
- 标题支持中英文长文本换行（`min-w-0 flex-1 break-words`），不会撑破节点；`tests/desktop/ui-layout.spec.ts` 覆盖窗口矩阵自适应、手动缩放保持、重置适配、长标题不溢出和暗色模式，`tests/e2e/courses.spec.ts`、`ui-round4.spec.ts`、`chat-subject-graph.spec.ts` 覆盖课程页与聊天右栏的图谱入口。
