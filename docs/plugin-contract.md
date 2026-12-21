# Lore 插件契约

Lore 的插件由结构化声明驱动。模型只能提出课程需要的插件用途，运行时只执行已经注册且通过校验的实现。

## 唯一注册入口

内置插件在 `Lore-app/lore-desktop/backend/app/plugins.py` 的 `_build_registry()` 注册。每个登记项把 `PluginManifest` 和类型化 handler 绑定到一起，`plugin_contracts.manifest_for()`、课程事实、API 和前端都从这个注册表读取能力。`plugin_contracts.py` 只保存稳定的数据契约，不保存可执行实现。

插件清单必须包含以下信息：

- `id`、`version`、`kind`、`display_name`、`description`
- `capabilities` 和 `permissions`
- `surfaces`，统一声明插件可以注册的使用位置
- `supported_environment_kinds`、`artifact_types`
- `embedded_surfaces`
- `status`、`entrypoint` 和 `health_checks`

已启用插件必须有与声明的 `surfaces` 匹配的 handler。插件 ID 不允许重复，`planned` 或 `disabled` 插件不能被课程调用。旧清单没有 `surfaces` 时，运行时会根据 `kind` 推导兼容值，便于已有课程平滑升级。

旧的分散注册表、模型直接传入的命令、绝对路径、公网监听地址和隐式插件调用不属于支持协议。

## 统一注册位置

`surfaces` 是插件注册位置的唯一声明。可用值如下：

| surface | 使用范围 | 允许内容 |
| --- | --- | --- |
| `course` | `ProjectContract.plugins` | 课程规划、资源和项目能力 |
| `lesson` | 课件运行链路 | 课时相关处理能力 |
| `environment` | `EnvironmentSpec.plugin` | 环境生命周期编排 |
| `artifact` | `EnvironmentSpec.project_plugin` 和环境产物 | 受控 scaffold、产物生成和验收 |
| `embedded` | `Lesson.embedded_tools` | 已注册的课件内嵌组件和组件模式 |

同一个插件可以声明多个 `surfaces`，但每个运行请求的 `scope` 必须来自该清单。课程候选只展示声明了 `course` 的插件，课件内嵌插件还必须声明 `embedded`，并且只能使用 manifest 已声明的 `embedded_surfaces`。

课件运行请求固定为：

```json
{"inputs": {}}
```

输入由注册 handler 自己的严格 Pydantic 模型校验，输出也必须通过注册的输出模型。模型或客户端不能选择插件、命令、绝对路径、权限或执行器。运行路由先从已发布课时解析 `embed_id`，再从注册表取 handler。

新增课件插件时，只需定义 manifest、为输入输出定义 `PluginData`、登记 `Registration` 并补充隔离测试。环境生命周期使用 `EnvironmentHandler`，项目文件创建使用 `ProjectHandler`，两者复用同一个注册点。

## 课程环境生命周期

环境由 `environment-orchestrator` 管理，顺序为 `provision`、`start`、`health`、`stop`、`cleanup`。`project-scaffolder` 在 `provision` 阶段创建课程专属工作区，并写入：

```text
.lore/environments/<environment-id>/
  manifest.json
  state.json
  workspace/
```

`manifest.json` 是课程环境的产物真相源。前端只能展示通过路径校验、实际存在且由声明的项目插件生成的产物。

Web 靶场目前是本地回环、受控的教学 scaffold。它支持课程需要的请求、访问控制和表单实验，不能被描述为真实漏洞容器。需要容器级隔离时，应新增独立 runtime 插件并明确资源与网络边界。

## 课件内嵌组件

课件编译器将已声明的环境和内嵌插件编译为 `::: environment ...` 与 `::: plugin ...` directive。前端只消费编译产物，不解析模型原始输出，也不自行发现插件。

当前唯一可执行的课件组件为 `python-runner` 的 `code_runner`。它使用受限 AST 执行器，禁止导入、文件、进程、反射和任意函数调用。框架可以承载未来注册的 `form`、`preview`、`simulator` 等模式，本轮没有新增语言运行器或第三方插件执行能力。

## 设置与用户界面边界

插件能力由 manifest、运行时注册表和策略文件共同决定，不再通过设置页配置。设置侧栏不提供插件管理或功能开关入口，插件运行能力仍可由课程、课件和环境在其声明的位置调用。这样可以避免运行时契约与用户偏好页面发生耦合，也让新增插件只需完成注册、授权和隔离测试。

## 回填约束

- 运行时入口只能是 `http://` 或 `https://` 的回环地址。
- 产物路径必须位于课程工作区内。
- 插件状态、错误、PID、健康检查时间和入口地址必须回填到环境卡片。
- 生命周期动作按环境互斥，错误必须可重试。
- 插件输出不能绕过课程事实校验直接进入课件。
