# simpld-dashboard

Vendor-hosted **viewer + self-serve portal** for Simpld sites (Plan 009 Phase 3
slice, portal in v2). Separate app — not part of `factory/`. Outbound-push only:
the factory POSTs cached payloads here; this app never calls into the factory.
No inbound factory ports, no live DB queries from the web.

Stack: TanStack Router (file-based routes in `src/routes/`) + React + Vite,
shadcn-style UI (`src/components/ui/`), Cloudflare Workers (`wrangler.toml`)
with D1 (accounts/keys/licences/reporters), R2 (installers), KV (snapshots).

## Run

```bash
cd dashboard
npm install
npm run dev        # SPA on http://localhost:5173 (mock data fallback, no backend needed)
npm run dev:worker # full stack incl. API (needs wrangler login + D1/KV/R2 ids)
npm run build      # tsc + vite build -> ./dist
npm run smoke      # node --test suite: login, RBAC, licence issuance, sync, releases
npm run deploy     # wrangler deploy (set D1/KV/R2 ids + secrets first)
```

## Configure

1. `wrangler.toml`: fill `PUSHES.id` / `preview_id`, `DB.database_id`, R2 bucket.
   Full runbook (migrations, secrets, first admin, deploy): **`DEPLOY.md`**.
2. Secrets (never commit):
   ```bash
   wrangler secret put LICENSE_PRIVKEY_B64  # base64 raw 32B Ed25519 vendor key
   openssl rand -hex 32 | wrangler secret put PUSH_TOKEN_SECRET
   wrangler secret put ADMIN_SEED_TOKEN     # long random string, one-time bootstrap
   wrangler secret put SITE_KEYS            # legacy fallback map (prefer api_keys table)
   ```
   Without bindings, dev falls back to in-memory + `dev-key` → `demo-site`.
   Copy `.dev.vars.example` → `.dev.vars` for local `wrangler dev` secrets.
3. Seed the first vendor admin (one time):
   ```bash
   curl -X POST http://127.0.0.1:8787/api/admin/seed \
     -H 'Content-Type: application/json' \
     -d '{"token":"<ADMIN_SEED_TOKEN>","email":"admin@example.com","password":"<long-random>"}'
   ```
   Further accounts are vendor-provisioned in the Admin panel (no self-signup).
4. Install a portal-issued licence on the factory PC. Sync now exchanges the
   licence for a site-bound push token and uses it to send reports and orders.
   Existing factories can continue to use a legacy site key.

## Routes

- `/` — public landing page.
- `/s` — site picker.
- `/s/<site_id>` — read-only viewer: yesterday + today production, orders
  loaded/target, stock counts. A portal session grants access to the client’s
  site or to any site for a vendor admin.
- `/s/<site_id>/login` — customer login with Site ID and password.
- `/admin/login` — vendor sign-in.
- `/admin/license` — issue a signed `.lic` for a Machine ID; download the file or copy
  the key text (same bytes — paste or import on the packager).
- `/admin/downloads` and `/s/<site_id>/downloads` — installer lists with SHA-256.
- `/admin/manage` — vendor administration for users, API keys, sites, existing
  licences, and release uploads. `/admin` redirects here.
- `/admin/overview` — vendor overview.
- `POST /api/auth/push-token` exchanges a signed licence for a factory token
  valid for up to one hour. The exchange returns 503 when the signing secret
  or D1 binding is missing.
- `POST /api/push-day`, `POST /api/push-orders`, `POST /api/licence-heartbeat`
  and `POST /api/trial-request` accept the factory token or a legacy site key.

## Contract

See `SYNC_CONTRACT.md` (mirrored at repo root). v2: accounts, activate/issue,
releases, reporter extension. Licence format is frozen and mirrors
`factory/license.py` exactly (sorted-keys compact JSON, base64-std Ed25519).
