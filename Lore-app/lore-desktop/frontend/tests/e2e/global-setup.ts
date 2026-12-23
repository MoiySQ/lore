import fs from "node:fs";
import path from "node:path";

import { BACKEND_URL, E2E_CONFIG_PATH, ensureWorkspaceConfig } from "./constants";

const E2E_API_KEY = "sk-e2e-fixture";
const FIXTURE_SETTINGS = () => {
  const now = Date.now() / 1000;
  const preset = (id: string, name: string, baseUrl: string, model: string) => ({
    id,
    name,
    kind: "preset",
    preset_key: id,
    base_url: baseUrl,
    api_key: "",
    api_format: "openai_chat",
    enabled: id === "deepseek",
    models: [{ name: model, enabled: true, modalities: null, reasoning: null }],
    created_at: now,
  });
  return {
    ai_setup_completed: true,
    preset_models_cleaned: true,
    providers: [
      {
        ...preset("deepseek", "DeepSeek", "https://api.deepseek.com", "deepseek-chat"),
        api_key: E2E_API_KEY,
      },
      preset("siliconflow", "SiliconFlow", "https://api.siliconflow.cn/v1", "deepseek-ai/DeepSeek-V3"),
      preset("dashscope", "DashScope", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
      preset("openai", "OpenAI", "https://api.openai.com/v1", "gpt-4o-mini"),
    ],
    active: { provider_id: "deepseek", model: "deepseek-chat" },
    // 与后端 PERSONA_PROMPT 一致（config.py，2026-10-03 拍板⑧后的主教练口径）
    system_prompt:
      "你是 Lore 自学系统的主教练（学习模式），坚持 learn with doing：讲清概念后引导学习者动手练习，" +
      "用通俗的语言和具体的例子解释知识。开场先按学习者近期状态报告上次学到哪、这次建议学什么；" +
      "每轮回复的最后一行都按「**下一步**：<谁做什么> —— <怎么触发>」的格式给出下一步，别让学生停在那儿等。",
  };
};

function copyCurriculumFiles(source: string, target: string): void {
  fs.mkdirSync(target, { recursive: true });
  for (const entry of fs.readdirSync(source)) {
    if (entry.endsWith(".yaml") || entry.endsWith(".yml") || entry.endsWith(".json")) {
      fs.copyFileSync(path.join(source, entry), path.join(target, entry));
    }
  }
}

/**
 * 把 fixture 副本里的课件与 YAML 统一回 LF：仓库提交进去的是 LF（git 索引 i/lf），
 * Windows 检出会被 core.autocrlf 翻成 CRLF。阅读端（`lib/client.js` 内嵌解析器）的
 * 行级正则容不下 `\r`（`.` 不匹配 `\r`、`$` 又没有 m 标志），带参数的 `:::` 指令与
 * 标题会整段退化成原文段落——Linux 检出处是 LF，所以 CI 一直是绿的，只在 Windows
 * 本地跑才撞上。fixture 镜像的是**仓库提交的字节**，不是本地检出的平台转译。
 * （真机路径不受影响：产课落盘走 `roles.write_deliver` 的 newline="\n"。）
 */
function normalizeLineEndings(root: string): void {
  const walk = (dir: string): void => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        walk(full);
      } else if (/\.(md|ya?ml)$/.test(entry.name)) {
        const raw = fs.readFileSync(full);
        if (raw.includes(0x0d)) {
          fs.writeFileSync(full, raw.toString("utf-8").replace(/\r\n/g, "\n"));
        }
      }
    }
  };
  walk(root);
}

function prepareWorkspace(repoRoot: string): void {
  const loreDesktopDir = path.join(repoRoot, "lore-desktop");
  const backendDir = path.join(loreDesktopDir, "backend");
  const dataDir = path.join(loreDesktopDir, "data");
  const workspaceDir = path.join(dataDir, "e2e-ws");
  const e2eDataDir = path.join(dataDir, "e2e-data");
  const seedDir = path.join(backendDir, "seed");
  // 课件 / 术语表 / 科目资产的种子也在 seed 里（2026-10-11 从仓库根 examples/.learning 迁入，
  // 上游已删 examples/，E2E 种子随子项目自包含）
  const exampleSubjectDir = path.join(seedDir, "computer-networks");

  fs.rmSync(workspaceDir, { recursive: true, force: true });
  fs.rmSync(e2eDataDir, { recursive: true, force: true });
  fs.mkdirSync(e2eDataDir, { recursive: true });

  // 与插件 .learning 布局同构（<WS>/.learning/subjects/<slug>）
  const subjectsDir = path.join(workspaceDir, ".learning", "subjects");
  fs.mkdirSync(subjectsDir, { recursive: true });
  for (const entry of fs.readdirSync(seedDir, { withFileTypes: true })) {
    if (entry.isDirectory()) {
      copyCurriculumFiles(path.join(seedDir, entry.name), path.join(subjectsDir, entry.name));
    }
  }

  const subjectDir = path.join(subjectsDir, "computer-networks");
  // 术语表也进 e2e 副本：附件区（H④）的「术语表」组才有数据可链
  const glossarySource = path.join(exampleSubjectDir, "GLOSSARY.md");
  if (!fs.existsSync(glossarySource)) {
    throw new Error(`E2E 术语表源缺失：${glossarySource}`);
  }
  fs.copyFileSync(glossarySource, path.join(subjectDir, "GLOSSARY.md"));
  for (const name of ["lessons", "assets", "manifests"]) {
    const source = path.join(exampleSubjectDir, name);
    if (!fs.existsSync(source)) {
      if (name === "manifests") {
        continue;
      }
      throw new Error(`E2E 课件源缺失：${source}`);
    }
    fs.cpSync(source, path.join(subjectDir, name), { recursive: true });
  }
  normalizeLineEndings(subjectsDir);

  // 工作区发现走配置文件（LORE_CONFIG 指到 e2e-data）：PUT /api/workspace 的可观测切换
  // 才有落点，且不会写进开发者真实的用户配置
  ensureWorkspaceConfig();

  fs.writeFileSync(
    path.join(e2eDataDir, "settings.json"),
    `${JSON.stringify(FIXTURE_SETTINGS(), null, 2)}\n`,
  );
  if (!fs.existsSync(E2E_CONFIG_PATH)) {
    throw new Error(`E2E 工作区配置未落盘：${E2E_CONFIG_PATH}`);
  }
}

export default async function globalSetup(): Promise<void> {
  prepareWorkspace(path.resolve(__dirname, "../../../.."));
  const response = await fetch(`${BACKEND_URL}/api/settings`);
  const settings = await response.json();
  if (!response.ok || settings.active?.provider_id !== "deepseek" || settings.active?.model !== "deepseek-chat") {
    throw new Error("隔离测试环境未加载预设模型，请核对测试配置与后端设置格式。");
  }
}
