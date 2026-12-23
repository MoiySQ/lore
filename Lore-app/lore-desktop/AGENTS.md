# 桌面工程约定

运行与安装见 README.md。

- 保留 Tauri + 本机 FastAPI + Next.js 架构，服务仅监听回环地址。
- 后端改动运行 pytest 和 compileall；前端改动运行生产构建。
- 对话、设置、附件行为改动按需运行 Playwright 端到端测试。
- 自动化测试使用隔离数据与 fixture 回复，不调用真实模型、不访问用户学习数据；真实模型课程验收必须显式单独运行并把课程生成到隔离目录，不得与 fixture 测试混为一谈。
- 课程规则和 schema 使用后端 `app/course_facts.py`、`app/course_validation.py`，角色规范读取仓库 `preset/skills`。
- 课程生成、校验器、prompt 与课程 UI 改动遵循根目录 `.dsh/skills/lore-course-quality/SKILL.md`：先补合法/非法样本测试；结构分/质量分/首课 smoke 不等于完整课程高质量，交付前须跑真实模型长课并对课程目录执行 `audit_course.py --json --check` 与人工抽查；不得把未验证写成已验证。
- Python 使用 future annotations，TypeScript 保持严格模式。
- data、虚拟环境、node_modules、vendor、.next* 与 release 不纳入 Git。
- 不修改版本号，除非用户明确要求。
