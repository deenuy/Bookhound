import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { NextConfig } from "next";

export default {
  compress: false, // compression would hold back streamed answers
  output: process.env.STANDALONE ? "standalone" : undefined, // a self-contained server for the desktop app
  outputFileTracingRoot: join(import.meta.dirname, ".."),
  devIndicators: false,
  agentRules: false, // the instructions for agents are in AGENTS.md at the root
  experimental: { agentUpgrade: false },
  env: { VERSION: JSON.parse(readFileSync(join(import.meta.dirname, "../package.json"), "utf8")).version }, // shown on the Account page
} satisfies NextConfig;
