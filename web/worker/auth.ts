import { createMiddleware } from "hono/factory";

export type WorkerEnv = Env & {
  readonly WEB_INGEST_TOKEN?: string;
};

export async function verifyBearerToken(
  provided: string,
  expected: string,
): Promise<boolean> {
  const encoder = new TextEncoder();
  const [providedHash, expectedHash] = await Promise.all([
    crypto.subtle.digest("SHA-256", encoder.encode(provided)),
    crypto.subtle.digest("SHA-256", encoder.encode(expected)),
  ]);
  return crypto.subtle.timingSafeEqual(providedHash, expectedHash);
}

export const requireBearerAuth = createMiddleware<{ Bindings: WorkerEnv }>(
  async (c, next) => {
    const expectedToken = c.env.WEB_INGEST_TOKEN?.trim() ?? "";
    if (!expectedToken) {
      return c.json(
        { error: "Server ingest token is not configured" },
        503,
      );
    }

    const authHeader = c.req.header("Authorization")?.trim() ?? "";
    const match = /^Bearer\s+(\S+)$/i.exec(authHeader);
    if (!match) {
      return c.json(
        { error: "Unauthorized" },
        401,
        { "WWW-Authenticate": "Bearer" },
      );
    }

    const valid = await verifyBearerToken(match[1], expectedToken);
    if (!valid) {
      return c.json(
        { error: "Unauthorized" },
        401,
        { "WWW-Authenticate": "Bearer" },
      );
    }

    await next();
  },
);
