import { dirname } from "node:path";
import { fileURLToPath } from "node:url";

/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "export",
  images: { unoptimized: true },
  trailingSlash: true,
  outputFileTracingRoot: dirname(fileURLToPath(import.meta.url)),
  webpack(config) {
    config.resolve.alias["@"] = dirname(fileURLToPath(import.meta.url));
    return config;
  },
};
export default nextConfig;
