import { useRef } from "react";

// Share hint usage between the reader and answer sheet in this tab. Never store answers here.
export function usePracticeHelp(slug: string, node: string, workspace: string | null | undefined,
  version: string | undefined, question: string) {
  const key = JSON.stringify(["lore-practice-help", workspace ?? null, slug, node, version, question]);
  const opened = useRef("");
  function markHelp() {
    opened.current = key;
    if (version) {
      try { sessionStorage.setItem(key, "1"); } catch { /* In-memory fallback. */ }
    }
  }
  function usedHelp() {
    if (opened.current === key) return true;
    try { return !!version && sessionStorage.getItem(key) === "1"; } catch { return false; }
  }
  return {markHelp, usedHelp};
}
