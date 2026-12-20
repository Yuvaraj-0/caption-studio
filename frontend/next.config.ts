import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  outputFileTracingRoot: require("node:path").resolve(process.cwd(), ".."),
  experimental: {
    middlewareClientMaxBodySize: "1gb",
  },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: (process.env.NEXT_PUBLIC_BACKEND_URL || "http://127.0.0.1:8000") + "/api/:path*",
      },
    ];
  },
};

export default nextConfig;
