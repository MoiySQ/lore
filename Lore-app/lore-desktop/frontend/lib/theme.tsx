"use client";

import {createContext, useContext, useEffect, useState, type ReactNode} from "react";

type Theme = "light" | "dark";
type ThemeMode = Theme | "system";
type Palette = "blue" | "green";
type ReadingSize = "small" | "normal" | "large";
type ReadingWidth = "normal" | "wide";
type Density = "comfortable" | "compact";
type DisplayPreferences = {readingSize: ReadingSize; readingWidth: ReadingWidth; density: Density};
const displayDefaults: DisplayPreferences = {readingSize: "normal", readingWidth: "normal", density: "comfortable"};
const displayKey = "lore-display";
const themeKey = "lore-theme";
const paletteKey = "lore-palette";

function readPreference(key: string) {
  try { return localStorage.getItem(key); } catch { return null; }
}

function writePreference(key: string, value: string) {
  try { localStorage.setItem(key, value); } catch { /* Apply for this window. */ }
}

const ThemeContext = createContext<{
  mode: ThemeMode; theme: Theme; palette: Palette;
  applyMode: (mode: ThemeMode) => void; applyPalette: (palette: Palette) => void;
  display: DisplayPreferences; applyDisplay: (preferences: Partial<DisplayPreferences>) => void;
}>({mode: "system", theme: "light", palette: "blue", applyMode: () => {}, applyPalette: () => {},
  display: displayDefaults, applyDisplay: () => {}});

export const useTheme = () => useContext(ThemeContext);

export function ThemeProvider({children}: {children: ReactNode}) {
  const [preferences, setPreferences] = useState<{mode: ThemeMode; palette: Palette}>();
  const [theme, setTheme] = useState<Theme>("light");
  const [display, setDisplay] = useState<DisplayPreferences>(displayDefaults);

  useEffect(() => {
    const stored = readPreference(themeKey);
    setPreferences({
      mode: stored === "dark" || stored === "light" ? stored : "system",
      palette: readPreference(paletteKey) === "green" ? "green" : "blue",
    });
    try {
      const saved = JSON.parse(readPreference(displayKey) ?? "{}");
      setDisplay({
        readingSize: saved.readingSize === "small" || saved.readingSize === "large" ? saved.readingSize : "normal",
        readingWidth: saved.readingWidth === "wide" ? "wide" : "normal",
        density: saved.density === "compact" ? "compact" : "comfortable",
      });
    } catch { /* Use the default display. */ }
  }, []);

  const mode = preferences?.mode;
  const palette = preferences?.palette;
  useEffect(() => {
    if (!mode) return;
    const query = mode === "system" ? window.matchMedia?.("(prefers-color-scheme: dark)") : undefined;
    const update = () => {
      const actual = mode === "system" ? (query?.matches ? "dark" : "light") : mode;
      document.documentElement.dataset.theme = actual;
      setTheme(actual);
    };
    update();
    query?.addEventListener("change", update);
    return () => query?.removeEventListener("change", update);
  }, [mode]);

  useEffect(() => {
    if (palette) document.documentElement.dataset.palette = palette;
  }, [palette]);
  useEffect(() => {
    Object.assign(document.documentElement.dataset, display);
  }, [display]);

  function applyDisplay(next: Partial<DisplayPreferences>) {
    const updated = {...display, ...next};
    setDisplay(updated);
    writePreference(displayKey, JSON.stringify(updated));
  }

  function applyMode(next: ThemeMode) {
    writePreference(themeKey, next);
    setPreferences(current => ({mode: next, palette: current?.palette ?? "blue"}));
  }
  function applyPalette(next: Palette) {
    writePreference(paletteKey, next);
    setPreferences(current => ({mode: current?.mode ?? "system", palette: next}));
  }

  return <ThemeContext.Provider value={{mode: mode ?? "system", theme, palette: palette ?? "blue", applyMode, applyPalette, display, applyDisplay}}>
    {children}
  </ThemeContext.Provider>;
}
