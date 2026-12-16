"use client";

import {createContext, useContext, useEffect, useState, type ReactNode} from "react";

type Theme = "light" | "dark";
type ThemeMode = Theme | "system";
type Palette = "blue" | "green";
const themeKey = "studymate-theme";
const paletteKey = "studymate-palette";

function readPreference(key: string) {
  try { return localStorage.getItem(key); } catch { return null; }
}

function writePreference(key: string, value: string) {
  try { localStorage.setItem(key, value); } catch { /* Apply for this window. */ }
}

const ThemeContext = createContext<{
  mode: ThemeMode; theme: Theme; palette: Palette;
  applyMode: (mode: ThemeMode) => void; applyPalette: (palette: Palette) => void;
}>({mode: "system", theme: "light", palette: "blue", applyMode: () => {}, applyPalette: () => {}});

export const useTheme = () => useContext(ThemeContext);

export function ThemeProvider({children}: {children: ReactNode}) {
  const [preferences, setPreferences] = useState<{mode: ThemeMode; palette: Palette}>();
  const [theme, setTheme] = useState<Theme>("light");

  useEffect(() => {
    const stored = readPreference(themeKey);
    setPreferences({
      mode: stored === "dark" || stored === "light" ? stored : "system",
      palette: readPreference(paletteKey) === "green" ? "green" : "blue",
    });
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

  function applyMode(next: ThemeMode) {
    writePreference(themeKey, next);
    setPreferences(current => ({mode: next, palette: current?.palette ?? "blue"}));
  }
  function applyPalette(next: Palette) {
    writePreference(paletteKey, next);
    setPreferences(current => ({mode: current?.mode ?? "system", palette: next}));
  }

  return <ThemeContext.Provider value={{mode: mode ?? "system", theme, palette: palette ?? "blue", applyMode, applyPalette}}>
    {children}
  </ThemeContext.Provider>;
}
