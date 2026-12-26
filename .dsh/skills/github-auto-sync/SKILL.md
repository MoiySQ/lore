---
name: github-auto-sync
description: Lore 项目代码或文档修改验证后，自动提交指定路径，通过 Windows 系统代理推送到 GitHub 当前分支并核验远端提交。也用于处理 GitHub 同步超时或重试。纯问答和只读排查无需提交。
---

# GitHub 自动同步（Lore 项目）

目的：每次功能修改完成后，自动、可核验地把**本次改动**提交到 `MoiySQ/lore` 的当前分支并推送，避免改动只留在本地。本 skill 是仓库根 `AGENTS.md`“自动同步”约定的执行细则。

> 仓库内版本位于仓库根 `.dsh/skills/github-auto-sync/`，是唯一规范来源；用户级 `~/.dsh/skills/github-auto-sync/` 是从仓库安装的副本。修改时先改仓库版本，再复制到用户级目录并提交仓库。

## 何时使用

- 在 Lore 工作区（含 `Lore-app/`）完成用户要求的代码、测试、文档、配置等**文件修改**之后、给出最终答复之前，运行一次自动同步。
- 用户明确要求“提交/推送/同步到 GitHub”时立即运行。
- 不要使用：纯问答、只读排查、没有文件改动；用户明确说“先别提交/不要推送”；改动还在未验证的中间态（先完成相关测试/构建，再同步）。
- 同步本身不运行完整测试或构建，只做 `git diff --check` 轻量检查；完整验证由主任务负责。

## 执行流程

脚本每次同步都会读取当前 Windows 用户启用的 HTTPS 手动代理，遵守系统对 github.com 的例外设置，仅为访问 GitHub 的 Git 子进程临时配置。推送和远端核验使用同一设置。系统未开启手动代理、仅有 PAC 或非 Windows 环境沿用 Git 原有配置。不要硬编码端口、记录代理凭据、关闭 TLS 校验或修改全局 Git 配置。

代理不可用时保留本地提交，恢复连接后重跑原命令。即使本地没有新增提交也要用 `ls-remote` 核验实际远端，不能用本地跟踪引用代替。离线自测运行 `python .dsh/skills/github-auto-sync/scripts/test_auto_sync.py`。

1. 确认改动已完成且相关验证通过（如后端 `pytest` / `compileall`、前端生产构建、e2e 等按工程约定执行）。
2. 在仓库根运行脚本（优先用项目后端虚拟环境解释器，脚本只用标准库，Python 3.9+）：

   ```powershell
   cd <repo-root>
   & 'Lore-app\lore-desktop\backend\.venv\Scripts\python.exe' -X utf8 '.dsh\skills\github-auto-sync\scripts\auto_sync.py' --message "<type>: <摘要>"
   ```

   没有该虚拟环境时改用 `python`。提交信息用 Conventional Commits 风格（`feat:` / `fix:` / `docs:` / `test:` / `refactor:` / `chore:`），简明概括本次改动，可中文。

3. 选文件规则（脚本内置）：
   - 已跟踪文件的修改/删除：默认全部纳入（受保护路径除外）。
   - 新增未跟踪文件：默认只纳入 `Lore-app/`、`docs/`、`design-system/`、`.github/`、`.dsh/` 以及仓库根目录的**普通文件**；无关未跟踪目录（如 `xshell_lab/`）会自动跳过并在输出的 `skipped` 中列出。
   - 本次改动超出默认范围、或仓库里有别人的未提交改动时，用 `--paths <file-or-dir> ...` 精确列出本次改动的文件/目录，只提交这些路径。
   - 首次使用或不确定选中范围时，先加 `--dry-run` 预览 `selected` / `skipped`。
4. 脚本自动完成：清理旧暂存区 → `git add -A` 选中路径 → `git diff --cached --check` → `git commit -m` → `git push -u origin HEAD`（失败重试 3 次）→ `git ls-remote origin refs/heads/<branch>` 核验远端提交 == 本地 `HEAD`。
5. 检查输出（`--json` 可输出纯 JSON）：
   - `remote_verified: true`：同步成功；最终答复给出一行回执：分支、提交 hash、摘要、远端已核验。
   - `pushed: false` 或 `remote_verified: false`：如实写明“已本地提交 `<hash>`，推送/核验失败：`<原因>`”，不得声称已同步；稍后重跑同一命令即可，脚本会继续推送领先的本地提交。
   - `status: "nothing_to_commit"` 且 `remote_verified: true`：无待同步改动。
6. 退出码：`0` 成功（含 up-to-date / dry-run），`2` 校验/提交/推送/核验失败，`3` 非 git 仓库或处于分离头指针状态。

## 硬约束

- 只操作**当前分支**：不切分支、不 rebase、不 force push、不改写历史。
- 不改版本号，不打 tag，不创建 GitHub Release、安装包或发布产物。
- 绝不提交：密钥/凭据（`.env`、`*.pem`、`*.key` 等）、`node_modules/`、`.venv/`、`vendor/`、`__pycache__/`、缓存、`data/`（学习数据，含 `Lore-app/lore-desktop/data/`）、`.runs/`、日志（`*.log`）、构建目录（`.next*`、`dist/`、`build/`、`release/`、`coverage/`）以及无关未跟踪目录。脚本内置保护规则并打印 `skipped`；不要绕过脚本硬塞被保护的文件。
- 不用 `git add -A .` 全量提交；不做破坏性清理（`git reset --hard`、`git clean`、`checkout -- .` 等）。
- 网络失败时保留本地提交，不要撤销提交；重试推送即可。
- 同步前不要顺手改写无关文件；一次同步只包含本次任务改动的文件。

## 脚本

`scripts/auto_sync.py`（仅标准库）：

| 参数 | 说明 |
| --- | --- |
| `-m, --message` | 提交信息；有内容需要提交时必填 |
| `--paths PATH [PATH ...]` | 只提交指定文件/目录（相对仓库根，可重复传） |
| `--dry-run` | 只预览选择/跳过清单，不暂存、不提交、不推送 |
| `--json` | 输出机器可读 JSON |
| `--max-push-attempts N` | 推送重试次数（默认 3） |
| `--repo PATH` | 指定仓库根（默认从当前目录向上查找） |
