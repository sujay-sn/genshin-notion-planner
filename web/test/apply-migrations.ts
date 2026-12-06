import { applyD1Migrations, type D1Migration } from "cloudflare:test";
import { env } from "cloudflare:workers";
import { beforeAll } from "vitest";

interface TestMigrationEnv {
  DB: D1Database;
  TEST_MIGRATIONS?: D1Migration[];
}

export async function applyTestMigrations(): Promise<void> {
  const testEnv = env as unknown as TestMigrationEnv;
  if (testEnv.TEST_MIGRATIONS) {
    await applyD1Migrations(testEnv.DB, testEnv.TEST_MIGRATIONS);
  }
}

beforeAll(async () => {
  await applyTestMigrations();
});
