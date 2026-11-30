export const TOKEN_TTL_SECONDS = 3600;

interface Claims {
  v: 1;
  site_id: string;
  serial: string;
  iat: number;
  exp: number;
}

const encoder = new TextEncoder();

function encode(bytes: Uint8Array): string {
  return btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

function decode(value: string): Uint8Array<ArrayBuffer> {
  return Uint8Array.from(atob(value.replaceAll("-", "+").replaceAll("_", "/")), (c) => c.charCodeAt(0));
}

function signingKey(secret: string): Promise<CryptoKey> {
  if (!secret.trim()) throw new Error("push token signing unavailable");
  return crypto.subtle.importKey("raw", encoder.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign", "verify"]);
}

export async function issuePushToken(
  siteId: string, serial: string, secret: string, now = Math.floor(Date.now() / 1000),
  validUntil = now + TOKEN_TTL_SECONDS,
): Promise<{ token: string; expires_at: string }> {
  const claims: Claims = { v: 1, site_id: siteId, serial, iat: now, exp: Math.min(validUntil, now + TOKEN_TTL_SECONDS) };
  const payload = encode(encoder.encode(JSON.stringify(claims)));
  const mac = await crypto.subtle.sign("HMAC", await signingKey(secret), encoder.encode(payload));
  return { token: `pt1.${payload}.${encode(new Uint8Array(mac))}`, expires_at: new Date(claims.exp * 1000).toISOString() };
}

export async function verifyPushToken(
  token: string, secret: string, now = Math.floor(Date.now() / 1000),
): Promise<Claims | null> {
  const match = /^pt1\.([A-Za-z0-9_-]{1,4096})\.([A-Za-z0-9_-]{43})$/.exec(token);
  if (!match || !secret.trim()) return null;
  try {
    const [, payload, signature] = match;
    const mac = decode(signature);
    if (encode(mac) !== signature ||
        !await crypto.subtle.verify("HMAC", await signingKey(secret), mac, encoder.encode(payload))) return null;
    const claims = JSON.parse(new TextDecoder().decode(decode(payload))) as Claims;
    if (claims.v !== 1 ||
        typeof claims.site_id !== "string" || !claims.site_id ||
        typeof claims.serial !== "string" || !claims.serial ||
        !Number.isSafeInteger(claims.iat) || !Number.isSafeInteger(claims.exp) ||
        claims.iat > now || claims.exp <= now ||
        claims.exp <= claims.iat || claims.exp - claims.iat > TOKEN_TTL_SECONDS) return null;
    return claims;
  } catch {
    return null;
  }
}
