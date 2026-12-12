export const SNAPSHOT_LATEST_KEY = "snapshots/latest.json";
export const META_LATEST_KEY = "meta/latest.json";
export const GUIDES_LATEST_KEY = "guides/latest.json";

/** A dated copy of each guides.json upload, e.g. guides/2026-12-12/2026-12-12T03-04-05Z.json. */
export function buildGuidesR2Key(uploadedAt: string): string {
  return `guides/${uploadedAt.slice(0, 10)}/${uploadedAt.replace(/\.\d+Z$/, "Z").replace(/:/g, "-")}.json`;
}

export function buildSnapshotR2Key(
  serverDay: string,
  snapshotId: string,
): string {
  return `snapshots/${serverDay}/${snapshotId}.json`;
}

export async function putJsonObject(
  bucket: R2Bucket,
  key: string,
  jsonText: string,
): Promise<void> {
  await bucket.put(key, jsonText, {
    httpMetadata: {
      contentType: "application/json",
    },
  });
}

export async function getJsonObject<T>(
  bucket: R2Bucket,
  key: string,
): Promise<T | null> {
  const object = await bucket.get(key);
  if (object === null) {
    return null;
  }
  return (await object.json()) as T;
}
