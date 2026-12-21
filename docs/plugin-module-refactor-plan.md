# Lore 插件模块改造计划

## 1. 计划目标

本计划用于把 Lore 的插件模块收敛为面向开发者的内部扩展框架，并在此基础上增加课程生成阶段的环境模拟验证能力。

最终目标有四个：

1. 插件注册位置、能力、权限、生命周期和输入输出协议统一由 manifest 与注册表管理。
2. 插件只由 Lore 内部代码注册和调用，不向普通用户暴露安装、启用、禁用、配置或发现能力。
3. 通过受控的课程验证运行时执行简单、可重复的检查，帮助生成器修正课件中的命令、路径、输出和产物描述。
4. 任何进入正式课件的执行性内容都具备可追溯的验证证据，无法验证的内容必须明确标记。

插件系统不提供插件市场、动态安装、第三方插件包、用户插件管理页或通用插件配置接口。本轮也不开放任意 shell、网络访问或依赖安装能力。

## 2. 当前项目基础

### 2.1 已存在的模块

| 模块 | 当前职责 | 改造后的定位 |
| --- | --- | --- |
| `backend/app/plugin_contracts.py` | 插件 manifest、surface、插件使用声明和校验 | 稳定协议层，继续作为唯一契约来源 |
| `backend/app/plugins.py` | 内置插件注册表和规划提示 | 唯一注册入口和能力发现入口 |
| `backend/app/plugin_runtime.py` | 内嵌插件、环境插件和项目插件 handler | 统一 handler 生命周期和输入输出校验 |
| `backend/app/plugin_policies.py` | 插件启用、设计和课程范围策略 | 由版本、运行环境和开发者配置决定的内部策略层 |
| `backend/app/course_plugins.py` | 课程插件绑定、候选和增强 | 课程级插件绑定与验证结果消费 |
| `backend/app/environment_runtime.py` | 环境 provision、start、health、stop、cleanup | 课程环境生命周期基础设施 |
| `backend/app/project_scaffolder.py` | 创建课程工作区和项目清单 | 验证工作区和课程产物的基础创建器 |
| `backend/app/routers/plugins.py` | 插件查询、运行、绑定和环境入口 | API 访问层，新增验证运行 API |
| `backend/app/course_pipeline.py` | 课时内容生成、复核和发布 | 接入验证计划、执行结果和修订闭环 |
| `frontend/app/settings/layout.tsx` | 设置侧边栏 | 继续保持用户级设置，不恢复插件管理入口 |

### 2.2 已完成的基础改造

- `PluginSurface` 已统一为 `course`、`lesson`、`environment`、`artifact`、`embedded`。
- `PluginManifest.surfaces` 已成为插件可注册位置的唯一声明。
- 课程绑定、课件内嵌、环境运行和项目创建均校验 manifest surface。
- 插件管理页、功能开关页和设置导航入口已移除。
- 旧 manifest 没有 `surfaces` 时可以按 `kind` 推导兼容值。
- 内置插件已经通过同一个注册表登记。
- 插件列表、插件策略和插件运行状态不作为普通用户产品概念展示。

### 2.3 当前限制

- `environment_runtime.py` 的 CPU 和内存限制目前主要是声明级限制。
- Windows 下 `_process_environment()` 仍保留较宽的继承环境，尚未完成凭据和敏感变量过滤。
- 当前课时质量报告中的执行检查仍然是 `skipped`。
- 当前环境运行时适合受控的本地 scaffold，还不能作为任意脚本安全沙箱。
- 课程增强可以预览和撤销，但还没有把验证结果纳入课时生成的正式修订闭环。

以上限制必须在开放更强的执行能力前处理。

## 3. 目标架构

### 3.1 插件分类

插件是 Lore 内部实现新课程能力的扩展单元，只保留以下几类职责：

1. **课件工具**
   - Python 受限运行器
   - 结果预览器
   - 表单或模拟器

2. **课程环境**
   - 本地课程环境编排
   - 受控 Python 或 Node 工作区
   - Web Lab 等本地实践环境

3. **课程产物**
   - 项目脚手架
   - 报告、数据集、图像或源文件生成
   - 产物检查和清单写入

课程规划、模型调用、普通设置和核心课程事实继续由 Lore 核心模块负责，不再为了复用而包装成插件。

插件边界遵循以下原则：

- 插件由应用代码、版本配置或内部开发调试配置注册，普通用户无法发现或管理插件。
- 课程绑定属于课程数据模型，表示课程需要哪项内部能力，不表示用户拥有插件控制权。
- 插件可以被替换、停用或灰度运行，但这些操作属于开发、发布和故障回滚流程。
- 前端使用课程、课时、环境和生成任务接口，不直接依赖插件 ID、manifest、surface 或权限模型。
- 新能力优先以稳定的业务协议接入，只有具备独立生命周期、资源边界或可替换实现时才进入插件层。

### 3.2 新增课程验证运行时

新增内置插件建议命名为：

```text
course-validation-runtime
```

建议 manifest：

```json
{
  "id": "course-validation-runtime",
  "version": "1.0",
  "kind": "environment_provider",
  "display_name": "课程验证运行时",
  "description": "在受控课程工作区中执行结构化验证动作并返回证据。",
  "surfaces": ["environment", "lesson", "artifact"],
  "capabilities": [
    "validation.run",
    "validation.inspect",
    "validation.match",
    "validation.collect_artifact"
  ],
  "permissions": ["workspace.read", "workspace.write"],
  "entrypoint": "internal",
  "status": "runtime"
}
```

它和 `python-runner` 的职责不同：

- `python-runner` 面向学习者的课件交互。
- `course-validation-runtime` 面向课程生成和发布前验证。
- 前者强调即时反馈。
- 后者强调可重复、可审计和证据留存。

## 4. 统一协议设计

### 4.1 新增验证数据结构

在 `backend/app/plugin_contracts.py` 中增加稳定的数据模型：

```python
class ValidationAction(BaseModel):
    id: str
    kind: Literal[
        "python_check",
        "file_exists",
        "text_match",
        "json_match",
        "artifact_check",
    ]
    input: dict[str, str | int | float | bool | list[str]]
    expected: dict[str, str | int | float | bool | list[str]] = {}
    timeout_seconds: int = 10


class ValidationPlan(BaseModel):
    id: str
    course: str
    workspace_kind: str
    actions: list[ValidationAction]
    source: Literal["course_generation", "lesson_generation", "manual_recheck"]


class ValidationEvidence(BaseModel):
    action_id: str
    status: Literal["passed", "failed", "skipped", "blocked"]
    stdout: str = ""
    stderr: str = ""
    exit_code: int | None = None
    files: list[str] = []
    observations: dict[str, str | int | float | bool | list[str]] = {}
    error: str | None = None
    started_at: str
    finished_at: str


class ValidationRun(BaseModel):
    id: str
    plan_id: str
    status: Literal["passed", "partial", "failed", "blocked"]
    evidence: list[ValidationEvidence]
    workspace_relative_path: str
    runtime_version: str
```

所有字段都必须有长度、数量和路径限制。验证结果只允许保存工作区内的相对路径和经过脱敏的输出。

### 4.2 第一阶段支持的动作

第一阶段只支持以下动作：

- `python_check`
- `file_exists`
- `text_match`
- `json_match`
- `artifact_check`

第一阶段不支持：

- 任意 shell 命令
- 任意可执行文件路径
- 网络请求
- 包管理器
- 读取用户真实文件
- 读取系统凭据
- 修改课程工作区之外的内容

`python_check` 优先复用现有 `embedded_python.py` 的受限 AST 执行器。需要执行完整 Python 或 Node 进程时，必须等到第二阶段的操作系统隔离完成后再开放。

## 5. 课程生成闭环

### 5.1 目标流程

```text
课程目标与能力
        ↓
生成课程草案
        ↓
project-scaffolder 创建临时工作区
        ↓
生成 ValidationPlan
        ↓
course-validation-runtime 执行验证动作
        ↓
保存 ValidationRun 与证据
        ↓
模型依据失败证据修订课件
        ↓
本地结构校验与语义复核
        ↓
发布课件并写入验证摘要
```

### 5.2 生成链改造点

重点改造 `backend/app/course_pipeline.py` 和相关课程 job 路由：

1. 在生成课时活动、示例和验收任务后，生成验证计划。
2. 验证计划只从已声明的课程能力、课时任务和项目清单中派生。
3. 运行验证插件并收集证据。
4. 只有验证失败的目标字段才允许进入修订请求。
5. 修订后重新执行受影响的验证动作。
6. 通过后把验证摘要写入课时质量报告和课程事实。
7. 不可验证的步骤标记为 `unverified`，不能伪装成已验证内容。

当前质量报告中的：

```json
{"id": "execution", "status": "skipped"}
```

应改为根据验证结果返回：

- `passed`
- `partial`
- `failed`
- `skipped`，仅适用于没有可执行内容的课时，并说明原因

### 5.3 验证结果对课件的约束

- 验证通过的命令和输出可以进入正式课件。
- 验证失败的命令必须修订、降级为说明，或者从课件中移除。
- 只验证文件存在，不代表文件内容正确。
- 只验证一次成功，不代表所有输入都成立。
- 结果依赖版本时，必须保存运行时版本和输入样本。
- 任何未验证的内容都要在质量报告中可见。

## 6. 隔离与安全改造

### 6.1 第一阶段必须完成

在启用 `course-validation-runtime` 前，完成以下改造：

1. 工作区路径统一使用 `Path.resolve()` 和 `is_relative_to()` 校验。
2. 所有动作只接受结构化参数，不接收模型生成的命令字符串。
3. 默认禁止网络访问。
4. 默认禁止安装依赖。
5. 限制执行时间、输出大小、文件数量和文件总大小。
6. 任务超时后终止整个进程树。
7. 对 stdout、stderr、文件名和错误信息进行敏感信息脱敏。
8. Windows 下不再默认把完整环境变量传入运行进程，只保留明确的运行时白名单。
9. 验证工作区使用独立目录，运行完成后按策略清理。
10. 运行日志和证据文件禁止写入 API Key、用户配置和真实学习数据。

### 6.2 第二阶段的完整进程隔离

如果未来需要运行完整 Python、Node 或其他程序，再增加：

- Windows Job Object
- 进程树跟踪和强制回收
- 低权限进程令牌
- CPU 时间限制
- 内存限制
- 网络禁用策略
- 可执行文件白名单
- 运行时和依赖版本锁定

在这些能力完成前，内部运行时状态只能是 `scaffold_runtime`，不能宣传为完整安全沙箱。

## 7. 持久化设计

每次验证运行使用独立目录：

```text
.lore/validation-runs/<run-id>/
  plan.json
  result.json
  evidence/
    <action-id>.json
  logs/
    <action-id>.stdout
    <action-id>.stderr
  artifacts/
```

持久化规则：

- `plan.json` 保存实际执行的验证计划。
- `result.json` 保存整体状态和运行时版本。
- 单个 evidence 文件保存动作级结果。
- 日志按大小截断。
- 证据引用使用课程工作区相对路径。
- 清理操作不能删除课程正文和课程进度。
- 课程发布后保留摘要，详细日志按保留策略清理。

## 8. API 与前端改造

### 8.1 内部课程能力 API

`routers/plugins.py` 中的接口只作为内部课程能力 API 使用。课程生成链和环境运行链可以调用验证能力，普通前端不直接调用通用插件接口。

在保留内部调试入口的前提下，可以增加课程验证 API：

```text
POST /api/plugins/courses/{slug}/validation-runs
GET  /api/plugins/courses/{slug}/validation-runs
GET  /api/plugins/courses/{slug}/validation-runs/{run_id}
POST /api/plugins/courses/{slug}/validation-runs/{run_id}/retry
```

API 只允许传入课程标识、验证计划引用和结构化动作。调用方不能直接指定插件实现、命令路径、工作目录或权限。后续应评估将插件目录、插件策略和通用插件运行接口收缩为内部模块调用，或删除不再需要的公共路由。

### 8.2 前端显示

不恢复插件设置页面，也不增加插件目录、插件配置或插件策略界面。产品界面只呈现课程能力的业务结果：

- 课程生成进度中显示“环境验证”
- 课程环境卡片显示验证运行状态、验证通过率和最近一次运行时间
- 课时质量面板显示可执行内容的验证状态
- 失败项展示具体修订建议和脱敏后的错误摘要
- 高级日志默认折叠，避免普通用户看到内部进程细节

这些内容代表课件验证结果或课程质量结果，不代表插件状态。界面不得显示插件 ID、manifest、权限、surface、PID 或内部注册信息。重试对象是课程验证任务，不是插件。前端只读取后端生成的验证结果，不自行解析模型输出或扫描工作区。

## 9. 分阶段实施

### 阶段 0：基线冻结与契约确认

目标是建立改造前基线。

工作项：

- 固定当前注册表、surface、环境生命周期和课程生成链的接口。
- 增加验证数据结构的契约测试。
- 记录当前课件生成中可执行内容的比例和失败类型。
- 明确旧课程读取、旧 manifest 推导和插件停用行为。

验收：

- 现有插件契约测试通过。
- 现有课程环境测试通过。
- 旧课程读取没有新增回归。

### 阶段 1：验证运行时 MVP

目标是只支持受控动作，不执行任意程序。

工作项：

- 新增 `course-validation-runtime` 注册项。
- 实现 `ValidationPlan`、`ValidationRun` 和 evidence 持久化。
- 支持 `python_check`、文件检查、文本匹配和 JSON 匹配。
- 接入临时工作区和清理逻辑。
- 增加超时、输出大小和路径越界测试。

验收：

- 能在隔离 fixture 中验证一个 Python 计算课件。
- 能识别错误输出、缺失文件和错误路径。
- 失败时返回可读错误，不污染课程正文。
- 不允许网络、绝对路径和任意命令注入。

### 阶段 2：接入课程生成

目标是让验证结果参与课件设计。

工作项：

- 在 `course_pipeline.py` 中生成验证计划。
- 验证失败只修订对应目标字段。
- 修订后自动重跑受影响动作。
- 把验证摘要写入质量报告和课程事实。
- 把 `execution` 检查从固定跳过改为结果驱动。

验收：

- 一个包含可执行示例的课程可以完成生成、验证、修订和发布。
- 验证失败的示例不会进入最终课件。
- 验证证据可以定位到具体课时、动作和输出。
- 生成失败时不会把临时工作区或半成品当作正式课程产物。

### 阶段 3：环境运行时安全加固

目标是为更强的进程执行做准备。

工作项：

- Windows 环境变量白名单。
- Windows Job Object 和进程树回收。
- CPU、内存和生命周期的实际执行限制。
- 网络禁用和可执行文件白名单。
- 统一敏感信息脱敏。

验收：

- 超时、死循环、子进程和异常退出都能被回收。
- 进程不能越出课程工作区。
- 进程不能读取已知测试凭据。
- CPU、内存和输出限制能被测试稳定复现。

### 阶段 4：扩展语言和产物验证

目标是逐步支持更多课程类型。

工作项：

- 在隔离能力完成后增加完整 Python 进程。
- 评估 Node 运行时是否有真实课程需求。
- 增加 CSV、JSON、Notebook 和 Web 产物检查。
- 增加运行时版本矩阵和可重复性记录。

验收：

- 每种新能力都有独立的 manifest capability。
- 每种新能力都有权限、资源、失败降级和回滚测试。
- 不因为新增语言而放宽现有插件的安全边界。

### 阶段 5：业务体验收口

目标是让插件实现的验证能力以清晰的课程业务结果呈现，普通用户无需理解内部实现。

工作项：

- 课程生成页增加验证阶段进度。
- 课程环境卡片增加课件验证摘要。
- 课时质量面板显示课件验证状态和失败原因。
- 提供单项验证重试和整组验证重试。
- 隐藏内部路径、PID 和敏感日志。

验收：

- 用户可以知道课件哪些部分已经验证。
- 失败时能够理解下一步该修什么。
- 普通学习流程不需要进入设置页管理插件，且产品界面不出现插件管理概念。

## 10. 测试与验收矩阵

### 后端

- manifest surface 兼容和非法位置校验
- 注册表重复 ID 和 handler 类型校验
- 验证计划结构校验
- 路径越界和路径穿越
- 任意命令注入拒绝
- 网络访问拒绝
- 超时和进程树回收
- 输出、文件数量和文件大小限制
- 敏感信息脱敏
- 验证失败后的局部修订
- 旧课程和旧 manifest 回归

### 前端

- 设置侧栏不显示插件管理入口
- 验证进度、成功、失败和重试状态
- 质量面板正确显示 `passed`、`partial`、`failed`
- 长日志折叠和错误摘要
- 组件测试、生产构建和桌面 smoke

### 发布门槛

每个阶段完成前必须通过：

```text
后端全量测试
Python compileall
前端组件测试
前端生产构建
git diff --check
桌面 smoke
```

## 11. 发布与回滚

### 发布策略

1. 先以 shadow 模式运行验证，只记录课程验证结果，不阻断发布。
2. 统计验证失败率、误报率、生成耗时和额外模型成本。
3. 仅对有可执行内容且验证稳定的课程启用阻断。
4. 逐步扩大到更多环境类型和产物类型。

shadow/enforce 属于内部运行配置，由版本配置、运行环境或开发调试流程控制，不恢复用户设置页的插件开关。

### 回滚策略

- 将 `course-validation-runtime` 从内部注册表中停用，或回退到 `planned` 状态。
- 课程生成回退到原有本地结构校验和语义复核流程。
- 已生成的课程正文、进度和绑定不删除。
- 保留验证摘要和失败记录，便于定位回归。
- 不删除用户的课程环境目录，清理由现有生命周期接口负责。

## 12. 完成定义

本次插件模块改造完成，需要同时满足：

- 所有插件使用位置都由 `PluginManifest.surfaces` 声明。
- 插件不作为用户产品功能出现，课程和环境功能通过核心业务界面使用插件提供的能力。
- 插件注册仅由内部代码完成，普通用户无法发现、安装、配置、启用或禁用插件。
- 插件 API 不成为前端公共业务接口，插件实现可以替换而不改变课程层协议。
- 新能力可以通过 manifest、handler、测试和注册表接入。
- 课程验证运行时可以执行第一阶段受控动作。
- 课程生成链可以依据验证结果修订课件。
- 验证结果可以追溯到具体动作、课时、工作区和运行时版本。
- 任意脚本执行前已完成必要的系统级隔离。
- 旧课程、旧插件 manifest 和现有桌面流程保持兼容。
- 全量测试、构建和桌面 smoke 通过。

