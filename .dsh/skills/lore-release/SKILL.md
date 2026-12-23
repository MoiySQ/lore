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
- 当 Release 已存在且含 `Lore-Setup.exe` 时，CI 的 Publish **不会覆盖**该资产；本地重新打包后必须用 `publish --replace-asset`（确认后）或由 CI 在资产缺失时上传，并更新发布说明校验表。
- 本地打包需要 Windows、Node 已安装依赖、Inno Setup（或 `LORE_ISCC`）。本地跑桌面 E2E 可用 `--browser edge`（等价 `LORE_TEST_EDGE=1`）。

以下命令均在仓库根目录执行；把 `release.py` 换成 `.dsh/skills/lore-release/scripts/release.py`，用可用的 Python 3 启动（如 `python`、`py -3` 或工程 venv）。

## 标准流程

1. **升级版本**
   - `python .dsh/skills/lore-release/scripts/release.py bump <x.y.z>`：统一替换 7 个文件并运行 `node Lore-app/lore-desktop/desktop/check-version.cjs` 复核；`--dry-run` 只打印将修改的文件；同版本是 no-op。
   - 写入 `docs/releases/v<x.y.z>.md`：改动摘要、验证情况、安装/升级说明、校验表（安装包文件名/大小/SHA-256、免安装目录大小/文件数）。

2. **本地发布前检查**
   - `python .dsh/skills/lore-release/scripts/release.py check`：版本一致性、后端 compileall + 全量 pytest、前端严格类型检查 + lint + 组件测试 + 生产构建（含静态导出）。
   - `--quick` 跳过后端全量 pytest；`--e2e --browser edge` 额外运行桌面端到端冒烟。发布前应至少跑过一次完整 `check`（包含 E2E）。

3. **本地打包与校验表**
   - `python .dsh/skills/lore-release/scripts/release.py build`：执行 `npm run pack --prefix desktop`，随后运行 `smoke.cjs --release` 与 `packaged-smoke.cjs`（`--skip-smoke` 跳过；`--with-windows-ci` 额外运行安装/便携测试脚本）。产物为 `Lore-app/lore-desktop/desktop/release/Lore-Setup.exe` 与 `Lore/`。
   - `python .dsh/skills/lore-release/scripts/release.py manifest <x.y.z>`：输出校验表并核对发布说明中的 SHA-256 是否与本地安装包一致；不一致时更新发布说明后重跑。

4. **提交并推送 main**
   - 提交版本文件与发布说明（可用 `github-auto-sync` 技能），确认 `git push origin main` 成功，且工作区已干净。

5. **打标签并等待 CI**
   - `python .dsh/skills/lore-release/scripts/release.py tag <x.y.z>`：校验版本与工作区干净、HEAD 与 `origin/main` 一致；创建 annotated tag `v<x.y.z>` 并推送。远端同点幂等；标签指向不同提交时默认拒绝。**已对外发布（Release 已 publish 或资产可下载）的版本禁止 `--move`**；发现已发布版本有缺陷时，必须升级补丁版本（如 `v3.0.0` → `v3.0.1`）重新走完整发布流程，保证 tag/源码/安装包不可变且可追溯。`--move` 仅允许在 Release 尚未发布的同一次发布操作中修正标签。
   - `python .dsh/skills/lore-release/scripts/release.py ci <x.y.z> --wait`：轮询标签触发的运行，打印 job/step 状态；失败时自动下载失败 job 日志到 `.runs/release-logs/` 并打印末尾（`--tail N` 可调）。不等待则直接返回当前状态；也可 `--run-id <id>` 指定运行。

6. **创建/更新 Release 并上传安装包**
   - 首选由标签 CI 的 Publish job 创建/更新 Release 并上传 CI 构建的 `Lore-Setup.exe`。
   - 若 CI 已通过但 Release 或资产缺失，或需要用本地验证过的安装包：`python .dsh/skills/lore-release/scripts/release.py publish <x.y.z>`。它会创建/更新 Release（标题 `Lore v<版本>`，正文取 `docs/releases/v<版本>.md`），上传或在一致时保留 `Lore-Setup.exe`；发布说明摘要必须与本地安装包一致（`--skip-notes-check` 仅用于明确知情）。本地与远端资产不一致时默认拒绝，确认后用 `--replace-asset`。`--dry-run` 只打印计划，不改 GitHub。
   - 脚本要求本地标签与远端标签指向同一提交。

7. **最终核验（必须全部 OK 才能报告发布完成）**
   - `python .dsh/skills/lore-release/scripts/release.py verify <x.y.z>`：检查发布说明存在、远端标签等于本地标签、Release 已发布且正文一致、`Lore-Setup.exe` 大小与 SHA-256 摘要一致、标签触发的 CI `completed/success` 且 `head_sha` 就是标签提交。
   - 失败时先按第 8 节定位，不要向用户宣称发布成功。

## 失败处理

- **标签 CI 失败**：`ci <ver> --wait`（或 `ci --run-id <id> --tail 150`）会打印失败 job 的日志末尾；完整日志在 `.runs/release-logs/ci-<run>-<job>.log`。修复真实原因（测试、打包、导入校验、安装/启动）→ 提交推送 `main` → 重新打标签（见下）→ 重新 `ci --wait`。
- **修复已发布版本**：若该版本已经发布过 Release 或安装包可被下载，**禁止移动标签**；按语义化版本升级补丁位（`bump <x.y.z+1>`），写新的发布说明，推送 `main` 后创建新标签并走完整 CI/资产/verify 流程。旧版本的 Release 保留为历史记录，不做 `--replace-asset` 覆盖（除非是本次尚未对外发布的发布修正）。旧标签触发的 run 不会自动改变。
- **重打标签后资产摘要不一致**：标签 CI 不会替换已存在的 Release 资产；本地重新 `build` 后先用 `manifest <ver>` 更新 `docs/releases/v<ver>.md` 的校验表，再 `publish <ver> --replace-asset`（会同步 Release 正文；若正文变化，CI 的 Publish 在之后也可能 PATCH 为仓库中同一份说明文件），最后 `ci <ver> --wait` 与 `verify <ver>`。
- **Release 资产缺失但 CI Publish 通过**：检查 Publish job 日志；若是并发/权限/网络问题可重跑或直接 `publish <ver>` 上传本地验证过的安装包，然后 `verify <ver>` 确认摘要和大小。
- **Windows 构建通过但 Linux 测试失败（或相反）**：以标签 CI 的完整结果为准；环境路径/大小写/换行/子进程启动顺序等问题常只在单平台暴露。
- **`tag` 报 HEAD 与 origin/main 不一致/工作区脏**：先提交并推送 `main`；不要在 `--allow-dirty`/`--allow-not-main` 下发布。
- **长期选项**：`bump --dry-run`、`manifest`、`ci <ver>`（不等待）、`--run-id`、`--tail`，`--help` 可查全部参数。

## 完成检查清单

- [ ] `node Lore-app/lore-desktop/desktop/check-version.cjs` 输出 `v<版本>`，7 个版本文件一致
- [ ] `check`（含后端 pytest、前端构建与 E2E）通过
- [ ] `docs/releases/v<版本>.md` 校验表与本地安装包一致
- [ ] `main` 已推送，标签 `v<版本>` 指向该提交
- [ ] 标签 CI 所有 job 成功（含 Publish）
- [ ] `verify <版本>` 全部 `[OK]` 且退出码 0
