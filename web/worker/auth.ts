import type { Context } from "hono";
import { createMiddleware } from "hono/factory";

export type WorkerEnv = Env & {
  readonly WEB_INGEST_TOKEN?: string;
  readonly META_R2_UPLOAD_TOKEN?: string;
  readonly META_TOKEN?: string;
  /** The Leyline extension's token for POST /api/guides/sync and the n8n guides read. */
  readonly GUIDES_SYNC_TOKEN?: string;
  /** "1" serves only the bundled demo snapshot and refuses every write. */
  readonly DEMO_ONLY?: string;
  /** Comma-separated hostnames that serve the demo, besides any `demo.` hostname. */
  readonly DEMO_HOSTS?: string;
  /** Access team, `https://<team>.cloudflareaccess.com` (or just the host). */
  readonly ACCESS_TEAM_DOMAIN?: string;
  /** The Access application's AUD tag. */
  readonly ACCESS_AUD?: string;
  /** JSON: service-token client ID -> route groups it may use, e.g. {"id.access": ["pc"]}. */
  readonly ACCESS_SERVICE_TOKENS?: string;
  /** "1" skips the Access check on loopback hostnames. Local `.dev.vars` only. */
  readonly ACCESS_DISABLED?: string;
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

async function checkBearerHeader(
  c: Context<{ Bindings: WorkerEnv }>,
  expectedToken: string,
): Promise<Response | null> {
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

  return null;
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

    const denied = await checkBearerHeader(c, expectedToken);
    if (denied) {
      return denied;
    }

    await next();
  },
);

export const requireMetaUploadAuth = createMiddleware<{ Bindings: WorkerEnv }>(
  async (c, next) => {
    const expectedToken =
      c.env.META_R2_UPLOAD_TOKEN?.trim() ||
      c.env.WEB_INGEST_TOKEN?.trim() ||
      "";
    if (!expectedToken) {
      return c.json(
        { error: "Server meta upload token is not configured" },
        503,
      );
    }

    const denied = await checkBearerHeader(c, expectedToken);
    if (denied) {
      return denied;
    }

    await next();
  },
);

export const requireGuidesSyncAuth = createMiddleware<{ Bindings: WorkerEnv }>(
  async (c, next) => {
    // Its own token: the extension lives in the browser, so it never holds the ingest token.
    const expectedToken = c.env.GUIDES_SYNC_TOKEN?.trim() ?? "";
    if (!expectedToken) {
      return c.json({ error: "Server guides sync token is not configured" }, 503);
    }
    const denied = await checkBearerHeader(c, expectedToken);
    if (denied) {
      return denied;
    }
    await next();
  },
);

export const optionalMetaReadAuth = createMiddleware<{ Bindings: WorkerEnv }>(
  async (c, next) => {
    const expectedToken = c.env.META_TOKEN?.trim() ?? "";
    if (!expectedToken) {
      await next();
      return;
    }

    const denied = await checkBearerHeader(c, expectedToken);
    if (denied) {
      return denied;
    }

    await next();
  },
);
