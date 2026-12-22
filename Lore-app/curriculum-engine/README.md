# Lore Curriculum Engine（LCE）

从“结课要交付什么、凭什么算交付”反推课程大纲、能力先修与每课节点设计的确定性引擎。它是独立包（仅依赖 `pydantic`），不导入桌面后端；桌面工程通过 `lore-desktop/backend/app/lce_adapter.py` 以 JSON 数据调用它。

## 目录

```text
src/lore_curriculum/
  schemas.py         Request / Capability / Term / EnvironmentRequirement / CurriculumPlan 等模型
  graph.py           能力依赖闭包、拓扑排序、关键路径与传递关系
  reverse.py         从验收证据反向审计必要能力、证据可观察性与无关内容
  engine.py          design / validate / simulate / repair / explain
  evaluation.py      合并校验与模拟 findings，产出 passed / score / coverage
  binding.py         评估草稿绑定：requirement/key 唯一、final 在最后一课、每项有 owner
  workspace.py       文本工具类课件的确定性材料核对（文件、输出、报告、演示声明）
  serialization.py   计划规范化与稳定序列化
scripts/
  real_model.py      真实模型客户端（百炼 DeepSeek/Qwen，JSON 输出，费用账本）
  cost_ledger.py     调用预算预占与按 token 结算
  sample_courses.py  真实模型端到端样课：反推大纲 → 课件批次 → 独立评审 → 修复
  tune_engine.py / benchmark_engine.py / frozen_trials.py   自评与冻结评测
  wasi_replay.py     可选的小型文本练习沙箱回放（无网络、无宿主可写挂载）
tests/               130 项 pytest（引擎规则、绑定、材料核对、回放、试跑）
benchmarks/          开发与冻结案例
docs/                实施现状与 research-to-implementation 映射
```

## 测试

```powershell
cd Lore-app/curriculum-engine
python -m pytest -q
```

测试不需要网络或真实模型。

## 真实模型样课（显式付费运行）

`scripts/sample_courses.py` 读取桌面本地设置中的百炼供应商凭据（或环境变量 `LORE_REAL_API_KEY`），模型调用按 token 记账写入 `.runs/cost-ledger-real.json`（`.runs/` 不进 Git）。示例：

```powershell
cd Lore-app/curriculum-engine
python scripts/sample_courses.py --model deepseek-v4.1-flash-1214 --real --subject python --run 1 --revision cross --output-root .runs/bound-v40
# 失败后续跑：把 --resume 加到同一 --output-root
```

说明：

- `--revision cross` 时主模型负责生成，评审模型自动用另一家模型（如 qwen3.8-flash）做交叉评审；`--resume` 从 `.runs/.../audit.json` 断点继续，只采纳通过服务端复核（score ≥ 85 且无 blocking）的批次。
- 输出目录包含 `plan.json`、`lesson-NNN.md`、`GLOSSARY.md`、`audit.json`、`report.json` 等。`report.json` 的 `complete`、`release_approved`、`lessons`、`minimum_review_score` 是验收信号；`release_approved=true` 要求结构校验通过、执行验证通过、全部课时通过复核。
- 一次已验收的 24 课真实长课：`deepseek-v4.1-flash-1214` + `qwen3.8-flash`，`minimum_review_score=95`，`structural_validation.score=1.0`，`execution=verified`，`release_approved=true`（`.runs/bound-v40/deepseek-v4.1-flash-1214/python/1/`，本地运行产物不入库）。

## 与桌面工程的连接

`course_pipeline.plan()` → `course_reverse.plan_with_engine()`：

1. 模型输出 `reverse_assess`（结课实作、可观察证据、失败条件、检查项）与 `reverse_outline`（逐课目标/先修/示范/练习/证据/恢复/覆盖，以及课程核心术语 terms 与本地实践环境 environments）；`reverse_review` 独立审校大纲、验收与契约是否一致（至多 5 轮：有阻断则把当前大纲与 evidence/suggestion 交给修订再审，load 冲突时优先删减或后移，同课 terms 内首次讲解的能力不算缺少前置；阻断落在验收上时先修订 assessment）。`Run.call` 负责 JSON Schema 约束与有限修复。
2. `compile_reverse` 把大纲编译为引擎 `Request`，调用 `design_curriculum` 与 `validate_curriculum`；不通过则抛错（HTTP 422），不写入半成品。
3. `facts_from_plan` 把引擎计划投影为桌面 `CourseFacts`，经 `plan_quality` 与课程图校验后保存 `course-facts.json`。
4. 逐课 `activities` / `explain` / `example` / 复核 / 编译 / 验证沿用原有管线，但输入来自新的事实模型；术语与环境随计划投影到课程术语表与课时作用域。

桌面后端 `lore-desktop/backend` 的测试通过 `LORE_E2E_FIXTURE=1` 使用固定回复，隔离数据目录，不调用真实模型。历史无 `course-facts.json` 的课程保持只读回退到 `curriculum.yaml`。
