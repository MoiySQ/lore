# 知序课程系统架构复审

更新时间：2026-12-20

## 结论

课程生成链的核心已经从“多角色直接写课件”重构为可恢复的课程编译器链：

```text
用户目标
→ LearningContract
→ CourseFacts / MilestonePlan
→ LessonSpec
→ activities / explain / example / review
→ 结构与事实门禁
→ 局部修复
→ ArtifactManifest 编译
→ 发布
→ 学习运行时与进度状态机
```

当前主要架构风险已经从课程对象模型转移到边界管理：

1. 新的持久化课程任务链和旧聊天 `build_confirm` 展示链仍同时存在。
2. 课程归档曾只按账号隔离，现已补上工作区绑定和旧归档兼容。
3. 课时详情曾绕过统一进度状态机，现已改为使用 `next_statuses` 和统一进度 API。
4. 长课仍可能遭遇供应商推理输出失控，必须在供应商适配层处理，不能在课程门禁中吞掉异常。

## 现有运行链路

### 课程创建与规划

- `frontend/components/CourseStudio.tsx` 负责输入、访谈、任务提交和轮询。
- `backend/app/course_jobs.py` 负责任务状态、恢复、取消、单课重建和预算计量。
- `backend/app/course_planning.py` 只负责把用户意图转换成规划策略。
- `backend/app/course_pipeline.py` 负责规划、单课设计和阶段编排。
- `backend/app/course_facts.py` 保存契约、事实、里程碑、课时和生成任务对象。

### 生成、校验和发布

- `course_stages.py` 把 `activities`、`explain`、`example`、`review` 角色分开。
- `course_gates.py` 做结构、目标覆盖、难度递进、事实一致性和跨课时门禁。
- `course_compiler.py` 生成课件、练习和产物清单。
- `course_runtime.py` 记录耗时、请求数、token、缓存命中和恢复次数。

### 模型调用

- `model_runtime.py` 负责模型家族、能力探测、推理参数和供应商预设。
- `model_calling.py` 负责角色预算、超时、重试、输出上限和统一调用协议。
- `llm.py` 负责 OpenAI、Anthropic、SSE、JSON 提取和流式错误分类。

### 学习运行时

- `course_progress.py` 是唯一的课时状态机。
- `CourseGraphView` 保存课程快照并通过 `onProgress` 更新界面。
- `NodeDetail`、`LessonView`、`PracticeSheet` 都使用同一组进度 API。
- 工作区通过 `workspace_ctx` 绑定到课程读写、课件文件、归档和学习记录。

## 策略模块边界

适合做策略模块的功能必须满足两个条件：输入输出稳定，变化主要来自配置、供应商或课程类型。

| 策略 | 当前归属 | 允许变化的内容 |
| --- | --- | --- |
| 模型家族与供应商能力 | `model_runtime.py` | JSON、工具、推理、上下文、SSE 能力 |
| 角色调用预算 | `model_calling.py` | timeout、重试、输出上限、成本等级 |
| 课程规划路由 | `course_planning.py` | 短课、项目课、长课、课时预算 |
| 领域规则 | `course_domains.py` | 编程、数据、语言、设计、管理等领域风险 |
| 课程模板 | `course_templates.py` | 讲解、结果题、代码任务、项目交付结构 |
| 质量门禁 | `course_gates.py` | 阻断级别、领域门禁和评分阈值 |
| 缓存与 single-flight | `course_pipeline.py`、`course_runtime.py` | TTL、缓存键、并发合并、预算 |
| 前端阶段映射 | `CourseJobHistory.tsx`、`CourseStudio.tsx` | 状态文案、失败恢复和进度展示 |

策略模块不能修改课程事实、不能绕过状态机，也不能把失败转成成功。

## 必须重新设计的部分

这些问题继续打补丁会扩大双轨逻辑，应该按边界重设计。

### 1. 旧聊天建课入口

`backend/app/routers/chat.py` 和 `frontend/components/ChatView.tsx` 仍保留 `build_confirm`。它可以继续作为历史会话的展示格式，但新建课、重试和恢复必须只调用 `course_jobs`。下一步是把聊天事件转换成 `CourseJobRequest`，保留旧消息字段用于回放。

### 2. 长课程生成协议

长课的阶段拆分、复核范围和恢复点应该以 `LessonSpec` 版本为单位。当前供应商异常推理内容必须在 `llm.py` 的协议层被分类为 `provider_protocol_error`，并保存已完成课时，不能重复整段上下文。

### 3. 课程事实与前端状态

前端目前通过 `CourseDetail` 快照展示事实，任务面板通过 `CourseJob` 展示生成状态。两者需要统一 `course_revision` 和 `lesson_revision`，否则课程更新后旧页面可能继续显示旧课时。

### 4. 研究资料

研究结果应从搜索摘要升级为带 URL、内容哈希、证据片段和抓取时间的 `ResearchPack`。这是数据模型重设计，不能继续在提示词中追加来源字符串。

### 5. 质量报告

示例执行检查目前允许 `skipped`。下一步应明确“本机不可执行”的外部限制，或者在领域模板中提供可执行验证器。跳过不能被计入通过率。

## GitHub 项目能力的采用边界

- Agent 编排项目适合借鉴状态机、事件流、重试和工具协议。保留本项目轻量任务调度器，避免桌面端引入完整代理框架。
- OpenAI Agents、Hermes 等项目适合借鉴模型路由、工具 schema、结构化输出和 tracing。模型调用协议已经集中到 `model_runtime.py`、`model_calling.py` 和 `llm.py`。
- LangGraph 类工作流适合借鉴节点、并行、条件分支和持久化检查点。课程事实和编译器仍应由本项目维护，避免工作流框架成为第二事实来源。
- LangChain、DSPy 类项目适合借鉴评测和模板优化。当前阶段优先保留确定性门禁，等待真实课程样本后再引入自动提示优化。

移植 GitHub 代码前必须确认许可证、运行时依赖、桌面离线约束和数据持久化模型。可以移植协议适配和通用组件，不能直接移植会自行写课程事实或吞异常的 agent loop。

## 当前已验证与未完成

- 后端全量：`463 passed, 5 skipped`
- 前端组件：`140 passed`
- 前端生产构建：通过
- 已真实验证：Web、英语阅读、项目管理、界面设计、CSV 数据课程，各 3 课
- 长课程：Python 25 课只完成大纲和前 7 课，第 8 课因供应商持续输出异常推理内容失败，不能视为完整通过

未完成项：

- 旧 `build_confirm` 入口尚未完全收敛为任务适配层
- 供应商关闭推理参数在 DeepSeek 网关上仍需协议探测
- 全量桌面 Playwright 仍有旧 UI 断言需要迁移
- 真实供应商六类课程的完整长课矩阵尚未全部完成

## 可复现验证命令

```powershell
backend/.venv/Scripts/python.exe -m pytest -q backend/tests
backend/.venv/Scripts/python.exe -m compileall -q backend/app backend/scripts
Set-Location frontend
npm run lint
npm run test:component -- --run
npm run build
```

