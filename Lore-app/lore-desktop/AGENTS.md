# 桌面工程约定

运行与安装见 README.md。

- 保留 Tauri + 本机 FastAPI + Next.js 架构，服务仅监听回环地址。
- 后端改动运行 pytest 和 compileall；前端改动运行生产构建。
- 对话、设置、附件行为改动按需运行 Playwright 端到端测试。
- 测试使用隔离数据与 fixture 回复，不调用真实模型、不访问用户学习数据。
- 课程规则和 schema 使用后端 `app/course_facts.py`、`app/course_validation.py`，角色规范读取仓库 `preset/skills`。
- Python 使用 future annotations，TypeScript 保持严格模式。
- data、虚拟环境、node_modules、vendor、.next* 与 release 不纳入 Git。
- 不修改版本号，除非用户明确要求。
