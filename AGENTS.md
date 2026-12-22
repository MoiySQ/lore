# 知序项目协作说明

- 项目托管在 GitHub 私有仓库 `MoiySQ/lore`。
- 用户要求发布项目更新时，将验证后的发布提交同步推送到该仓库。版本发布按根目录 README 的标签流程执行，并确认 GitHub Release 中的安装包可用。
- 应用工程的开发和验证约定见 `Lore-app/AGENTS.md`。

## 自动同步

- 每次完成用户要求的代码或文档修改后，使用 `$github-auto-sync` 将当前工作区中可提交的修改快速提交并推送到当前分支。
- 该技能的定义与脚本在仓库 `.dsh/skills/github-auto-sync/`（同时安装于用户级技能目录）。在仓库根执行 `python .dsh/skills/github-auto-sync/scripts/auto_sync.py --message "<type>: <摘要>"`，指定 `--paths` 可只提交本次改动的文件；脚本完成后核验远端分支提交与本地 HEAD 一致。
- 自动同步只执行轻量的 `git diff --check`，不默认运行完整测试或构建。
- 自动同步不得修改版本号，不创建标签、GitHub Release、安装包或其他发布产物。
- 不提交密钥、凭据、依赖目录、缓存、数据目录、构建目录和 release 产物。

## 版本发布

- 用户要求发版、打标签或重新发布安装包时，使用 `lore-release` 技能（`.dsh/skills/lore-release/SKILL.md`，同时安装于用户级技能目录）；脚本 `.dsh/skills/lore-release/scripts/release.py` 提供 `bump` / `check` / `build` / `manifest` / `tag` / `publish` / `ci` / `verify`。
- 发布前先把版本升级与 `docs/releases/v<版本>.md` 提交并推送 `main`，再推标签；标签 CI 的 Publish 在 Release 已包含 `Lore-Setup.exe` 时保留已有资产，重新打包后需核对摘要并按需 `publish --replace-asset`。
- 只有 `verify <版本>` 全部 `[OK]`（标签、Release 正文、资产大小与 SHA-256、标签 CI 通过）才算发布完成。
