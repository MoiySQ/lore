# 知序 · Lore

知序是面向 Windows 的本地 AI 学习助手。输入一个想完成的任务，知序会按先修关系安排课程，准备首课的讲解与练习，并把资料、作答和进度保存在本机。适合从一个具体目标出发，逐步学到能独立完成项目。

[下载安装包](https://github.com/MoiySQ/lore/releases) · [桌面开发与打包](Lore-app/lore-desktop/README.md)

## 开始使用

1. 从 GitHub Releases 下载与系统架构匹配的 Lore-Setup.exe，运行中文安装向导。源码启动可双击仓库根目录的 **启动桌面版.cmd**，项目依赖和工具链见桌面工程说明。
2. 在 **设置 → 模型提供商** 添加自己的接口、API Key 和模型。应用支持 OpenAI Chat Completions、OpenAI Responses 和 Anthropic Messages 协议。
3. 在侧栏选择 **AI 开课**，向「课程设计助手」描述学习目标。助手会自动判断基础、范围、难度和深度。确认需求后即可在「开课任务」查看进度、重试或进入第一课。
4. 在课件内完成随堂自测，或在节点验收与结课考核中使用答题卡。错题可从答题卡加入概念本。跨设备同步可在 **设置 → 云同步** 配置 WebDAV。

安装版自带静态界面和 Python 运行时，使用系统 WebView2 显示页面，运行时无需 Node.js。未配置模型时仍可浏览已有课件、作答和查看进度。模型请求由用户配置的服务处理，相关计费以该服务为准。私有仓库的 Release 需要仓库访问权限。

## 主要功能

| 环节 | 知序提供的功能 |
| --- | --- |
| 规划学习 | 按目标、起点和实践环境设计大纲。用大纲视图或依赖图谱浏览课程，查看每节课的成果、前置课与资料。 |
| 学习与阅读 | 直接打开 Markdown 课件，阅读代码、公式、表格与流程图，按目录跳转，恢复阅读位置。在课件内预览实操资料。 |
| 自测与验收 | 随堂卡片即时显示结果与解析。独立答题卡支持保存草稿、预测验证、开放题反馈和达标证据。 |
| AI 对话 | 讨论课程与学习疑问，引用当前科目上下文，上传附件。模型需要时可以调用当前场景允许的工具。 |
| 复习与管理 | 记录进度与错题复习计划，归档及恢复课程，按需导出静态课程网页。 |
| 本机与云同步 | 模型密钥由 Windows 凭据管理器保存。学习内容保存在本机，可选用自己的 WebDAV 目录同步。 |

## 技术栈与架构

| 层 | 技术 | 职责 |
| --- | --- | --- |
| Windows 桌面 | Rust、Tauri 2、WebView2 | 窗口、进程生命周期与本机服务启动。Inno Setup 构建安装向导。 |
| 界面 | Next.js、React、TypeScript、Tailwind CSS | 课程库、学习工作台、流式对话与设置。React Markdown、GFM 和 KaTeX 渲染课件，Cytoscape 渲染课程图谱。 |
| 本机服务 | Python 3.13、FastAPI、Uvicorn、Pydantic | 持久化课程任务、生成和核验、模型协议适配、练习、进度与同步。 |
| 课程 runtime | Python 3.13、Pydantic、Markdown-it | 课程事实、结构校验、课件发布和离线导出。 |
| 存储 | Markdown、YAML、JSON、SQLite、Windows 凭据管理器 | 文件保存课件和结构化内容，SQLite 保存任务与作答等可事务更新的状态。 |
| 验证与发布 | pytest、Vitest、Playwright、GitHub Actions | 后端和引擎检查、组件与交互回归、Windows 安装和启动检查。 |

~~~mermaid
flowchart LR
    Desktop["Tauri 桌面壳"] --> View["WebView2"]
    Desktop --> Api["FastAPI 本机服务"]
    View -->|"页面、API 与 SSE"| Api
    Api --> Next["Next.js 静态界面"]
    Api --> Store["本机文件与 SQLite"]
    Api --> Vault["Windows 凭据管理器"]
    Api -->|"按需请求"| Provider["用户配置的模型服务"]
    Api -.->|"可选"| WebDAV["用户配置的 WebDAV"]
~~~

本机服务仅监听回环地址。桌面壳启动进程并为本机请求附加会话令牌，应用退出时回收相关进程。桌面安装版默认在 **%LOCALAPPDATA%/Lore/** 保存数据，源码启动默认使用桌面工程的 **data/** 目录。可使用 **LORE_DATA_DIR** 指定自定义数据目录。

### 从学习目标到可读课件

~~~mermaid
flowchart TD
    Goal["学习目标、基础与实践环境"] --> Search{"联网查资料已开启？"}
    Search -->|"是"| Sources["提取搜索词与参考摘要"]
    Search -->|"否"| Plan["设计课程简介与大纲"]
    Sources --> Plan
    Plan --> Graph["检查结构、先修关系与结课任务"]
    Graph -->|"需要修正"| Plan
    Graph -->|"通过"| Lesson["生成首课或指定课时的 Markdown"]
    Lesson --> Quiz["按正文锚点生成题库与实操材料"]
    Quiz --> Check["校验课件、题库、实操文件与验收要求"]
    Check -->|"需要修正"| Lesson
    Check -->|"通过"| Read["发布课件，阅读和随堂自测"]
    Read --> Progress["记录进度、节点验收与错题复习"]
    Progress --> Next["按路线准备下一课"]
~~~

### 核心机制

- **课程依赖与推荐**。大纲把课时建模为有向无环图。课时按教学顺序排列，先修项必须指向前面的节点。规划检查会追溯结课挑战的前置路径，识别未服务于最终目标的课时。继续学习结合课程进度、先修状态和课件是否已就绪。
- **持久化生成任务**。SQLite 记录队列、阶段和产物进度。同一任务可取消或重试，已通过交付且输入未变化的讲解可在重试时复用。桌面流程给模型请求设置时限，遇到空正文时以简化请求重试。
- **分角色交付与校验**。组织课程规划、讲解、出题和评估的角色规范保存在仓库。交付先进入暂存区域，Lore runtime 核对课程事实、Markdown、锚点与题库。附加质检检查 Python 代码块语法、选择题字段和验收证据。
- **互动练习与版本一致性**。Markdown 锚点定位题组，界面渲染 React 自测卡。独立答题卡使用题库内容版本与草稿修订号，防止把旧题答案写回新题。提交以操作标识去重。复习依据有效提交的反馈更新阶段和到期日。
- **本机数据同步**。WebDAV 同步使用快照和 ETag 条件写入。两端同时变更时显示差异，由用户选择要应用的版本。应用云端快照前保留本机备份，模型密钥留在各设备的凭据管理器。

## 内置 AI 的工具

工具是后端注册的函数。应用按会话和任务阶段向模型提供对应的工具列表，并校验参数和操作范围。普通对话、绑定课程的对话、建课工具循环和产课工具循环拥有不同的权限。桌面开课也可用结构化文件交付直接完成一次角色派工。

| 可用场景 | 工具 | 用途 |
| --- | --- | --- |
| 通用对话、建课与产课 | get_system_info、list_workspace、read_course_file | 读取系统平台和架构，列出允许访问的学习资料，读取指定课件或课程文件。 |
| 通用对话 | read_skill、start_course_interview、call_subagent | 读取教学规范，进入课程需求盘问，委派已注册的学习角色。 |
| 绑定课程的对话 | produce_lesson、assess_node | 请求准备课件，或按当前课时的目标与证据进行评估。 |
| 绑定课程的对话 | get_course_outline、read_misconceptions、list_learning_records | 读取课程路线、概念本和学习记录。 |
| 建课工具循环 | submit_curriculum | 提交结构化课程大纲，由 Lore runtime 检查后保存。 |
| 产课工具循环 | write_deliver_file、run_check、check_numeric_example | 写入允许的交付文件、运行课件检查、核对数值示例。 |

开发者可在 [工具注册表](Lore-app/lore-desktop/backend/app/tools.py) 查看实际工具定义和参数。联网找资料由开课任务的联网选项控制。

## 为什么适合目标驱动学习

- 从一个待完成的任务倒推课时，学员可以看到每节课最终服务于哪个成果。
- 课件、题库、实操和复习共享同一条课程路线，学习中途可以从上次位置继续。
- 学习内容使用可读的本地文件，支持导出和自选同步目录。模型提供商与学习数据分开管理。
- 先按规则检查生成产物，再将课件展示给学习者。任务经过取消、重试和恢复后仍能使用已经完成的材料。

## 工程目录

~~~text
Lore-app/
├─ lore-desktop/
│  ├─ desktop/       Tauri 桌面壳、安装向导与 Windows 冒烟测试
│  ├─ frontend/      Next.js 界面、组件测试和桌面端到端测试
│  └─ backend/       FastAPI 服务、课程生成、校验、导出与隔离测试
├─ preset/skills/   AI 教学角色规范
└─ templates/       学习工作区模板
~~~

## 源码更新与版本发布

源码托管在 [MoiySQ/lore](https://github.com/MoiySQ/lore)。更新提交后，将通过验证的提交推送到 GitHub。依赖、学习数据、密钥、构建缓存和安装包都由 Git 忽略。Windows 本地构建和验证命令见 [桌面工程说明](Lore-app/lore-desktop/README.md)。

正式版本采用语义化版本 `主版本.次版本.补丁版本`。Git 标签在版本号前加 `v`。

| 变更范围 | 示例 |
| --- | --- |
| 不兼容的接口、数据格式或桌面运行环境变更 | `2.0.0` → `3.0.0` |
| 兼容现有使用方式的新功能 | `2.0.0` → `2.1.0` |
| 兼容性修复、性能优化或安装包瘦身 | `2.0.0` → `2.0.1` |

`2.0.0` 启用新版桌面资源布局。升级请使用完整安装包或完整免安装目录，避免混用不同版本的 `Lore.exe` 和 `resources/`。

在同一台 Windows x64 电脑上，`1.26.1217` 与 `2.0.0` 的免安装目录分别为 253.46 MiB 和 89.75 MiB，缩小 64.6%。本地 `2.0.0` 安装包为 23.16 MiB。以上按文件字节数统计，不包含系统 WebView2、学习数据和首次运行缓存。不同构建环境的结果可能略有差异。

发布前同步更新 `desktop/` 和 `frontend/` 的 `package.json`、两个 npm 锁文件、`src-tauri/` 下的 `Cargo.toml`、`Cargo.lock` 和 `tauri.conf.json`。打包时校验这些文件，持续集成还会核对 Git 标签与安装器、应用的产品版本。

发布时先在仓库根目录校验版本，推送对应的发布提交，再创建新版本标签。

~~~powershell
$tag = node Lore-app/lore-desktop/desktop/check-version.cjs
if ($LASTEXITCODE -ne 0) { throw "版本检查失败" }
git push origin main
git tag -a $tag -m "Release $tag" main
git push origin $tag
~~~

推送 v 开头的标签会触发 GitHub Actions。后端、前端、Windows 安装与启动检查通过后，工作流会将 **Lore-Setup.exe** 上传到 [GitHub Releases](https://github.com/MoiySQ/lore/releases)。
