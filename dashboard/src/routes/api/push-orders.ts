// POST /api/push-orders  { site_id, orders, stock_counts, inventory?, reporter?, stations? }
// Shared handler used by the Worker entry (and documented for factory/sync.py).
// Auth: factory token or legacy site key, bound to site_id.
// v2: optional `reporter` / `stations[]` persisted for the admin Sites view.

import { authorizeFactory, type FactoryAuthDeps } from "../../lib/portal";
import { extractReporter, extractSiteLicence, extractStations, validateOrdersPayload } from "../../lib/contract";
import type { PushStore, ReporterLog } from "../../lib/store";

export async function handlePushOrders(
  req: Request,
  deps: FactoryAuthDeps & { store: PushStore; reporters: ReporterLog }
): Promise<Response> {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ error: "invalid json" }, { status: 400 });
  }
  const b = body as Record<string, unknown> | null;
  if (typeof b?.site_id !== "string" || !b.site_id) {
    return Response.json({ error: "site_id required" }, { status: 400 });
  }
  const auth = await authorizeFactory(req, b.site_id, deps);
  if (!auth.ok) return Response.json({ error: auth.error }, { status: auth.status });
  if (!validateOrdersPayload(body)) {
    return Response.json({ error: "invalid orders, stock_counts or inventory shape (see SYNC_CONTRACT.md v3)" }, { status: 400 });
  }
  const at = new Date().toISOString();
  await deps.store.saveOrders(auth.site_id, body.orders, body.stock_counts, body.inventory, body.day_reports);
  await deps.reporters.touchPush(auth.site_id, at);
  const rep = extractReporter(body);
  if (rep) await deps.reporters.record(auth.site_id, { ...rep, seen_at: at });
  for (const s of extractStations(body)) {
    await deps.reporters.record(auth.site_id, { ...s, seen_at: at });
  }
  const lic = extractSiteLicence(body);
  if (lic && deps.accounts) {
    try {
      await deps.accounts.upsertSiteLicence({ site_id: auth.site_id, ...lic, updated_at: at });
    } catch {
      // Licence tracking must never fail a production push.
    }
  }
  return Response.json({
    ok: true,
    site_id: auth.site_id,
    orders: body.orders.length,
    ...(body.inventory === undefined ? {} : { inventory_saved: true }),
    ...(body.day_reports === undefined ? {} : { production_days_saved: body.day_reports.length }),
  });
}
