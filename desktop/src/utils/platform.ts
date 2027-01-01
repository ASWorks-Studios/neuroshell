const ua = typeof navigator !== "undefined" ? navigator.userAgent : "";
const plat = typeof navigator !== "undefined" ? navigator.platform : "";

export const IS_MAC: boolean = /Mac|iPhone|iPad|iPod/i.test(plat || ua);
export const IS_WINDOWS: boolean = /Win/i.test(plat || ua);
export const IS_LINUX: boolean = !IS_MAC && !IS_WINDOWS;

export function isPrimaryMod(e: KeyboardEvent): boolean {
  return IS_MAC ? e.metaKey && !e.ctrlKey : e.ctrlKey && !e.metaKey;
}

export function fmtShortcut(spec: string): string {
  if (!IS_MAC) return spec;
  return spec
    .replace(/Ctrl\+Shift\+/g, "⇧⌘")
    .replace(/Ctrl\+/g, "⌘")
    .replace(/Alt\+Shift\+/g, "⇧⌥")
    .replace(/Alt\+/g, "⌥");
}
