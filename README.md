# 知序 · Lore

知序是一个 Windows 本地 AI 学习助手。输入学习目标即可生成课程路线，阅读课件、完成练习并记录学习进度。应用支持自定义模型，也可以通过 WebDAV 在设备之间同步课程、对话和进度。

双击根目录 `启动桌面版.cmd`。首次启动会构建界面。
安装依赖、打包和验证见 [桌面工程说明](StudyMate-app/studymate-desktop/README.md)。

## 工程目录

- `StudyMate-app/studymate-desktop/desktop/`：Tauri 桌面壳和 Windows 打包脚本。
- `StudyMate-app/studymate-desktop/backend/`：本机 Python 服务及测试。
- `StudyMate-app/studymate-desktop/frontend/`：桌面界面及测试。
- `StudyMate-app/studymate-desktop/engine-node/`：上游引擎依赖及 CLI。
- `StudyMate-app/studymate-desktop/engine/`：图片池检查工具。
- `StudyMate-app/preset/skills/`：课程生成使用的角色规范。
- `StudyMate-app/templates/`：学习数据模板。

学习数据与模型配置在运行后自动创建于 `StudyMate-app/studymate-desktop/data/`，不进入 Git。
测试种子是自动化测试所需的固定输入，保存在 `backend/seed/`。
上游引擎由锁定的 npm 依赖获取，无需保留插件工程副本。

## 源码更新与版本发布

源码托管于 [MoiySQ/lore](https://github.com/MoiySQ/lore) 私有仓库。更新提交后运行 `git push`，将当前分支同步到 GitHub。

发布时，把对应提交推送到 `main`，再为该提交打一个新的版本标签并推送。以 `v1.0.0` 为例：

```powershell
git push origin main
git tag -a v1.0.0 -m "Release v1.0.0" main
git push origin v1.0.0
```

推送 `v*` 标签会启动 GitHub Actions。桌面检查通过后，流程会把 Windows 安装包上传到 [GitHub Releases](https://github.com/MoiySQ/lore/releases)。

仓库收录源码、测试、锁文件和许可证。`.gitignore` 排除了依赖目录、运行数据、密钥、打包产物和构建缓存。

许可证见 [LICENSE](StudyMate-app/LICENSE)。
