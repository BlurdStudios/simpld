// POST /api/auth/login  { site_id, password } (clients) | { email, password } (admins)
// POST /api/auth/logout -> clears session + cookie.
// POST /api/auth/password { current_password, new_password } (signed-in clients)
// GET  /api/auth/me     -> current session user (401 when logged out).
//
// The vendor admin provisions the initial password.

import type { AccountsStore } from "../../lib/db";
import { toPublic } from "../../lib/db";
import { verifyPassword } from "../../lib/password";
import { sessionTokenFrom } from "../../lib/auth";
import { getSessionUser, json, loginResponse, logoutResponse, toSessionUser } from "../../lib/portal";

/** Generic login failure: never reveals which identifier exists. */
function invalidLogin(): Response {
  return json({ error: "invalid details" }, 401);
}

export async function handleLogin(req: Request, accounts: AccountsStore): Promise<Response> {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return json({ error: "invalid json" }, 400);
  }
  const b = body as Record<string, unknown>;
  const email = typeof b.email === "string" ? b.email : "";
  const siteId = typeof b.site_id === "string" ? b.site_id : "";
  const password = typeof b.password === "string" ? b.password : "";
  if (!password || (!email && !siteId)) return json({ error: "site_id or email and password required" }, 400);
  const user = siteId
    ? await accounts.findUserBySiteId(siteId)
    : await accounts.findUserByEmail(email);
  if (!user || user.disabled === 1) return invalidLogin();
  if (!(await verifyPassword(password, user.pass_hash))) return invalidLogin();
  const { token } = await accounts.createSession(user.id);
  return loginResponse(toPublic(user), token);
}

export async function handleLogout(req: Request, accounts: AccountsStore): Promise<Response> {
  const token = sessionTokenFrom(req);
  if (token) await accounts.deleteSession(token);
  return logoutResponse();
}

export async function handleMe(req: Request, accounts: AccountsStore): Promise<Response> {
  const user = await getSessionUser(req, accounts);
  if (!user) return json({ error: "login required" }, 401);
  return json({ ok: true, user: toSessionUser(user) });
}

export async function handleChangePassword(req: Request, accounts: AccountsStore): Promise<Response> {
  const session = await getSessionUser(req, accounts);
  if (!session) return json({ error: "Please sign in again." }, 401);
  if (session.role !== "client") return json({ error: "Client account required." }, 403);

  let body: { current_password?: unknown; new_password?: unknown } | null;
  try {
    body = await req.json();
  } catch {
    return json({ error: "Invalid request." }, 400);
  }
  const current = body?.current_password;
  const next = body?.new_password;
  if (typeof current !== "string" || !current) {
    return json({ error: "Enter your current password." }, 400);
  }
  if (typeof next !== "string" || next.length < 8) {
    return json({ error: "Use at least 8 characters for your new password." }, 400);
  }
  if (current === next) return json({ error: "Choose a different password." }, 400);

  const user = await accounts.findUserById(session.id);
  if (!user || user.disabled || user.role !== "client") {
    return json({ error: "Please sign in again." }, 401);
  }
  const previousHash = user.pass_hash;
  if (!(await verifyPassword(current, previousHash))) {
    return json({ error: "Current password is incorrect." }, 400);
  }
  if (!(await accounts.changeClientPassword(user.id, previousHash, next))) {
    return json({ error: "Your account changed. Please try again." }, 409);
  }
  return json({ ok: true });
}
