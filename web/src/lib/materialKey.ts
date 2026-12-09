/*
 * The stable key for a material, matching gplanner's planner/snapshot.py `material_key`:
 * "item:<HoYo item ID>", or "name:<trimmed lowercase name>" when there's no ID.
 * Pickup ticks and collection times are keyed by it, so it must not change between runs.
 */

const MAX_NAME_KEY_LENGTH = 128;
const ITEM_KEY_RE = /^item:[1-9]\d{0,11}$/;
// Two copies: a global regex keeps lastIndex between .test() calls, so tests use their own.
const CONTROL_OR_FORMAT_ALL = /\p{C}/gu;
const HAS_CONTROL_OR_FORMAT = /\p{C}/u;

export function materialKey(itemId: number | null | undefined, name: string): string {
  if (typeof itemId === "number" && Number.isInteger(itemId) && itemId > 0) {
    return `item:${itemId}`;
  }
  const cleaned = name.split(/\s+/).filter(Boolean).join(" ").toLowerCase().replace(CONTROL_OR_FORMAT_ALL, "");
  return `name:${cleaned.slice(0, MAX_NAME_KEY_LENGTH).trim() || "unknown"}`;
}

export function isValidMaterialKey(key: unknown): key is string {
  if (typeof key !== "string") return false;
  if (ITEM_KEY_RE.test(key)) return true;
  if (!key.startsWith("name:")) return false;
  const name = key.slice(5);
  return (
    name.length > 0 &&
    name.length <= MAX_NAME_KEY_LENGTH &&
    name === name.trim().toLowerCase() &&
    !HAS_CONTROL_OR_FORMAT.test(name)
  );
}

/** The key a snapshot gave, or the one derived from its item ID and name (older snapshots). */
export function itemKeyOf(item: { item_key?: string | null; item_id: number | null; name: string }): string {
  return isValidMaterialKey(item.item_key) ? item.item_key : materialKey(item.item_id, item.name);
}
