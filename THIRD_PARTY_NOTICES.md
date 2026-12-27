# 第三方来源与许可证说明

本文件记录仓库扫描到的历史上游项目、直接依赖和打包工具。它用于补充项目自己的 [MIT License](LICENSE)，不替代各依赖包随附的许可证文本。

## 扫描结论

- `git ls-files` 未发现跟踪的 `vendor`、`third_party` 或独立第三方源码目录。
- 历史 StudyMate 阶段的 `StudyMate-app/studymate-desktop/engine-node/` 曾通过 npm 使用 `@yunmiao/studymate@2.0.1`。当时的 `package-lock.json` 标记为 MIT，当前归档分支已经移除该消费层和它生成的 vendor 目录。
- `Lore-app/LICENSE` 保留了历史 StudyMate/Lore 工程中的 `Cattofu` 与 `Lore contributors` 版权声明。对应上游项目见 [Miaotofu01/Study-Mate](https://github.com/Miaotofu01/Study-Mate)。
- 下面的运行时清单来自 `package.json`、`requirements.txt`、锁文件和 `Cargo.toml`。它列出直接依赖，传递依赖仍以各自锁文件和安装包中的许可证文件为准。

## 历史上游项目

| 项目 | 在本仓库中的关系 | 许可证 |
| --- | --- | --- |
| [`Miaotofu01/Study-Mate`](https://github.com/Miaotofu01/Study-Mate) / [`@yunmiao/studymate@2.0.1`](https://www.npmjs.com/package/@yunmiao/studymate/v/2.0.1) | StudyMate 阶段的课程渲染、校验和工作区发现通过 npm 包消费，未把上游包源码提交进当前仓库 | MIT |

## 当前直接依赖

### 桌面与前端

| 项目 | 用途 | 许可证 |
| --- | --- | --- |
| [`Tauri`](https://github.com/tauri-apps/tauri) 与 [`tauri-plugin-single-instance`](https://github.com/tauri-apps/plugins-workspace) | Windows 桌面外壳与单实例控制 | MIT 或 Apache-2.0 |
| [`React`](https://github.com/facebook/react) 与 [`Next.js`](https://github.com/vercel/next.js) | 前端界面与静态导出 | MIT |
| [`Tailwind CSS`](https://github.com/tailwindlabs/tailwindcss)、[`class-variance-authority`](https://github.com/joe-bell/cva)、[`clsx`](https://github.com/lukeed/clsx)、[`tailwind-merge`](https://github.com/dcastil/tailwind-merge) | 样式和组件变体 | MIT，CVA 为 Apache-2.0 |
| [`Radix UI`](https://github.com/radix-ui/primitives) | Toggle Group 无障碍交互原语 | MIT |
| [`Lucide`](https://github.com/lucide-icons/lucide) | 界面图标 | ISC |
| [`Dagre`](https://github.com/dagrejs/dagre) | 课程图布局 | MIT |
| [`Cytoscape.js`](https://github.com/cytoscape/cytoscape.js) | 图谱相关声明依赖 | MIT |
| [`react-markdown`](https://github.com/remarkjs/react-markdown)、[`remark-gfm`](https://github.com/remarkjs/remark-gfm)、[`remark-math`](https://github.com/remarkjs/remark-math)、[`rehype-katex`](https://github.com/remarkjs/rehype-katex) 与 [`KaTeX`](https://github.com/KaTeX/KaTeX) | Markdown、GFM、数学公式渲染 | MIT |
| [`Playwright`](https://github.com/microsoft/playwright) | 浏览器和桌面回归测试 | Apache-2.0 |
| [`Vitest`](https://github.com/vitest-dev/vitest) 与 [`Testing Library`](https://github.com/testing-library/react-testing-library) | 前端组件测试 | MIT |
| [`TypeScript`](https://github.com/microsoft/TypeScript) | 前端类型检查 | Apache-2.0 |
| [`ESLint`](https://github.com/eslint/eslint)、[`PostCSS`](https://github.com/postcss/postcss)、[`autoprefixer`](https://github.com/postcss/autoprefixer) 与 [`jsdom`](https://github.com/jsdom/jsdom) | 前端开发、样式构建和测试环境 | MIT |
| [`DefinitelyTyped`](https://github.com/DefinitelyTyped/DefinitelyTyped) 的 Node、React 和 React DOM 类型包 | TypeScript 类型声明 | MIT |

### 本机后端与文档处理

| 项目 | 用途 | 许可证 |
| --- | --- | --- |
| [`FastAPI`](https://github.com/fastapi/fastapi) 与 [`Uvicorn`](https://github.com/encode/uvicorn) | 本机 HTTP、SSE 服务和应用入口 | MIT，Uvicorn 为 BSD-3-Clause |
| [`openai-python`](https://github.com/openai/openai-python) | OpenAI 兼容模型调用 | Apache-2.0 |
| [`Pydantic`](https://github.com/pydantic/pydantic) 与 [`jsonschema`](https://github.com/python-jsonschema/jsonschema) | 数据模型、Schema 和结构校验 | MIT |
| [`HTTPX`](https://github.com/encode/httpx) 与 [`httpx-sse`](https://github.com/florimondmanca/httpx-sse) | HTTP 和流式响应 | BSD-3-Clause，httpx-sse 为 MIT |
| [`PyYAML`](https://github.com/yaml/pyyaml)、[`markdown-it-py`](https://github.com/executablebooks/markdown-it-py) | YAML 和 Markdown 处理 | MIT |
| [`pypdf`](https://github.com/py-pdf/pypdf) | PDF 文本提取 | BSD-3-Clause |
| [`python-docx`](https://github.com/python-openxml/python-docx)、[`openpyxl`](https://foss.heptapod.net/openpyxl/openpyxl)、[`python-pptx`](https://github.com/scanny/python-pptx) | DOCX、XLSX 和 PPTX 导入 | MIT |
| [`python-multipart`](https://github.com/Kludex/python-multipart) | 上传表单解析 | Apache-2.0 |
| [`pytest`](https://github.com/pytest-dev/pytest) | 后端测试 | MIT |

### Rust 与 Windows 组件

| 项目 | 用途 | 许可证 |
| --- | --- | --- |
| [`serde_json`](https://github.com/serde-rs/json) 与 [`getrandom`](https://github.com/rust-random/getrandom) | Rust 数据序列化和随机数 | MIT 或 Apache-2.0 |
| [`tauri-build`](https://github.com/tauri-apps/tauri) | Tauri 构建脚本 | MIT 或 Apache-2.0 |
| [`webview2-com`](https://github.com/wravery/webview2-rs) | Windows WebView2 绑定 | MIT |
| [`windows-rs`](https://github.com/microsoft/windows-rs) | Windows API 绑定 | MIT 或 Apache-2.0 |

打包脚本使用 Inno Setup。其许可证文本已经随仓库保存在 [`Lore-app/lore-desktop/desktop/installer-languages/LICENSE-Inno-Setup.txt`](Lore-app/lore-desktop/desktop/installer-languages/LICENSE-Inno-Setup.txt)。WebView2 运行时、Windows 系统组件和模型服务还受各自供应商条款约束，未由本文件重新授权。

## 使用提醒

根目录 [`LICENSE`](LICENSE) 只授予本项目原创部分的 MIT 许可。修改、再分发或制作安装包时，应保留本文件、`Lore-app/LICENSE`、Inno Setup 许可证，以及依赖安装目录和发布包中随附的许可证与版权声明。仓库已经停止开发，本文件也没有承诺对传递依赖做持续的许可证更新或法律审查。
