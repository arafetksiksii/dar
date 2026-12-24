import type { NextConfig } from "next";

const apiUrl = process.env.API_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  // A self-contained server in .next/standalone, which the Dockerfile ships without node_modules.
  output: "standalone",
  // gzip buffers a streamed reply until it ends; leave compression to the host or CDN in front.
  compress: false,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  // The browser calls the API through this same-origin path, so no CORS preflight is needed.
  // A fallback rewrite runs after the app's own routes, so /api/auth stays with Better Auth.
  async rewrites() {
    return { beforeFiles: [], afterFiles: [], fallback: [{ source: "/api/:path*", destination: `${apiUrl}/:path*` }] };
  },
};

export default nextConfig;
