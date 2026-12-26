---
name: lore-release
description: 在 Lore（MoiySQ/lore）发布桌面版新版本时使用：统一升级版本文件、运行发布前检查与打包、创建或重打版本标签、创建/更新 GitHub Release 并上传 Lore-Setup.exe、等待并诊断标签 CI、核验发布完成。用于“发布新版本 / 发版 / 打 tag / 重传安装包 / 发布 CI 失败排查”；普通代码同步用 github-auto-sync，不用本技能。
---

# Lore 桌面版发布

目标：把一个已验证的提交发布为可下载、可核验的 Windows 安装包。结束前，标签、Release 资产、更新说明与标签 CI 必须全部一致。

## 适用与边界

- 适用：发新版本、升级版本号、创建/移动发布标签、重新上传安装包、排查标签 CI 或 Release 失败。
- 不适用：普通代码/文档修改后的提交推送（用 `github-auto-sync`）；修改版本号本身不构成发版，发版必须完成本流程的最终核验。
- 脚本：`.dsh/skills/lore-release/scripts/release.py`（仅标准库，Python 3.9+）。GitHub 凭证在脚本内通过 `git credential fill` 读取，**不要打印、粘贴、写入或提交 token**。

## 前置事实

- 版本号采用语义化 `主版本.次版本.补丁版本`（无前导零）；标签为 `v<版本>`。
- 7 个版本文件由 `bump` 统一维护：桌面/前端 `package.json` 与 `package-lock.json`、`src-tauri/tauri.conf.json`、`src-tauri/Cargo.toml`、`src-tauri/Cargo.lock`。不要手改其中一部分。
- 工作流：`.github/workflows/desktop-ci.yml`。标签推送触发 Windows 构建、安装/启动检查和 Publish；`main` 推送也会触发 Linux/Windows 测试。
- 发布顺序：先把含版本升级与发布说明的提交推送 `main`，再推标签。**禁止**在未推送的提交上打标签。
- 已发布的标签、说明和安装包不可覆盖。缺失资产时，只上传与标签提交中校验表一致的安装包。修复已发布版本必须升补丁位。
- 本地打包需要 Windows、Node 已安装依赖、Inno Setup（或 `LORE_ISCC`）。本地跑桌面 E2E 可用 `--browser edge`（等价 `LORE_TEST_EDGE=1`）。

以下命令均在仓库根目录执行；把 `release.py` 换成 `.dsh/skills/lore-release/scripts/release.py`，用可用的 Python 3 启动（如 `python`、`py -3` 或工程 venv）。

## 标准流程

1. **升级版本**
   - `python .dsh/skills/lore-release/scripts/release.py bump <x.y.z>`：统一替换 7 个文件并运行 `node Lore-app/lore-desktop/desktop/check-version.cjs` 复核；`--dry-run` 只打印将修改的文件；同版本是 no-op。
   - 写入 `docs/releases/v<x.y.z>.md`：改动摘要、验证情况、安装/升级说明、校验表（安装包文件名/大小/SHA-256、免安装目录大小/文件数）。

2. **本地发布前检查**
   - `python .dsh/skills/lore-release/scripts/release.py check` 执行版本、发布和审计脚本自测、引擎与后端 pytest、后端语法、前端类型检查、lint、组件测试和静态构建。
   - `--quick` 跳过后端和课程引擎 pytest。发版前完整执行 `check --e2e --browser edge`。仅改脚本时可先运行 `python .dsh/skills/lore-release/scripts/test_release.py`，测试模拟 Git 与 GitHub 写操作。

3. **本地打包与校验表**
   - `python .dsh/skills/lore-release/scripts/release.py build`：执行 `npm run pack --prefix desktop`，随后运行 `smoke.cjs --release` 与 `packaged-smoke.cjs`（`--skip-smoke` 跳过；`--with-windows-ci` 额外运行安装/便携测试脚本）。产物为 `Lore-app/lore-desktop/desktop/release/Lore-Setup.exe` 与 `Lore/`。
   - `python .dsh/skills/lore-release/scripts/release.py manifest <x.y.z>` 核对本地安装包大小与 SHA-256。须有且仅有一组对应校验行，按命令输出填写发布说明。

4. **提交并推送 main**
   - 提交版本文件与发布说明（可用 `github-auto-sync` 技能），确认 `git push origin main` 成功，且工作区已干净。

5. **打标签并等待 CI**
   - `python .dsh/skills/lore-release/scripts/release.py tag <x.y.z>`：校验版本与工作区干净、HEAD 与 `origin/main` 一致；创建 annotated tag `v<x.y.z>` 并推送。远端同点幂等；标签指向不同提交时默认拒绝。**已对外发布（Release 已 publish 或资产可下载）的版本禁止 `--move`**；发现已发布版本有缺陷时，必须升级补丁版本（如 `v3.0.0` → `v3.0.1`）重新走完整发布流程，保证 tag/源码/安装包不可变且可追溯。`--move` 仅允许在 Release 尚未发布的同一次发布操作中修正标签。
   - `python .dsh/skills/lore-release/scripts/release.py ci <x.y.z> --wait`：轮询标签触发的运行，打印 job/step 状态；失败时自动下载失败 job 日志到 `.runs/release-logs/` 并打印末尾（`--tail N` 可调）。不等待则直接返回当前状态；也可 `--run-id <id>` 指定运行。

6. **创建/更新 Release 并上传安装包**
   - 标签 CI 在首次上传前执行 `manifest`。已有安装包则保留，仍需最终核验。
   - 若 Release 或资产缺失，用 `python .dsh/skills/lore-release/scripts/release.py publish <x.y.z>` 创建或补齐。安装包须匹配校验表。已发布标题、正文或资产不一致时命令停止，`--replace-asset` 只适用于明确标记为草稿的响应。`--dry-run` 不访问 GitHub API。
   - 脚本要求本地标签与远端标签指向同一提交。发布和核验均以标签提交中的说明为准，工作区或自定义文件不能改写该版本的校验表。

7. **最终核验（必须全部 OK 才能报告发布完成）**
   - `python .dsh/skills/lore-release/scripts/release.py verify <x.y.z>` 检查标签一致、已发布正文与仓库说明一致、在线安装包大小与 SHA-256 符合校验表、标签 CI 成功且对应同一提交。本地有安装包时还需与本地文件一致。无本地文件时核对的是 GitHub 资产元数据，未重新下载验算。
   - 失败时按下方故障处理说明定位，暂缓宣布成功。

## 失败处理

- **标签 CI 失败**。`ci <ver> --wait` 查看失败日志。同一提交的临时故障重跑原任务。代码修复先推送 main，仅本次尚未发布的标签可用 `--move`。脚本在写入前查询发布状态，远端改动使用带预期标签对象的推送。
- **修复已发布版本**。保留旧版，升级补丁位，提交说明并重新完成发布和核验。禁止通过移动标签或替换资产修正已发布版本。
- **CI 重建摘要不一致**。暂停首次上传。核对提交、依赖与安装测试。若只有打包字节差异且本地保留了与标签校验表一致、已验证的原包，用 `publish <ver>` 首次上传原包，再重跑失败的发布任务并执行 `verify`。缺少可信原包时停止，查清后按发布状态决定是否换版本。
- **Release 资产缺失但 CI Publish 通过**：检查 Publish job 日志；若是并发/权限/网络问题可重跑或直接 `publish <ver>` 上传本地验证过的安装包，然后 `verify <ver>` 确认摘要和大小。
- **Windows 构建通过但 Linux 测试失败（或相反）**：以标签 CI 的完整结果为准；环境路径/大小写/换行/子进程启动顺序等问题常只在单平台暴露。
- **`tag` 报 HEAD 与 origin/main 不一致/工作区脏**：先提交并推送 `main`；不要在 `--allow-dirty`/`--allow-not-main` 下发布。
- **长期选项**：`bump --dry-run`、`manifest`、`ci <ver>`（不等待）、`--run-id`、`--tail`，`--help` 可查全部参数。

## 完成检查清单

- [ ] `node Lore-app/lore-desktop/desktop/check-version.cjs` 输出 `v<版本>`，7 个版本文件一致
- [ ] `check --e2e`（含脚本自测、引擎与后端 pytest、前端构建与 E2E）通过
- [ ] `docs/releases/v<版本>.md` 校验表与本地安装包一致
- [ ] `main` 已推送，标签 `v<版本>` 指向该提交
- [ ] 标签 CI 所有 job 成功（含 Publish）
- [ ] `verify <版本>` 全部 `[OK]` 且退出码 0
