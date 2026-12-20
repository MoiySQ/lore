# 知序桌面工程

## 启动

在 Windows 上双击仓库根目录 `启动桌面版.cmd`，也可以运行本目录的 `start-desktop.cmd`。
这两个入口从当前源码构建并启动。要运行已打包的免安装版，请打开发布目录中的 `Lore.exe`。
Tauri 通过系统 WebView2 显示界面。FastAPI 在 `127.0.0.1:18412` 提供 Next.js 静态页面、API 和流式响应，退出应用后服务会一并停止。
源码运行使用 `data/`。把整个发布目录复制到另一台电脑后，直接启动 `Lore.exe`，
学习数据和启动日志会写入 `%LOCALAPPDATA%/Lore/`。仓库启动器会继续使用现有的
开发目录学习数据。需要指定其他已有数据目录时，在启动前设置 `LORE_DATA_DIR`。

### 启动窗口

应用按主屏的物理分辨率选择窗口预设。下表列出四档参考屏幕，窗口尺寸使用 Windows 逻辑像素。

| 屏幕档位 | 参考分辨率 | 启动窗口内尺寸 |
| --- | --- | --- |
| 1080p | 1920 × 1080 | 1280 × 780 |
| 1.5K | 2240 × 1400 | 1360 × 820 |
| 2K | 2560 × 1440 | 1440 × 860 |
| 2.5K | 2560 × 1600 | 1480 × 900 |

启动时窗口居中，Tauri 会按系统缩放和任务栏以外的工作区限制初始尺寸。原生菜单会占用部分高度。
打开后仍可手动调整大小、最大化或按 F11 全屏，最小窗口内尺寸为 880 × 600。

## 安装与打包

使用 Node 24、Python 3.13、Rust stable（MSVC）、Visual Studio C++ Build Tools 和 Inno Setup 6.7。
构建与运行要求见 [Tauri Windows 环境](https://v2.tauri.app/start/prerequisites/)。在本目录运行：

```powershell
python -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install --require-hashes -r backend/requirements-dev.lock.txt
npm.cmd ci --prefix frontend
winget install --id JRSoftware.InnoSetup -e
npm.cmd run pack --prefix desktop
```

双击 `desktop/release/Lore-Setup.exe` 启动安装向导。可选安装目录和桌面快捷方式，
默认安装到当前用户的应用目录，并在开始菜单中创建 Lore 入口。学习数据存放在独立的 `%LOCALAPPDATA%/Lore/`，卸载后可继续用于重装。
发布版自带静态界面和 Python 运行时。Node.js 仅用于开发和构建。安装程序在缺少 WebView2 时通过 Microsoft 引导程序联网安装，免安装版需要系统已有 WebView2。
安装版使用 %LOCALAPPDATA%/Lore。可通过 LORE_DATA_DIR 显式指定自定义数据目录。
安装包使用 LZMA2 最大压缩级别和 32 MiB 字典。
可用 `LORE_ISCC` 指定 Inno Setup 编译器，用 `LORE_CARGO` 指定 cargo，用 `LORE_WEBVIEW2_BOOTSTRAPPER` 提供已下载的 Microsoft 引导程序。
向导使用 Inno Setup 6.7.3 随附源码中的简体中文社区译本，译本原样保存在 `desktop/installer-languages/`。
需要单独构建免安装目录时，运行 `npm.cmd run pack --prefix desktop -- --portable`。
免安装目录为 `desktop/release/Lore/`，复制时须保留其中的 `resources/`。
发行版默认使用软件渲染以降低首页空闲时的内存占用。需要 GPU 加速时，在启动前设置
`LORE_HARDWARE_ACCELERATION=1`。
构建脚本校验已安装的 Python 运行依赖版本和 wheel 文件记录，请先按锁文件准备构建环境。

运行 `node desktop/tests/packaged-smoke.cjs` 可以从包含中文和空格的临时路径验证发布目录，
同时测量服务启动和课程详情接口耗时。
在尚未注册安装 Lore 或旧版 Lore 的 Windows 测试用户下运行 `node desktop/tests/installer-smoke.cjs`，
可验证中文安装、已安装运行时和卸载。

## 验证

在 `backend/` 运行 `.venv/Scripts/python.exe -m pytest tests` 和
`.venv/Scripts/python.exe -m compileall app`。
在 `frontend/` 运行 `npm.cmd run build` 和 `npm.cmd run test:component`。

端到端测试在 `frontend/` 运行 `npx.cmd playwright install chromium`，再运行
`npm.cmd run test:e2e:desktop`。测试使用独立数据目录和确定性回复，无需真实 API Key。

在桌面工程目录验证发行版静态界面。测试启动前会检查源码指纹，静态文件缺失或过期时自动重建。

```powershell
node desktop/check-version.cjs
$env:LORE_TEST_STATIC='1'
$env:LORE_TEST_EDGE='1'
npm.cmd run test:e2e:desktop --prefix frontend
```

## 答题卡

课件正文使用 React Markdown 渲染，支持代码块、表格和公式。随堂自测直接显示在讲解对应位置，确认选项后即显示结果和解析。阶段验收和结课考核从课件工具栏或正文入口打开独立答题卡。题号栏区分已提交和草稿，
作答过程沿用本机自动保存与版本冲突处理。单选题可以直接查看判分与解析，开放题在
提交后可以看参考答案，也可以显式请求 AI 反馈。预测验证题先单独锁定预测，再填写
实测结果和对照说明，最后按随题标准自评。

## AI 开课联网

排查生成性能时，可在启动前设置 `LORE_COURSE_TRACE=1`。本地数据目录的 `course-traces/`
会为每项任务保存 JSONL，记录阶段耗时、模型请求轮次、模型响应状态、检查问题数和产物统计。
日志只记录诊断字段，课件原文、学习目标和凭据不写入该日志。

「AI 开课」默认开启「联网查资料」，可以按课程关闭。应用把从学习目标提取的搜索词发给
搜索服务，默认使用 Bing RSS。开课最多并行发起两次搜索，最多保留六条标题、链接和短摘要。
搜索没有额外的模型调用。搜索失败时仍会生成课程。

可在启动应用前设置 `LORE_SEARXNG_SEARCH_URL` 指向可信 SearXNG 实例的
`/search` 地址，例如 `http://127.0.0.1:8888/search`。该实例应开启 JSON 输出。
课程路线中的「实践环境与资料」显示学习契约中的实践环境、约束和可用的搜索来源。关闭联网仍可查看实践环境。
后续课时沿用这份环境和资料。涉及版本、兼容性或规则时，以来源页面为准。
内置 AI 可用 `get_system_info` 读取操作系统和架构。开课时会将这两项作为环境设计依据，
并保存到课程的生成上下文。学习目标中指定的目标平台优先。

## WebDAV 云同步

在「设置 → 云同步」填写独立的 WebDAV 目录地址、用户名和令牌，测试连接后立即同步。
另一台设备配置相同目录即可同步课程、对话、附件和学习进度。
模型密钥保存在当前 Windows 用户的凭据管理器。本机旧明文配置会在写入和读回验证成功后
迁移。换电脑后请重新配置模型密钥。WebDAV 密码保留到本次启动结束。

## 首次使用与模型配置

首次启动会直接进入「首页」。主页内的 AI 提示提供「配置 AI 接口」和「暂不启用」两个选项，
也可以直接阅读本地课程。所有预设提供商和模型默认关闭。
在「设置 → 模型提供商」选择或添加提供商，填写接口地址和 API Key，然后导入或手动添加模型。
使用提供商名称旁的开关启用连接。首次启用时会选中第一个可用模型，也可以在模型列表里选择「设为默认」。

桌面流程回归在 `frontend/` 运行 `npm.cmd run test:e2e:desktop`，使用独立临时数据和
固定模型回复。可设置 `$env:LORE_TEST_EDGE='1'` 使用已安装的 Edge；否则先安装
Playwright Chromium。开发模式测试使用 8291 和 3811，静态发行版测试仅使用 3811，不占用桌面应用端口。

本机与云端同时修改会提示冲突，替换前产生的备份存于 `data/sync-backups/`。
快照压缩上限 64 MiB，解压后上限 128 MiB；服务需支持带强 ETag 的条件写入。
使用 HTTPS；HTTP 仅用于本机测试。


### 源码与发布版验证

- 源码 Tauri 冒烟运行 `node desktop/tests/smoke.cjs`。发布版运行
  `node desktop/tests/packaged-smoke.cjs` 和 `node desktop/tests/smoke.cjs --release`。
  可为打包和两条发布版检查设置同一个 `LORE_RELEASE_DIR`，将验证包写入独立目录。
- 前端额外检查使用 `npx.cmd tsc --noEmit --incremental false --noUnusedLocals --noUnusedParameters`。
  `tests/desktop/` 使用桌面 API 入口。兼容入口的 `tests/e2e/` 和
  `npm.cmd run explore` 由桌面工程维护者按需运行，使用场景见探索测试目录的 README。
- Windows 未获符号链接权限时，涉及目录链接和文件链接的后端用例会跳过。
  真实模型冒烟由 `SMOKE_REAL_LLM=1` 显式启用，隔离回归默认跳过。

课程回收站只在本机恢复。若排查旧版留下的元数据，在 `backend/` 中运行
`.venv/Scripts/python.exe -m app.course_archive <course-archive目录>`，可以列出候选文件供人工核对。
同步冲突页面按使用云端版本的方向展示变化，选择上传本机版本时新增与移除的方向相反。


隔离性能用例包含 10 门课、同课 15 条生成历史和约 1 MiB 的长会话。首页单次请求读取
一次阅读位置和每门课一次进度，生成历史对同一门课只加载一次课程文件。长会话停止后的
状态检查每次返回 60 字节，终态后下载一次约 1 MiB 的完整会话。同机各执行 25 次时，
状态接口中位数约 1.7 毫秒，完整会话接口约 8.6 毫秒，写入检查点约 14.2 毫秒。
这些时间来自本机隔离夹具。


| 兼容入口场景 | 桌面入口覆盖 |
| --- | --- |
| 对话附件、聊天中断 | `desktop-regressions.spec.ts` 验证上传尚未返回时发送、停止后恢复、附件随会话持久化 |
| 主题 | `desktop-regressions.spec.ts` 验证系统跟随、固定模式、侧栏切换和键盘选择 |
| 自动质检与启动 | `desktop-regressions.spec.ts` 验证历史质检记录仅供内部诊断，以及主界面在后台连接期间即可显示 |
| 模型配置、开课及续课、课件阅读、练习、进度和归档、侧栏拖动 | `model-onboarding.spec.ts` 验证当前桌面操作路径 |
