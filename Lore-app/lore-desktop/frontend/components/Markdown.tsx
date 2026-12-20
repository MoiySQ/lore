"use client";

import { memo } from "react";
import ReactMarkdown, { type Options } from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import "katex/dist/katex.min.css";

// Older questions sometimes put literal input between the prompt and the task
// without a fence. Markdown would merge rows and strip Python indentation.
export function questionMarkdown(source: string) {
  const text = source.replace(/\r\n?/g, "\n");
  if (/^ {0,3}(?:`{3,}|~{3,})/m.test(text)) return text;
  const intro = /[：:][ \t]*\n\n/.exec(text);
  if (!intro) return text;
  const start = intro.index + intro[0].length;
  const end = text.lastIndexOf("\n\n");
  const sample = text.slice(start, end < start ? undefined : end);
  if (!sample.trimEnd().includes("\n") || /^(?:\s*[-*+] |#{1,6} |[>|]|\d+\. )/m.test(sample)) return text;
  if (!/输入|样本|内容|数据|文件|代码|程序|日志|input|sample|code/i.test(text.slice(0, start))) return text;
  const content = end < start ? sample.replace(/\n$/, "") : sample;
  return text.slice(0, start) + "```text\n" + content + "\n```" + (end < start ? "" : text.slice(end));
}

export default memo(function Markdown({ content, components, urlTransform, remarkPlugins = [] }: {
  content: string; components?: Options["components"]; urlTransform?: Options["urlTransform"];
  remarkPlugins?: NonNullable<Options["remarkPlugins"]>;
}) {
  return (
    <div className="md-body">
      <ReactMarkdown
        components={components}
        urlTransform={urlTransform}
        remarkPlugins={[remarkGfm, remarkMath, ...remarkPlugins]}
        rehypePlugins={[rehypeKatex]}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
});
