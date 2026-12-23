# Lore 桌面工程指南

[产品介绍与安装](../../README.md) · [课程架构](COURSE_ARCHITECTURE.md) · [发布流程](../../README.md#桌面架构)

本页命令均从 `Lore-app/lore-desktop` 目录的 PowerShell 执行。源码和安装版使用不同的数据目录，调试时请留意当前启动入口。

## 准备开发环境

Windows x64 需要 WebView2、Node.js 24、Python 3.13、Rust stable（MSVC）和 Visual Studio C++ Build Tools。只有构建安装向导时才需要 Inno Setup。参见 [Tauri Windows 环境说明](https://v2.tauri.app/start/prerequisites/)。

```powershell
python -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install --require-hashes -r backend/requirements-dev.lock.txt
backend/.venv/Scripts/python.exe -m pip check
npm.cmd ci --prefix frontend
.\start-desktop.cmd
```

仓库根目录的 `启动桌面版.cmd` 也会从源码启动。Tauri 启动本机服务，通过 WebView2 加载界面，为本机请求附加会话令牌，退出时回收进程。FastAPI 在 `127.0.0.1:18412` 提供页面、API 和 SSE。

| 启动方式 | 数据目录 | 用途 |
| --- | --- | --- |
| 源码启动器 | 当前目录下的 `data/` | 开发、调试与独立模型配置 |
| 安装版或免安装版 | `%LOCALAPPDATA%\Lore` | 日常学习、配置和日志 |
| 启动前设置 `LORE_DATA_DIR` | 指定的本机路径 | 隔离验证或选择其他工作目录 |

启动窗口按屏幕分辨率、缩放和可用工作区居中。最小内尺寸为 880 × 600 逻辑像素，F11 切换全屏。发行版默认使用软件渲染，设置 `LORE_HARDWARE_ACCELERATION=1` 可启用硬件加速。

## 自动化回归

先关闭正在运行的开发服务。后端测试在 `backend` 下执行，前端检查在 `frontend` 下执行。

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m pytest tests -ra
.\.venv\Scripts\python.exe -m compileall -q app
Pop-Location

Push-Location frontend
npx.cmd tsc --noEmit --incremental false --noUnusedLocals --noUnusedParameters
npm.cmd run lint
npm.cmd run test:component
node ../desktop/build.cjs
Pop-Location
node desktop/check-version.cjs
```

以下命令用已安装的 Edge 分别运行开发界面和静态发行界面。若改用 Playwright Chromium，去掉 `LORE_TEST_EDGE` 并在 `frontend` 下执行 `npx.cmd playwright install chromium`。静态测试会检查源码指纹，缺少构建结果或文件过期时自动重建。

```powershell
$env:LORE_TEST_EDGE = '1'
$env:LORE_TEST_STATIC = '0'
npm.cmd run test:e2e:desktop --prefix frontend
$env:LORE_TEST_STATIC = '1'
npm.cmd run test:e2e:desktop --prefix frontend
Remove-Item Env:LORE_TEST_STATIC, Env:LORE_TEST_EDGE
```

开发测试使用端口 8291 和 3811，静态测试仅使用 3811。`frontend/tests/desktop/` 覆盖开课、模型设置、课程切换、阅读、作答、进度、对话和窗口布局。测试使用隔离数据与固定模型回复。Windows 缺少符号链接权限时相关用例会跳过，具体原因以 `pytest -ra` 为准。[探索测试](frontend/tests/explorer/README.md) 需要单独配置模型，适合按目标调查交互问题。

## 真实模型与费用

使用应用设置保存供应商凭据。下面的示例明确选择源码配置中的硅基流动和一个 DeepSeek 模型，运行前核对实际端点与账户可用的模型 ID。安装版配置路径为 `$env:LOCALAPPDATA\Lore\local\settings.json`。验证脚本也可读取当前进程的 `SILICONFLOW_API_KEY`，不要把密钥加入命令历史或提交到仓库。

```powershell
$modelArgs = @('--settings', 'data/local/settings.json', '--provider', 'siliconflow',
               '--model', 'deepseek-ai/DeepSeek-V4.1-Flash')
backend/.venv/Scripts/python.exe backend/scripts/verify_course_compiler.py python @modelArgs --probe-only
if ($LASTEXITCODE -ne 0) { throw '请检查凭据、模型 ID、账户权限和端点' }
```

探测会真实调用模型。若提示 `must have an accessible real credential`，请检查当前 Windows 用户的凭据或进程环境变量。此时尚未发出模型请求，指定供应商不会自动切换到默认中转服务。

确认预算后再选择运行下列整课验证。`--all` 会生成全部课时，`long` 为 25 课，`--repeat` 可在同一临时目录重复同一场景检查缓存。每个场景输出临时目录与任务 ID。

```powershell
foreach ($case in 'python','language','design','management','web','csv','long') {
    backend/.venv/Scripts/python.exe backend/scripts/verify_course_compiler.py $case @modelArgs --all
    if ($LASTEXITCODE -ne 0) { throw "$case 验证失败，请保留临时目录和任务 ID" }
}
```

恢复失败任务时在原命令上加 `--directory <原临时目录> --resume <任务 UUID>`，保持场景和 `--all` 设置一致。脚本只接受系统临时目录下以 `lore-compiler-` 开头的隔离目录。核对首课耗时、全课耗时、请求次数、供应商报告的 token 和质量记录，再按[验收方法](COURSE_ARCHITECTURE.md#如何验收一门课)抽查内容。

桌面端任务失败后只显示面向学习者的简短提示，不把审校 findings、校验明细或堆栈直接展示在界面上；完整诊断写入数据目录 `runtime-logs/course-jobs/<任务 ID>.log`，可在任务记录中「下载运行日志」交给开发者排查。在「开课任务」中可以为重试选择另一个已启用模型并设置继续预算：已发布且通过校验的课件和规划产物会复用，预算上限或总时长用尽时任务以 429 失败并保留已核验对象。生成前会显示按同一规划策略计算的节点数、请求数、token、耗时与费用估算，生成后按设计、课时生成、复核三阶段汇总实际请求与估算费用；未配置价格的模型只显示 token 估算。估算值以服务商账单为准。推理模型返回空回复或输出被截断时，运行时会自动结束该次尝试、按需放宽输出预算重试，并在运行日志里记录失败类型、模型和原因。

课程概览里的「课程质量报告（按需检查）」调用本地 `GET /api/quality/courses/{slug}?sample_size=5`，按结构、目标覆盖、正文与练习题抽样给出分维度评分和待改进项，不调用大模型。它是复核线索而非学习效果证明：纯纸笔或纯文本课程无法自动执行验证，实操证据会标记为 `unverified`（未验证），不代表已通过实操验收。界面会标注质量报告的评分、抽样课时数与「通过 / 需要复核」状态。

## Windows 打包与冒烟

构建脚本会校验 Python 运行依赖版本和 wheel 记录，并把独立课程反推引擎 `curriculum-engine/src/lore_curriculum` 随包复制到 `resources/curriculum-engine/src/lore_curriculum`；组装后会验证桌面包内 `app.lce_adapter` 能加载该引擎，避免安装版开课时缺失反推模块。CI 使用 `backend/requirements.lock.txt` 创建生产环境。安装向导采用 Inno Setup 6.7，CI 固定为 6.7.3，简体中文译本位于 `desktop/installer-languages/`。

```powershell
winget install --id JRSoftware.InnoSetup -e
npm.cmd run pack --prefix desktop
node desktop/tests/packaged-smoke.cjs
node desktop/tests/smoke.cjs --release
```

| 输出或检查 | 说明 |
| --- | --- |
| `desktop/release/Lore-Setup.exe` | 当前用户安装向导，缺少 WebView2 时通过 Microsoft 引导程序联网安装。卸载后保留学习数据。 |
| `desktop/release/Lore/` | 免安装目录，复制时保留 `resources/`。仅构建此目录可运行 `npm.cmd run pack --prefix desktop -- --portable`。 |
| `node desktop/tests/smoke.cjs` | 从源码检查 Tauri 窗口及 WebView2 交互。 |
| `node desktop/tests/installer-smoke.cjs` | 在未注册安装 Lore 的 Windows 标准测试用户下验证中文路径安装、产品版本、启动和卸载。 |

指定独立输出目录时，打包和检查使用相同的 `LORE_RELEASE_DIR`。`LORE_CARGO`、`LORE_ISCC` 和 `LORE_WEBVIEW2_BOOTSTRAPPER` 可分别指定 Cargo、Inno Setup 编译器和 WebView2 引导程序的路径。

## 运行诊断

- **生成变慢**。每个任务始终写入数据目录 `runtime-logs/course-jobs/<任务 ID>.log` 的 JSONL；启动前设置 `LORE_COURSE_TRACE=1` 还可额外写入 `course-traces/`。对照请求轮次、阶段耗时、响应状态、校验问题和缓存命中，区分模型等待、内容返修和本机编译。失败或取消时下载运行日志即可保留完整上下文。
- **旧课程迁移**。`course-facts.json`（`course-compiler.4`）是唯一课程事实源，旧的 `curriculum.yaml` 不再被读取。升级前先停止写入并备份数据目录，再运行 `backend/.venv/Scripts/python.exe backend/scripts/migrate_legacy_course_facts.py <工作区或课程目录> --apply`：脚本逐门校验并写入事实文件，在原目录保留 `curriculum.yaml.pre-facts.bak`，不删除任何课件或学习进度。迁移后重新打开课程核对大纲与进度。
- **资料来源不足**。默认使用 Bing 搜索，也可用 `LORE_SEARXNG_SEARCH_URL` 指向支持 JSON 的可信 SearXNG `/search` 接口。课程详情会显示检索是否正常、每个查询的状态与失败原因、来源类型（官方 / 教育机构 / 参考 / 社区）与抓取日期；某条查询失败时仍保留其他有效来源并标出缺口。
- **同步冲突**。WebDAV 服务需要强 ETag 和条件写入。远端使用 HTTPS，HTTP 仅限本机测试。快照压缩上限为 64 MiB，展开上限为 128 MiB。应用云端版本前的备份位于数据目录的 `sync-backups/`。模型密钥需在每台设备单独配置。
