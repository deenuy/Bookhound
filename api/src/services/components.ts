// The components the Services page knows about, what each one answers, and what may be done to it.
// Restart is allowed only for the keys with a launchd label here. A key from the request is only ever looked up, never run.
import { readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

export const KEYS = ["web", "api", "ai", "worker", "ollama", "stream", "mcp", "postgres", "colima", "langfuse", "opensearch"] as const;
export type Key = (typeof KEYS)[number];

/** A program whose version is read from the running thing. Its advisories come from a free source (see scan.ts). */
export type Program = "node" | "python" | "postgres" | "ollama" | "nats" | "opensearch";

/** Packages from a lock file are scanned too: `npm` is package-lock.json and `python` is ai/uv.lock. */
export type CveSpec = { lock: "npm" | "python" } | { program: Program };

export type Component = {
  key: Key;
  label: string;
  what: string;
  /** Only for components that may be restarted: the launchd label, the wait for a new process, and what the reader should know first. */
  restart: { label: string; waitSeconds: number; note: string } | null;
  /** What must answer before this one is restarted. */
  needs: Key[];
  /** The reason shown in place of a restart button. Required when restart is null. */
  refusal: string | null;
  cve: CveSpec[];
  /** Why there are no counts. Empty when cve has sources. */
  cveNote: string;
};

const BOOKHOUND = "Bookhound";
export const COMPONENTS: Record<Key, Component> = {
  web: { key: "web", needs: ["api"], label: "Web", what: `${BOOKHOUND} pages`,
    restart: { label: "com.bookhound.web", waitSeconds: 90, note: "Open pages lose their connection for a few seconds. Sign-in is kept." },
    refusal: null, cve: [{ lock: "npm" }, { program: "node" }], cveNote: "" },
  api: { key: "api", needs: ["postgres"], label: "API", what: `${BOOKHOUND} API. Identity, reader state and this page`,
    restart: { label: "com.bookhound.api", waitSeconds: 90, note: "Every page loses its connection for a few seconds. Sign-in is kept." },
    refusal: null, cve: [{ lock: "npm" }, { program: "node" }], cveNote: "" },
  ai: { key: "ai", needs: ["postgres", "ollama"], label: "AI service", what: `${BOOKHOUND} search, answers and folder control`,
    restart: { label: "com.bookhound.ai", waitSeconds: 120, note: "Questions and searches that are running stop with an error. Indexing does not use this service, so it carries on." },
    refusal: null, cve: [{ lock: "python" }, { program: "python" }], cveNote: "" },
  worker: { key: "worker", needs: ["postgres", "ollama", "ai"], label: "Worker", what: `${BOOKHOUND} worker that reads and indexes documents. It has no port`,
    restart: { label: "com.bookhound.worker", waitSeconds: 90, note: "The document being read stops. It goes back into the queue at once, and the new worker resumes from its last saved page. Nothing already saved is lost." },
    refusal: null, cve: [{ lock: "python" }, { program: "python" }], cveNote: "" },
  ollama: { key: "ollama", needs: [], label: "Ollama", what: "Runs the models for chat, vision and embeddings",
    restart: { label: "com.bookhound.ollama", waitSeconds: 120, note: "Loaded models are unloaded. The next question or indexing step loads them again, which is slow." },
    refusal: null, cve: [{ program: "ollama" }], cveNote: "" },
  stream: { key: "stream", needs: [], label: "Click stream", what: "NATS server with JetStream. Only when NATS_URL is set",
    restart: { label: "com.bookhound.stream", waitSeconds: 60, note: "Clicks go straight to Postgres while it is away, as they do when it is off." },
    refusal: null, cve: [{ program: "nats" }], cveNote: "" },
  mcp: { key: "mcp", needs: ["postgres", "ollama"], label: "MCP connector", what: "Read-only search of the library for other AI tools. Only when MCP_SERVER is on",
    restart: { label: "com.bookhound.mcp", waitSeconds: 60, note: "Other projects lose the library for a few seconds. Their daily allowances start again. A change to MCP_CLIENTS takes effect." },
    refusal: null, cve: [{ lock: "python" }, { program: "python" }], cveNote: "" },
  postgres: { key: "postgres", needs: [], label: "PostgreSQL", what: "Database server with pgvector, shared with other projects on this computer",
    restart: null, refusal: "Postgres is shared with other projects, so it is not restarted or upgraded from this page. Status and version only.",
    cve: [{ program: "postgres" }], cveNote: "" },
  colima: { key: "colima", needs: [], label: "Colima", what: "Runs the containers, such as Langfuse, for this computer",
    restart: null, refusal: "Restarting Colima would stop every container on this computer. It is not restarted from this page.",
    cve: [], cveNote: "No free source matches the Colima VM and its images. A container scanner would be needed." },
  langfuse: { key: "langfuse", needs: ["colima"], label: "Langfuse", what: "Optional tracing, in containers under Colima",
    restart: null, refusal: "Langfuse runs in containers. Restart it with its own compose project, not from this page.",
    cve: [], cveNote: "The containers are images, and no free source matches their contents. A container scanner would be needed." },
  opensearch: { key: "opensearch", needs: [], label: "OpenSearch", what: "Used by Bookhound for the service logs on the Logs page, and shared with other projects. Only when LOG_SEARCH is on",
    restart: null, refusal: "OpenSearch is shared with other projects, so it is not restarted from this page. Shown only.",
    cve: [{ program: "opensearch" }], cveNote: "" },
};

/** Restart all goes in this order, the same as `make server-start`. Each one comes after everything it needs. A test holds that true. */
export const RESTART_ORDER: Key[] = ["ollama", "stream", "ai", "api", "web", "worker", "mcp"];

// The URLs are read from the environment with the defaults of this computer. The desktop app and the tests change them.
const port = (name: string, fallback: number) => Number(process.env[name] ?? fallback);
export const URLS = {
  web: process.env.WEB_URL ?? `http://127.0.0.1:${port("WEB_PORT", 3000)}`,
  api: `http://127.0.0.1:${port("API_PORT", 4000)}`,
  ai: process.env.AI_URL ?? "http://127.0.0.1:8000",
  ollama: process.env.OLLAMA_URL ?? "http://127.0.0.1:11434",
  langfuse: process.env.LANGFUSE_STATUS_URL ?? "http://127.0.0.1:3100",
  opensearch: process.env.OPENSEARCH_URL ?? "http://127.0.0.1:9200",
  nats: process.env.NATS_URL ?? "",
  mcp: /^(on|true|1|yes)$/i.test(process.env.MCP_SERVER ?? "") ? `http://127.0.0.1:${port("MCP_PORT", 8600)}` : "",
};

/** Where the data folder is, the same rule as add.ts. */
export const DATA = (process.env.DATA_DIR ?? "~/.bookhound").replace(/^~(?=\/)/, homedir());
export const SERVICES_DIR = join(DATA, "services");

/** The repository root, two folders above api/src/services. Used only to read the lock files. */
export const ROOT = fileURLToPath(new URL("../../../", import.meta.url));

/** The version of this api, read once from the package.json it was started from. */
export const API_VERSION: string = JSON.parse(readFileSync(join(ROOT, "package.json"), "utf8")).version;
