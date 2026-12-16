import {useEffect, useRef} from "react";
import {api} from "./api";
import type {ReadingBookmark} from "./types";

function sections(scroll: HTMLElement) {
  return Array.from(scroll.querySelectorAll<HTMLElement>(".smb-sec-block[data-section]"));
}

function heading(section: HTMLElement) {
  return section.querySelector("h2")?.textContent?.trim().slice(0, 240) ?? "";
}

function top(scroll: HTMLElement, element: HTMLElement) {
  return scroll.scrollTop + element.getBoundingClientRect().top - scroll.getBoundingClientRect().top;
}

// The iframe stays mounted when the tools change, so the browser keeps its live
// scroll position. A bookmark restores that position after leaving or reloading.
export function useReadingBookmark(frame: HTMLIFrameElement | null, slug: string | null,
  node: string | null, version: string | null, anchor: string | null, onRestoreError: (message: string) => void) {
  const document = frame?.contentDocument;
  const initialAnchor = useRef(anchor);
  const scroll = document?.querySelector<HTMLElement>(".smb-center__body");
  useEffect(() => {
    if (!scroll || !slug || !node || !version) return;
    const controller = new AbortController();
    const keyAnchor = initialAnchor.current;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let pending: ReadingBookmark | undefined;
    let saving = false;
    let moved = false;
    let lastSaved: ReadingBookmark | undefined;

    async function flush() {
      clearTimeout(timer);
      if (!pending || saving) return;
      const bookmark = pending;
      pending = undefined;
      saving = true;
      try {
        await api.updateReadingPosition(slug!, node!, bookmark);
        lastSaved = bookmark;
      } catch {
        if (!controller.signal.aborted) pending ??= bookmark;
      } finally {
        saving = false;
        if (pending && pending !== bookmark) void flush();
      }
    }

    function changed() {
      moved = true;
      const blocks = sections(scroll!);
      const section = blocks.findLast(block => top(scroll!, block) <= scroll!.scrollTop + 8);
      const bookmark = {version: version!, heading: section ? heading(section) : "",
        section: section?.dataset.section ?? "",
        offset: section ? Math.min(1, Math.max(0, (scroll!.scrollTop - top(scroll!, section)) / Math.max(1, section.offsetHeight))) : 0};
      if (lastSaved?.section === bookmark.section && lastSaved.offset === bookmark.offset && !saving) {
        pending = undefined;
        clearTimeout(timer);
        return;
      }
      pending = bookmark;
      clearTimeout(timer);
      timer = setTimeout(() => void flush(), 500);
    }

    function restore(bookmark: ReadingBookmark | null) {
      if (controller.signal.aborted || moved || !bookmark) return;
      const blocks = sections(scroll!);
      const exact = bookmark.version === version && blocks.find(block => block.dataset.section === bookmark.section
        && heading(block) === bookmark.heading);
      const relocated = bookmark.heading && blocks.find(block => heading(block) === bookmark.heading);
      const section = exact || relocated;
      if (section) scroll!.scrollTop = top(scroll!, section) + (exact ? bookmark.offset * section.offsetHeight : 0);
      else if (bookmark.heading || bookmark.section) onRestoreError("课件已更新，已从本课开头打开。");
    }

    const marker = keyAnchor && Array.from(scroll.querySelectorAll<HTMLElement>("[data-practice-anchor]"))
      .find(item => item.dataset.practiceAnchor === keyAnchor);
    if (!marker) void api.getReadingPosition(slug, node, controller.signal).then(restore).catch(() => undefined);
    scroll.addEventListener("scroll", changed, {passive: true});
    window.addEventListener("pagehide", flush);
    return () => {
      controller.abort();
      scroll.removeEventListener("scroll", changed);
      window.removeEventListener("pagehide", flush);
      void flush();
    };
  }, [scroll, slug, node, version, onRestoreError]);

  useEffect(() => {
    if (!scroll || !anchor) return;
    const marker = Array.from(scroll.querySelectorAll<HTMLElement>("[data-practice-anchor]"))
      .find(item => item.dataset.practiceAnchor === anchor);
    if (marker) scroll.scrollTop = top(scroll, marker);
  }, [scroll, anchor]);
}
