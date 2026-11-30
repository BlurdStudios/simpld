// Worker entry: API + viewer data endpoint + static SPA.
// Outbound-only design: the Worker NEVER calls into the factory. The factory
// POSTs cached payloads here; viewers only read what was pushed.
//
// Routes (see SYNC_CONTRACT.md v2):
//   POST /api/auth/push-token (exchange a signed licence for a site-bound token)
//   POST /api/push-day, POST /api/push-orders (factory, token or legacy site key)
//   GET  /api/s/:siteId          (viewer data; portal session only —
//        clients see their own site, admins any site; no ?key=/viewer keys)
//   POST /api/auth/login|logout, GET /api/auth/me
//   POST /api/admin/seed         (one-time bootstrap, token-gated)
//   /api/admin/users|keys|sites  (vendor_admin only)
//   POST /api/licenses/issue, GET /api/licenses (session; clients own site)
//   GET  /api/releases, GET /api/releases/file/:name (session)
//   POST /api/admin/releases     (vendor_admin only, multipart upload to R2)
//   GET  /s/:siteId, GET /       (SPA pages — served from ./dist assets)

import { accountsForEnv, initSchema, type AccountsStore, type D1Like } from "./lib/db";
import { OfferStore } from "./lib/offers";
import { handleDecideTrialRequest, handleHeartbeat, handleListTrialRequests, handleTrialRequest } from "./routes/api/licence-heartbeat";
import { canAccessSite } from "./lib/auth";
import { compositeKeyStore, getSessionUser, json, needAdmin, needAuth } from "./lib/portal";
import { reportersForEnv, storeForEnv } from "./lib/store";
import { handlePushDay } from "./routes/api/push-day";
import { handlePushToken } from "./routes/api/push-token";
import { handlePushOrders } from "./routes/api/push-orders";
import { handleChangePassword, handleLogin, handleLogout, handleMe } from "./routes/api/auth";
import { handleSeed } from "./routes/api/admin-seed";
import { handleAdminOverview } from "./routes/api/admin-overview";
import { handleAdminUsers } from "./routes/api/admin-users";
import { handleAdminKeys } from "./routes/api/admin-keys";
import { handleAdminSites } from "./routes/api/admin-sites";
import { handleIssueLicence, handleListLicences, handleRenewLicence } from "./routes/api/licenses";
import { handleListSiteLicences } from "./routes/api/site-licences";
import {
  handleDownloadRelease,
  handleListReleases,
  handleUploadRelease,
  serviceTokenState,
  type R2Like,
} from "./routes/api/releases";

type Env = Record<string, string | undefined> & {
  PUSHES?: unknown;
  DB?: unknown;
  RELEASES?: unknown;
  ASSETS?: { fetch(r: Request): Promise<Response> };
};

function r2ForEnv(env: Env): R2Like | null {
  const b = env.RELEASES as {
    get(k: string): Promise<{ arrayBuffer(): Promise<ArrayBuffer> } | null>;
    put(k: string, v: ArrayBuffer | Uint8Array): Promise<unknown>;
  } | null;
  if (!b || typeof b.get !== "function" || typeof b.put !== "function") return null;
  return {
    async get(key) {
      const o = await b.get(key);
      if (!o) return null;
      const buf = await o.arrayBuffer();
      return { body: new Uint8Array(buf), size: buf.byteLength };
    },
    async put(key, data) {
      await b.put(key, data instanceof Uint8Array ? data.buffer as ArrayBuffer : data);
    },
  };
}

let schemaReady: string | null = null;

async function ensureSchema(env: Env, accounts: AccountsStore): Promise<void> {
  const db = env.DB as D1Like | undefined;
  if (!db || typeof db.exec !== "function") return;
  if (schemaReady === "ok") return;
  try {
    await initSchema(db);
    schemaReady = "ok";
  } catch {
    // Migrations are authoritative (DEPLOY.md); this is best-effort for
    // the bootstrap path. A missing table surfaces as a 500 with the cause.
  }
  void accounts;
}

export default {
  async fetch(req: Request, env: Env): Promise<Response> {
    const url = new URL(req.url);
    const path = url.pathname;
    const accounts = accountsForEnv(env as Record<string, unknown>);
    const keys = compositeKeyStore(env, accounts);

    const tokenSecret = env.DB ? env.PUSH_TOKEN_SECRET?.trim() ?? "" : "";
    const factoryAuth = { keys, accounts, tokenSecret };
    if (req.method === "POST" && path === "/api/auth/push-token") {
      await ensureSchema(env, accounts);
      return handlePushToken(req, accounts, tokenSecret, env.SIMPLD_LICENSE_PUBKEY?.trim() || undefined);
    }

    if (req.method === "POST" && path === "/api/push-day") {
      const store = storeForEnv(env as Record<string, unknown>);
      const reporters = reportersForEnv(env as Record<string, unknown>, accounts);
      await ensureSchema(env, accounts);
      return handlePushDay(req, { ...factoryAuth, store, reporters });
    }
    if (req.method === "POST" && path === "/api/push-orders") {
      const store = storeForEnv(env as Record<string, unknown>);
      const reporters = reportersForEnv(env as Record<string, unknown>, accounts);
      await ensureSchema(env, accounts);
      return handlePushOrders(req, { ...factoryAuth, store, reporters });
    }

    if (req.method === "POST" && (path === "/api/licence-heartbeat" || path === "/api/trial-request")) {
      await ensureSchema(env, accounts);
      const d1 = (env as unknown as { DB?: D1Like }).DB;
      const offers = d1 ? new OfferStore(d1) : null;
      if (path === "/api/licence-heartbeat") return handleHeartbeat(req, { ...factoryAuth, offers });
      return handleTrialRequest(req, { ...factoryAuth, offers });
    }

    if (req.method === "POST" && path === "/api/auth/login") {
      await ensureSchema(env, accounts);
      return handleLogin(req, accounts);
    }
    if (req.method === "POST" && path === "/api/auth/logout") return handleLogout(req, accounts);
    if (req.method === "POST" && path === "/api/auth/password") return handleChangePassword(req, accounts);
    if (req.method === "GET" && path === "/api/auth/me") return handleMe(req, accounts);
    if (req.method === "POST" && path === "/api/admin/seed") return handleSeed(req, env, accounts);

    const viewer = /^\/api\/s\/([^/]+)$/.exec(path);
    if (req.method === "GET" && viewer) {
      const siteId = decodeURIComponent(viewer[1]);
      const store = storeForEnv(env as Record<string, unknown>);
      // Session only. Viewer keys (?key= / Authorization header) are removed:
      // every viewer call needs a logged-in session allowed to see the site.
      // The factory push endpoints (/api/push-day, /api/push-orders) keep
      // their API-key auth — unchanged.
      const me = await getSessionUser(req, accounts);
      if (!me) return needAuth();
      if (!canAccessSite({ id: me.id, email: me.email, role: me.role, site_id: me.site_id }, siteId)) {
        return json({ error: "clients may only view their own site" }, 403);
      }
      const snap = await store.loadSite(siteId);
      if (!snap) return json({ error: "no data pushed yet" }, 404);
      return json(snap);
    }

    // ---- session-authenticated portal API ----
    if (path === "/api/licenses/issue" && req.method === "POST") {
      const me = await getSessionUser(req, accounts);
      if (!me) return needAuth();
      await ensureSchema(env, accounts);
      return handleIssueLicence(req, env, accounts, me);
    }
    if (path === "/api/licenses" && req.method === "GET") {
      const me = await getSessionUser(req, accounts);
      if (!me) return needAuth();
      return handleListLicences(accounts, me);
    }
    if (path === "/api/licenses/renew" && req.method === "POST") {
      const me = await getSessionUser(req, accounts);
      if (!me) return needAuth();
      await ensureSchema(env, accounts);
      return handleRenewLicence(req, env, accounts, me);
    }
    if (path === "/api/trial-requests" && req.method === "GET") {
      const me = await getSessionUser(req, accounts);
      if (!me) return needAuth();
      await ensureSchema(env, accounts);
      const d1 = (env as unknown as { DB?: D1Like }).DB;
      return handleListTrialRequests(d1 ? new OfferStore(d1) : null, me);
    }
    if (path === "/api/trial-requests/decide" && req.method === "POST") {
      const me = await getSessionUser(req, accounts);
      if (!me) return needAuth();
      await ensureSchema(env, accounts);
      const d1 = (env as unknown as { DB?: D1Like }).DB;
      return handleDecideTrialRequest(req, env as Record<string, string | undefined>,
        { accounts, offers: d1 ? new OfferStore(d1) : null }, me);
    }
    if (path === "/api/admin/site-licences" && req.method === "GET") {
      const me = await getSessionUser(req, accounts);
      if (!me) return needAuth();
      if (me.role !== "vendor_admin") return needAdmin();
      await ensureSchema(env, accounts);
      return handleListSiteLicences(accounts);
    }
    if (path === "/api/releases" && req.method === "GET") {
      const me = await getSessionUser(req, accounts);
      if (!me) return needAuth();
      return handleListReleases(r2ForEnv(env));
    }
    const dl = /^\/api\/releases\/file\/([^/]+)$/.exec(path);
    if (req.method === "GET" && dl) {
      const me = await getSessionUser(req, accounts);
      if (!me) return needAuth();
      return handleDownloadRelease(r2ForEnv(env), decodeURIComponent(dl[1]));
    }

    // ---- vendor_admin API ----
    const admin = async (): Promise<null | Response> => {
      await ensureSchema(env, accounts);
      const me = await getSessionUser(req, accounts);
      if (!me) return needAuth();
      if (me.role !== "vendor_admin") return needAdmin();
      return null;
    };
    if (path === "/api/admin/overview" && req.method === "GET") {
      const denied = await admin();
      if (denied) return denied;
      return handleAdminOverview(accounts);
    }
    if (path === "/api/admin/users" || path.startsWith("/api/admin/users/")) {
      const denied = await admin();
      if (denied) return denied;
      return handleAdminUsers(req, accounts, path.slice("/api/admin/users".length));
    }
    if (path === "/api/admin/keys" || path.startsWith("/api/admin/keys/")) {
      const denied = await admin();
      if (denied) return denied;
      return handleAdminKeys(req, accounts, path.slice("/api/admin/keys".length), url.searchParams);
    }
    if (path === "/api/admin/sites" || path.startsWith("/api/admin/sites/")) {
      const denied = await admin();
      if (denied) return denied;
      return handleAdminSites(req, accounts, path.slice("/api/admin/sites".length));
    }
    if (path === "/api/admin/releases" && req.method === "POST") {
      // CI service-token path: a valid RELEASES_UPLOAD_TOKEN bearer uploads
      // without a session; a wrong bearer is rejected; no bearer falls
      // through to the vendor_admin session check.
      const tok = await serviceTokenState(req, env);
      if (tok === false) return json({ error: "invalid release upload token" }, 403);
      if (tok !== true) {
        const denied = await admin();
        if (denied) return denied;
      }
      return handleUploadRelease(req, r2ForEnv(env));
    }

    // SPA static assets (landing + viewer + portal pages call the JSON API above).
    if (env.ASSETS) return env.ASSETS.fetch(req);
    return new Response("dashboard assets not built (run npm run build)", { status: 501 });
  },
};
