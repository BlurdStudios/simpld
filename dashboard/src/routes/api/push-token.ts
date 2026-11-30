import type { LicencePayload } from "../../lib/contract";
import type { AccountsStore } from "../../lib/db";
import { licenceStatus, LICENCE_GRACE_DAYS, LICENSE_PUBKEY_B64 } from "../../lib/license";
import { json } from "../../lib/portal";
import { issuePushToken } from "../../lib/push-token";

function isDay(value: unknown): value is string {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const time = Date.parse(value);
  return Number.isFinite(time) && new Date(time).toISOString().startsWith(value + "T");
}

export async function handlePushToken(
  req: Request, accounts: AccountsStore, secret: string, pubkeyB64 = LICENSE_PUBKEY_B64,
): Promise<Response> {
  if (!secret.trim()) return json({ error: "push token exchange unavailable" }, 503);
  let body: { site_id?: unknown; licence?: Partial<LicencePayload> } | null;
  try {
    body = await req.json();
  } catch {
    return json({ error: "invalid json" }, 400);
  }
  const siteId = body?.site_id;
  const lic = body?.licence;
  if (typeof siteId !== "string" || !siteId.trim() || !lic) {
    return json({ error: "site_id and licence required" }, 400);
  }
  if (lic.site_id !== siteId) return json({ error: "licence is not authorized for this site" }, 403);
  const now = Date.now();
  const today = new Date(now).toISOString().slice(0, 10);
  if (typeof lic.serial !== "string" || !lic.serial.trim() ||
      !isDay(lic.issued) || !isDay(lic.expires) || lic.issued > today || lic.issued > lic.expires) {
    return json({ error: "licence invalid" }, 401);
  }
  const { state } = await licenceStatus(lic as LicencePayload, { pubkeyB64, today });
  if (!["ok", "expiring", "grace"].includes(state)) {
    return json({ error: "licence invalid or expired" }, 401);
  }
  const [issued, revoked, frozen] = await Promise.all([
    accounts.licenceForSite(lic.serial, siteId), accounts.isLicenceRevoked(lic.serial), accounts.isSiteFrozen(siteId),
  ]);
  if (!issued || revoked) return json({ error: "licence not issued or revoked" }, 401);
  if (frozen) return json({ error: "site is frozen" }, 403);
  // The expiry date and every grace date remain usable through the end of that UTC day.
  const validUntil = Date.parse(lic.expires) / 1000 + (LICENCE_GRACE_DAYS + 1) * 86400;
  const token = await issuePushToken(siteId, lic.serial, secret, Math.floor(now / 1000), validUntil);
  return json({ ok: true, ...token }, 200, { "Cache-Control": "no-store" });
}
