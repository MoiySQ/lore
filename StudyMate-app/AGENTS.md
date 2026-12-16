# 工程说明

当前项目仅维护独立桌面版，入口见仓库根 README.md。

- `studymate-desktop/`：应用源码、测试和依赖配置。
- `preset/skills/` 与 `templates/`：运行时直接读取，必须保留。
- 引擎从 `studymate-desktop/engine-node/` 的锁定 npm 依赖获取。
- 不提交学习数据、配置密钥、依赖目录、构建及打包产物。
- 不恢复旧 Web 账号系统、插件发布工程或历史数据目录。
- 子工程验证约定见 `studymate-desktop/AGENTS.md`。
