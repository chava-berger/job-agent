import { NextResponse, type NextRequest } from "next/server";

/**
 * Optional protection for running the app anywhere other than your own computer. Both are off by default.
 *
 * APP_PASSWORD: the browser asks for a password (HTTP Basic auth, any user name) before showing any page.
 * API_TOKEN:    sent to the FastAPI server on every /api request, so the server can refuse requests that
 *               don't come through this app. Set the same value as API_TOKEN in backend/.env.
 * Both are read on the server only and never reach the browser.
 */
export function proxy(request: NextRequest) {
  const password = process.env.APP_PASSWORD;
  if (password && !authorized(request.headers.get("authorization"), password)) {
    return new NextResponse("נדרשת סיסמה", {
      status: 401,
      headers: { "WWW-Authenticate": 'Basic realm="job-agent", charset="UTF-8"' },
    });
  }
  const token = process.env.API_TOKEN;
  if (token && request.nextUrl.pathname.startsWith("/api/")) {
    const headers = new Headers(request.headers);
    headers.set("x-api-token", token);
    return NextResponse.next({ request: { headers } });
  }
  return NextResponse.next();
}

function authorized(header: string | null, password: string): boolean {
  if (!header?.startsWith("Basic ")) return false;
  try {
    const decoded = new TextDecoder().decode(Uint8Array.from(atob(header.slice(6)), (c) => c.charCodeAt(0)));
    const given = decoded.slice(decoded.indexOf(":") + 1);
    return safeEqual(given, password);
  } catch {
    return false;
  }
}

function safeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

export const config = { matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"] };
