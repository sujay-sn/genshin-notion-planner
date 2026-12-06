export const SNAPSHOT_LATEST_KEY = "snapshots/latest.json";
export const META_LATEST_KEY = "meta/latest.json";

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
