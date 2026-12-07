import { dirname } from "node:path";
import { fileURLToPath } from "node:url";

/** @type {import('next').NextConfig} */
const nextConfig = {
  // Pages named page.dev.tsx (post drafts, design directions) exist only under `next dev`; production builds never include them.
  pageExtensions: process.env.NODE_ENV === "development" ? ["dev.tsx", "tsx", "ts", "jsx", "js"] : ["tsx", "ts", "jsx", "js"],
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
