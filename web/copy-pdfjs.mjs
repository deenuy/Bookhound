// pdf.js needs its worker, fonts and character maps served as files.
import { cpSync, mkdirSync } from "node:fs";
import { dirname } from "node:path";
import { fileURLToPath } from "node:url";
const from = dirname(fileURLToPath(import.meta.resolve("pdfjs-dist/package.json")));
mkdirSync("public/pdfjs", { recursive: true });
cpSync(`${from}/build/pdf.worker.min.mjs`, "public/pdfjs/pdf.worker.min.mjs");
for (const d of ["cmaps", "standard_fonts", "wasm"]) cpSync(`${from}/${d}`, `public/pdfjs/${d}`, { recursive: true });
