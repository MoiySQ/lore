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
- **已对外发布的版本不可变**：Release 已 publish 或安装包可下载后，禁止移动 tag、强推标签或替换资产；缺陷修复必须升级补丁版本（如 `v3.0.0` → `v3.0.1`）并重新走完整发布与 `verify` 流程。

## 课程质量与验证

- 课程生成分支的增删、返修、评审与用户界面取舍遵循 [课程生成的产品方向与改动准则](docs/course-direction.md)。优先修复教学设计与首次生成中的问题。普通修改记录具体障碍和验证结果，涉及教学判据、数据、成本或功能增删时补充正反对照、停止条件和回退办法。重复修改需有新证据或可验证的新机制。双领域调试和人工抽查由开发者承担，发行版生成与作答评审由系统自动完成。

- 课程生成、校验器、prompt、课程 UI 与真实长课验收遵循 `lore-course-quality` 技能（`.dsh/skills/lore-course-quality/SKILL.md`，同时安装于用户级技能目录）。
- 结构校验通过、质量分 100、单课 smoke 或 fixture 单测通过都不等于完整课程“高质量”。面向用户的交付与发布前，必须用真实模型运行完整课程（含末课综合验收），并对真实课程目录运行 `audit_course.py` 与人工抽查；发布说明中如实区分 smoke 与完整验收，不把未执行的验证写成已执行。
- 机械校验必须符合实际 schema 语义（如自测 `ans` 为 0 基；无 `expected_output` 的“独立验收”开放题不参与答案比较），每条校验规则须同时有合法与非法样本测试；发现误报先按 defect 修复并补回归用例。
- 不得靠无限 prompt 叠加、阻断结果缓存复放或 no-op 返修空转掩盖校验器/模型冲突；跨阶段事实保持单一事实源，返修有界并保留可下载运行日志。
