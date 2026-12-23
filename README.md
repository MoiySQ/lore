<p align="center">
  <img src="Lore-app/lore-desktop/desktop/icon.png" width="88" alt="Lore">
</p>

<h1 align="center">知序 · Lore</h1>

<p align="center"><strong>说出想独立完成的事，让 AI 为你设计一门能动手练、能检验成果的课。</strong></p>

<p align="center">
  <a href="https://github.com/MoiySQ/lore/releases/latest">下载 Windows 版</a> ·
  <a href="#第一次开课">第一次开课</a> ·
  <a href="Lore-app/lore-desktop/COURSE_ARCHITECTURE.md">课程如何生成</a> ·
  <a href="Lore-app/lore-desktop/README.md">开发与测试</a>
</p>

Lore 是一款把课程设计、阅读、练习和复习放在一起的 Windows 桌面应用。说明你的基础、手头的工具和预期成果，它会倒推需要学的能力，安排先后顺序。你可以先生成第一课，边学边继续，也可以提前准备整门课，留到离线时学习。

**Windows x64 · 自选模型 · 本地保存 · 可导出网页**。首次生成需要配置可用的模型服务和凭据。

![Lore 学习界面，左侧切换课时，中间阅读讲解，右侧对照新数据独立作答](docs/images/practice.png)

## 看看一门课怎样展开

> 我能看懂表格，想用两节课学会汇总 CSV 销售额。最后给我一份没见过的表，让我自己算出总额并核对。

“给我一份没见过的表”决定了这门课怎么验收。图中的讲解用 4、6、9 演示求和，右侧练习换成 7 和 11。你需要自己找到金额列，算出 18，才能验证是否学会了同一个方法。

| 学习环节 | 你要做的事 | 怎么知道自己做对了 |
| --- | --- | --- |
| 识别列与数据行 | 找到 `amount` 列，分清表头和销售记录 | 统计行数时能排除表头 |
| 按列汇总金额 | 跟着示例逐行相加，再换一组数据练习 | 能把总额逐项对应到原始记录，排查漏算和重复 |
| 独立验收 | 打开答题卡，处理一份新表 | 提交自己的结果，再看反馈、订正和复习 |

在「开课任务」里，可以展开每课的任务与验收要求，也能查看阶段成果、能力依赖、模型请求和质量检查。图中的两节课来自桌面回归用的示例课程，截图中的耗时仅用于展示界面。

![开课任务展示 CSV 销售数据统计的两节课、生成统计、学习契约与依赖](docs/images/course-task.png)

## 从开课到复习

**按目标决定学多深。** 课程设计助手会追问影响路线的关键信息。你可以直接说“只用 Python 标准库”或“每天有半小时”。Lore 把基础、环境、限制和验收要求写进学习契约，后续课时沿用同一份约定。大纲适合按顺序阅读，图谱适合追溯某项能力依赖哪些前置课。

**先反推路径，再设计怎么练。** 开课时先从想完成的成果和可观察证据反推验收检查项，再按检查项反推每课能力、前置、示范、练习与恢复安排；课程反推引擎会计算能力依赖、先后顺序、时间与环境约束，不满足约束的方案先返修，不写入半成品。随后每课先确定任务和判断依据，再并行生成原理与示例。Lore 核对先修关系、能力覆盖、题目字段和 Python 示例语法，并让模型复核内容。课程编译器只发布通过检查的课件，发现阻断问题时会先返修相关部分。涉及易变事实或实际运行效果时，仍需对照来源并亲手验证。

**只生成现在需要的部分。** 先学首课可以减少前期等待和调用量。生成失败或停止后，可在任务页换用其他已启用模型、调整继续预算并重试；已完成且通过校验的课件与规划结果会被复用，续跑不会重复从头生成。任务页会记录模型请求、缓存命中、token、耗时与估算费用；这些统计区分供应商返回值和估算值，实际扣费以服务商账单为准。

**质量检查是复核线索，不是效果认证。** 课程大纲页的课程概览可展开「课程质量报告（按需检查）」，按结构、目标覆盖、实践与抽样正文/练习给出分维度评分和问题清单，不调用大模型。它只帮助定位薄弱环节；纯纸笔或纯文本课程无法自动执行验证，其实操证据会如实标记为「未验证」，不等于已经通过实操验收。

**阅读、提问和作答可以来回切换。** 课件支持代码、表格、公式和随堂自测。遇到难点，可以带着当前课程上下文和附件提问。独立答题卡会保存草稿，预测验证题可先锁定预测再对照实测结果。把错题加入概念本后，可以按复习计划回看。

**学习材料留在自己手里。** 切换课程或重新打开应用后，可以接着上次的位置学。已生成的课件可离线阅读，也能导出为静态网页。换电脑时可用自己的 WebDAV 目录同步课程、附件、对话和进度，遇到两端同时修改可先查看差异。

## 第一次开课

1. 从 [GitHub Releases](https://github.com/MoiySQ/lore/releases) 下载 `Lore-Setup.exe`，运行中文安装向导。私有仓库需要登录有访问权限的 GitHub 账号。
2. 打开「设置 → 模型提供商」，在左侧选择或添加服务，在右侧填写接口地址和 API Key，导入或手动添加模型。测试连接，启用提供商并选定默认模型。
3. 打开「AI 开课 → 课程设计助手」，写下想完成的任务。补充基础和限制，按需选择联网查资料、任务模型和生成范围。
4. 在「开课任务」查看进度。首课就绪后点击「开始第一课」，以后从「我的课程」继续。若任务失败，界面会给出可读的原因和重试/续跑入口；详细运行信息只写入本地运行日志，需要反馈问题时点击「下载运行日志」发给开发者。

不知道怎么描述目标时，可以从下面挑一句，换成自己的场景。

| 方向 | 可以直接输入的目标 |
| --- | --- |
| Web 开发 | 我只会一点 HTML，想做一个手机上也能阅读的作品集。最后让我用另一份简历独立搭出新页面。 |
| 语言 | 我能读简单英文，想读懂英文安装文档。用一篇新文档考我能否准确找出版本要求、限制和操作顺序。 |
| 设计 | 我会用绘图工具，想改进表单的信息层级。请让我交一份改版草图，并解释错误提示和键盘操作。 |
| 项目管理 | 我第一次负责交付。请用一个小项目教我拆任务、排依赖，再让我为新项目提交风险和验收清单。 |

## 模型、费用与数据

| 你可以控制的选项 | 实际行为 |
| --- | --- |
| 模型接口 | 支持 OpenAI Chat Completions、Responses 和 Anthropic Messages。按 GPT、Claude、Qwen、Kimi、DeepSeek、GLM 等家族匹配参数，也支持兼容接口。中转服务可用能力以具体端点的实测结果为准。 |
| 模型费用 | 生成、对话和主动请求 AI 反馈会向所选服务发送相关内容，由服务商计费。阅读已有课件、查看进度和本地客观题判分无需模型。 |
| 联网资料 | 开启后会向搜索服务发送检索词，可能访问来源网页。关闭检索后，生成仍会调用所选模型。 |
| 本机数据 | 安装版默认使用 `%LOCALAPPDATA%\Lore`。模型密钥保存在当前用户的 Windows 凭据管理器。WebDAV 同步可选，换设备后需重新配置模型密钥。 |

硅基流动等服务需要单独配置可用凭据。可按[真实模型验证步骤](Lore-app/lore-desktop/README.md#真实模型与费用)检查指定端点和模型，再决定是否生成整门课。

## 桌面架构

Tauri 2 使用系统 WebView2 显示界面。一个仅监听本机回环地址的 FastAPI 服务同时提供 Next.js 静态页面、API 和流式响应。安装包自带 Python 运行时，无需另装 Node.js 或 Python。

在同一台 Windows x64 电脑上，`1.26.1217` 到 `2.0.1` 的免安装目录从 **253.46 MiB** 缩至 **89.75 MiB**，缩小约 **64.6%**。`2.2.0` 本机构建的免安装目录为 **90.24 MiB**，安装包为 **23.25 MiB**。统计按文件字节数计算，未计入系统 WebView2、学习数据和运行缓存。

- [桌面工程指南](Lore-app/lore-desktop/README.md) 包含源码启动、构建、浏览器回归、安装测试和真实模型验证命令。
- [课程架构](Lore-app/lore-desktop/COURSE_ARCHITECTURE.md) 说明规划、生成、校验、缓存、恢复和学习进度之间的关系。

## 版本更新

当前版本 **v2.2.0**（2026-12-23）。本版把生成失败时的技术细节收敛到本机运行日志，界面只显示可读原因并提供「下载运行日志」；开课统一走课程反推引擎单一链路，移除旧备用生成链路，并为大纲练习数据与工作区回放加入确定性校验，修复一批导致课件返修的误报。完整改动、验证情况与安装包校验信息见 [v2.2.0 更新说明](docs/releases/v2.2.0.md)，安装包与历史版本见 [Releases](https://github.com/MoiySQ/lore/releases/latest)。

<details>
<summary>维护者发布流程</summary>

采用语义化版本 `主版本.次版本.补丁版本`。不兼容变更升主版本，兼容的新功能升次版本，修复和兼容性优化升补丁版本。全流程已沉淀为 `lore-release` 技能（[技能说明](.dsh/skills/lore-release/SKILL.md)）与脚本 [release.py](.dsh/skills/lore-release/scripts/release.py)：脚本统一维护 7 个版本文件、发布前检查、打包、标签、Release 与 CI 诊断。后续发版优先按技能执行。

每个版本的更新说明写入 `docs/releases/v<版本>.md`（本版为 [v2.2.0 更新说明](docs/releases/v2.2.0.md)）。推送标签后由 CI 发布 Release：存在对应更新说明文件时以其为 Release 正文，否则回退为自动生成说明；若 Release 已手动创建并包含 `Lore-Setup.exe`，CI 会保留已发布安装包，缺少安装包时才上传 CI 构建产物。需要手动发布时，用 `publish <版本>` 上传本地校验过的 `Lore-Setup.exe`（发布说明默认读取 `docs/releases/v<版本>.md`，资产与本地摘要不一致时需显式 `--replace-asset`）。

```powershell
# 在仓库根目录执行；<版本> 如 2.2.0
python .dsh/skills/lore-release/scripts/release.py bump <版本> --dry-run   # 确认将改动的 7 个文件
python .dsh/skills/lore-release/scripts/release.py bump <版本>
python .dsh/skills/lore-release/scripts/release.py check --e2e --browser edge
python .dsh/skills/lore-release/scripts/release.py build
python .dsh/skills/lore-release/scripts/release.py manifest <版本>       # 输出校验表，核对/更新发布说明
# 把版本文件与 docs/releases/v<版本>.md 提交并推送 main 后：
python .dsh/skills/lore-release/scripts/release.py tag <版本>
python .dsh/skills/lore-release/scripts/release.py ci <版本> --wait
python .dsh/skills/lore-release/scripts/release.py verify <版本>        # 全部 [OK] 才算发布完成
```

[桌面检查](https://github.com/MoiySQ/lore/actions/workflows/desktop-ci.yml) 会核对标签、运行回归并检查 Windows 安装和启动。`ci` 在失败时会下载失败 job 日志到 `.runs/release-logs/` 并打印末尾；标签指向已修复提交但同一版本需重跑时用 `tag <版本> --move`（仅限刚创建的本次发布）。发布后从 Release 下载 `Lore-Setup.exe`，核对摘要、产品版本和安装结果。升级时使用完整安装包或完整免安装目录，避免混用不同版本的资源。

</details>

## Star 趋势

[![Lore 的 GitHub Star 数，按 UTC 日期采样](docs/stars.svg)](https://github.com/MoiySQ/lore/stargazers)

[GitHub Actions](.github/workflows/update-stars.yml) 每天按 UTC 02:17 的计划读取仓库 Star 总数。图表展示最近 365 天的[采样记录](docs/stars.json)，首日只有一个点，漏采的日期不连线。同一天手动更新会替换当天的数值。
