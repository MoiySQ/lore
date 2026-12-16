"use client";

import { memo } from "react";
import ReactMarkdown, { type Options } from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import "katex/dist/katex.min.css";

export default memo(function Markdown({ content, components, urlTransform }: {
  content: string; components?: Options["components"]; urlTransform?: Options["urlTransform"];
}) {
  return (
    <div className="md-body">
      <ReactMarkdown
        components={components}
        urlTransform={urlTransform}
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[rehypeKatex]}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
});
