import { invoke } from "@tauri-apps/api/core";

/**
 * Read plain text from the OS clipboard natively via Tauri (avoiding Chromium/WebView2
 * clipboard permission prompts and stalls), falling back to navigator.clipboard when needed.
 */
export async function readClipboardText(): Promise<string> {
  try {
    return await invoke<string>("read_clipboard");
  } catch {
    if (navigator.clipboard?.readText) {
      return await navigator.clipboard.readText();
    }
    throw new Error("Clipboard read unavailable");
  }
}

/**
 * Write plain text to the OS clipboard natively via Tauri, falling back to navigator.clipboard.
 */
export async function writeClipboardText(text: string): Promise<void> {
  try {
    await invoke("write_clipboard", { text });
    return;
  } catch {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return;
    }
    throw new Error("Clipboard write unavailable");
  }
}
