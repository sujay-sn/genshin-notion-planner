import { DEFAULT_SETTINGS, type ExtensionSettings, originPattern } from "./settings.ts";

function field(id: string): HTMLInputElement {
  return document.getElementById(id) as HTMLInputElement;
}

function say(text: string, bad = false): void {
  const status = document.getElementById("status");
  if (!status) return;
  status.textContent = text;
  status.className = bad ? "bad" : "ok";
}

async function fill(): Promise<void> {
  const stored = await chrome.storage.local.get("settings");
  const settings: ExtensionSettings = { ...DEFAULT_SETTINGS, ...(stored.settings as Partial<ExtensionSettings>) };
  field("workerUrl").value = settings.workerUrl;
  field("syncToken").value = settings.syncToken;
  field("channelId").value = settings.channelId;
  field("minVersion").value = settings.minVersion;
  field("accessClientId").value = settings.accessClientId;
  field("accessClientSecret").value = settings.accessClientSecret;
}

async function save(event: Event): Promise<void> {
  event.preventDefault();
  const workerUrl = field("workerUrl").value.trim().replace(/\/+$/, "");
  const pattern = originPattern(workerUrl);
  if (!pattern) {
    say("The Worker address must start with http:// or https://.", true);
    return;
  }
  const minVersion = field("minVersion").value.trim() || DEFAULT_SETTINGS.minVersion;
  if (!/^\d+\.\d+$/.test(minVersion)) {
    say("The oldest version looks like 7.0.", true);
    return;
  }
  const accessClientId = field("accessClientId").value.trim();
  const accessClientSecret = field("accessClientSecret").value.trim();
  if (Boolean(accessClientId) !== Boolean(accessClientSecret)) {
    say("The Access client ID and secret go together: fill in both or neither.", true);
    return;
  }
  // Ask for the Worker's origin only, and only now: the extension can't reach anything else.
  const granted = await chrome.permissions.request({ origins: [pattern] });
  if (!granted) {
    say("Without permission for that address the extension can't send syncs.", true);
    return;
  }
  const settings: ExtensionSettings = {
    workerUrl,
    syncToken: field("syncToken").value.trim(),
    channelId: field("channelId").value.trim() || DEFAULT_SETTINGS.channelId,
    minVersion,
    accessClientId,
    accessClientSecret,
  };
  await chrome.storage.local.set({ settings });
  say("Saved. Open a KyoStinV region playlist on YouTube to sync it.");
}

document.getElementById("form")?.addEventListener("submit", (event) => void save(event));
void fill();
