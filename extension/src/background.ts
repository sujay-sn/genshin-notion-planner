/**
 * Service worker. The only part that talks to the network: it sends syncs to your
 * Leyline Worker with the sync token. Requests go nowhere else.
 */
import { DEFAULT_SETTINGS, type ExtensionSettings, syncEndpoint, syncProblem, syncRequest } from "./settings.ts";

interface SyncMessage {
  type: "sync";
  body: unknown;
}

async function sync(body: unknown): Promise<{ ok: boolean; error?: string; count?: number }> {
  const stored = await chrome.storage.local.get("settings");
  const settings: ExtensionSettings = { ...DEFAULT_SETTINGS, ...(stored.settings as Partial<ExtensionSettings>) };
  const endpoint = syncEndpoint(settings.workerUrl);
  if (!endpoint || !settings.syncToken) {
    return { ok: false, error: "set the Worker address and sync token in the extension's options." };
  }
  try {
    const res = await fetch(endpoint, syncRequest(settings, body));
    const problem = syncProblem(res);
    if (problem) return { ok: false, error: problem };
    const reply = (await res.json()) as { count?: number };
    return { ok: true, count: reply.count };
  } catch {
    return { ok: false, error: "couldn't reach the Worker. Is it running?" };
  }
}

chrome.runtime.onMessage.addListener((message: SyncMessage, sender, reply) => {
  // Only our own content scripts on YouTube may ask for a sync.
  if (message?.type !== "sync" || sender.id !== chrome.runtime.id || !sender.url?.startsWith("https://www.youtube.com/")) {
    return false;
  }
  void sync(message.body).then(reply);
  return true; // reply comes later
});

chrome.runtime.onInstalled.addListener((details) => {
  if (details.reason === "install") void chrome.runtime.openOptionsPage();
});
