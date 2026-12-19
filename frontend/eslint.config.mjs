import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const config = [
  ...nextVitals,
  ...nextTs,
  { ignores: [".next/**", ".next-e2e/**", "node_modules/**", "next-env.d.ts", "e2e/test-results/**", "playwright-report/**"] },
];

export default config;
