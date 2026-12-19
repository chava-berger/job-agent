import type { NextConfig } from "next";

const backend = process.env.BACKEND_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  // The e2e tests build into their own folder: the backend address is fixed at build time, so a test build
  // must never replace the one `npm start` serves.
  distDir: process.env.NEXT_DIST_DIR || ".next",
  // The browser talks only to Next.js; /api/* is proxied to FastAPI so no keys or CORS reach the client.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};

export default nextConfig;
