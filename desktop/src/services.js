// Starts and stops everything the library needs: Postgres, the Python service and its worker, the Node API and the web app.
// Each one listens on 127.0.0.1 only, on a port that was free when the app started.
import { spawn, spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { createWriteStream, existsSync, mkdirSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { homedir, totalmem, userInfo } from "node:os";
import { join } from "node:path";
import { utilityProcess } from "electron";

const PG = "postgres-17"; // the data folder is tied to the major version
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));

const freePort = () => new Promise((ok, no) => {
  const s = createServer().once("error", no);
  s.listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => ok(port)); });
});

/** Answers and page recognition use the same model. The larger one needs about 16 GB to leave room for everything else. */
const chatModel = () => (totalmem() >= 15 * 2 ** 30 ? "qwen3.5:9b" : "qwen3.5:4b");

/** The name on the Mac account, so the app can greet its owner before they set up anything. */
const fullName = () => (process.platform === "darwin" ? spawnSync("id", ["-F"], { encoding: "utf8" }).stdout?.trim() : "") || userInfo().username;

const findOllama = () => ["/Applications/Ollama.app/Contents/Resources/ollama", join(homedir(), "Applications/Ollama.app/Contents/Resources/ollama"),
  "/opt/homebrew/bin/ollama", "/usr/local/bin/ollama"].find(existsSync);

export class Services {
  /** @param {{runtime: string, home: string, logs: string, onFailure: (name: string) => void}} o */
  constructor(o) {
    Object.assign(this, o);
    this.key = randomBytes(32).toString("hex");
    this.running = new Map();
    this.stopping = false;
    this.postgres = join(o.runtime, "postgres", "bin");
    this.pgdata = join(o.home, PG);
    mkdirSync(o.home, { recursive: true, mode: 0o700 });
    mkdirSync(o.logs, { recursive: true });
  }

  /** A service's output. The file is moved to .old when it reaches 5 MB, while the app runs, not only when it starts. */
  log(name) {
    const file = join(this.logs, `${name}.log`), limit = 5_000_000;
    let stream = createWriteStream(file, { flags: "a" }), size = existsSync(file) ? statSync(file).size : 0;
    return {
      write(chunk) {
        if (size + chunk.length > limit) {
          stream.end();
          renameSync(file, `${file}.old`);
          stream = createWriteStream(file, { flags: "a" });
          size = 0;
        }
        size += chunk.length;
        stream.write(chunk);
      },
    };
  }

  /** Keeps a process running. One that keeps stopping is reported, not restarted forever. */
  keep(name, start, stopSignal = "SIGTERM") {
    const out = this.log(name);
    let recent = [];
    const launch = () => {
      const child = start();
      child.stdout?.on("data", (d) => out.write(d));
      child.stderr?.on("data", (d) => out.write(d));
      const entry = { child, stopSignal, gone: null };
      entry.gone = new Promise((done) => {
        let ended = false;
        const end = async (why) => {
          if (ended) return;
          ended = true;
          out.write(`[${new Date().toISOString()}] ${name} stopped (${why})\n`);
          done();
          if (this.stopping) return;
          recent = [...recent.filter((t) => Date.now() - t < 60_000), Date.now()];
          if (recent.length > 4) return this.onFailure(name);
          await wait(500 * recent.length);
          if (!this.stopping) launch();
        };
        child.once("exit", (code) => end(code));
        child.once("error", (e) => end(e?.message ?? e));
      });
      this.running.set(name, entry);
    };
    launch();
  }

  run(command, args, options = {}) {
    const r = spawnSync(command, args, { encoding: "utf8", ...options });
    if (r.status !== 0) throw new Error(`${command.split("/").pop()} failed. ${(r.stderr || r.error?.message || "").trim().slice(-600)}`);
    return r.stdout;
  }

  async startPostgres() {
    const secret = join(this.home, "database-password");
    if (!existsSync(join(this.pgdata, "PG_VERSION"))) {
      // Built in a temporary folder and then renamed, so that quitting halfway cannot leave a broken database.
      const fresh = `${this.pgdata}.new`;
      rmSync(fresh, { recursive: true, force: true });
      writeFileSync(secret, randomBytes(24).toString("hex"), { mode: 0o600 });
      this.run(join(this.postgres, "initdb"), ["-D", fresh, "-U", "bookhound", `--pwfile=${secret}`, "--auth=scram-sha-256", "-E", "UTF8", "--locale-provider=builtin", "--builtin-locale=C.UTF-8", "--locale=C"]);
      renameSync(fresh, this.pgdata);
    }
    // A crash can leave the old server running. It has the data folder locked.
    if (existsSync(join(this.pgdata, "postmaster.pid"))) spawnSync(join(this.postgres, "pg_ctl"), ["stop", "-D", this.pgdata, "-m", "fast", "-w", "-t", "30"]);

    const port = await freePort();
    const memory = Math.min(2048, Math.max(256, Math.round(totalmem() / 2 ** 20 / 8)));
    // SIGINT asks Postgres for a fast shutdown. SIGTERM would wait for every connection to close by itself.
    this.keep("postgres", () => spawn(join(this.postgres, "postgres"), ["-D", this.pgdata, "-p", port, "-c", "listen_addresses=127.0.0.1", "-c", "unix_socket_directories=",
      "-c", `shared_buffers=${memory}MB`, "-c", "maintenance_work_mem=512MB", "-c", "max_connections=40"], { stdio: ["ignore", "pipe", "pipe"] }), "SIGINT");
    const password = readFileSync(secret, "utf8").trim();
    const env = { ...process.env, PGPASSWORD: password };
    const psql = (db, sql) => spawnSync(join(this.postgres, "psql"), ["-h", "127.0.0.1", "-p", String(port), "-U", "bookhound", "-d", db, "-tAc", sql], { env, encoding: "utf8" });
    await this.until("The database", 60, () => psql("postgres", "SELECT 1").status === 0);
    if (psql("postgres", "SELECT 1 FROM pg_database WHERE datname='bookhound'").stdout.trim() !== "1") {
      const made = psql("postgres", "CREATE DATABASE bookhound");
      if (made.status !== 0) throw new Error(made.stderr);
    }
    // For a forgotten password: open -a Bookhound --env BOOKHOUND_RESET_PASSWORD=1
    if (process.env.BOOKHOUND_RESET_PASSWORD) psql("bookhound", "UPDATE accounts SET password = NULL; DELETE FROM sessions");
    return `postgresql://bookhound:${password}@127.0.0.1:${port}/bookhound`;
  }

  /** A private Ollama on its own port. It shares downloaded models with the Ollama app but has room for long questions. */
  async startOllama(port) {
    const env = { ...process.env, OLLAMA_HOST: `127.0.0.1:${port}`, OLLAMA_CONTEXT_LENGTH: "16384", OLLAMA_MAX_LOADED_MODELS: "3" };
    while (!this.stopping) { // someone may install it while the app is open
      const binary = findOllama();
      if (binary) return this.keep("ollama", () => spawn(binary, ["serve"], { env, stdio: ["ignore", "pipe", "pipe"] }));
      await wait(5000);
    }
  }

  async until(what, seconds, ready) {
    const end = Date.now() + seconds * 1000;
    while (Date.now() < end) {
      if (this.stopping) throw new Error("The app is closing");
      if (await ready()) return;
      await wait(200);
    }
    throw new Error(`${what} did not start within ${seconds} seconds.`);
  }

  async start(say) {
    say("Opening the database");
    const database = await this.startPostgres();
    const [ai, api, web, ollama] = [await freePort(), await freePort(), await freePort(), await freePort()];
    this.url = `http://127.0.0.1:${web}`;
    const offline = process.env.BOOKHOUND_MODEL_PROVIDER === "offline";
    const config = {
      DATABASE_URL: database, DATA_DIR: join(this.home, "library"), LOCAL_KEY: this.key, DEV_USER: "local", ALLOWED_USERS: "", ACCOUNT_NAME: fullName(),
      MODEL_PROVIDER: offline ? "offline" : "openai_compatible", MODEL_BASE_URL: `http://127.0.0.1:${ollama}/v1`, EMBED_BASE_URL: `http://127.0.0.1:${ollama}/v1`,
      CHAT_MODEL: chatModel(), VISION_MODEL: chatModel(), LIBRARY_DIR: "", DECISION_MODEL: "",
      AI_URL: `http://127.0.0.1:${ai}`, API_URL: `http://127.0.0.1:${api}`, API_PORT: String(api),
      FOLLOW_PARENT: String(process.pid), PYTHONUNBUFFERED: "1", PYTHONDONTWRITEBYTECODE: "1", PYTHONNOUSERSITE: "1",
    };
    const env = { ...process.env, ...config };
    delete env.PYTHONPATH; delete env.PYTHONHOME;
    const python = join(this.runtime, "python", "bin", "python3");
    const py = (...args) => () => spawn(python, args, { env, cwd: this.home, stdio: ["ignore", "pipe", "pipe"] });
    const node = (file, extra) => () => utilityProcess.fork(file, [], { env: { ...env, ...extra }, stdio: "pipe", serviceName: "Bookhound" });

    say("Starting search");
    if (!offline) this.startOllama(ollama);
    this.keep("search", py("-m", "uvicorn", "bookhound.server:app", "--host", "127.0.0.1", "--port", String(ai)));
    this.keep("worker", py("-m", "bookhound.cli", "process-documents", "--watch"));
    this.keep("api", node(join(this.runtime, "api", "server.mjs")));
    this.keep("web", node(join(this.runtime, "web", "web", "server.js"), { PORT: String(web), HOSTNAME: "127.0.0.1", NODE_ENV: "production" }));
    // The library page needs all of them, so one request through the whole chain is the test.
    await this.until("Search", 120, () => this.get("/api/ready").then(() => true, () => false));
  }

  async get(path) {
    const r = await fetch(this.url + path, { headers: { "x-local-key": this.key }, signal: AbortSignal.timeout(5000) });
    if (!r.ok) throw new Error(String(r.status));
    return r.json();
  }

  /** Postgres goes last, so the others can finish what they are writing. */
  async stop() {
    this.stopping = true;
    const end = async (name) => {
      const p = this.running.get(name);
      if (!p?.child.pid) return;
      p.child.kill(p.stopSignal);
      const quit = await Promise.race([p.gone.then(() => true), wait(name === "postgres" ? 20_000 : 6000)]);
      if (!quit) { try { process.kill(p.child.pid, "SIGKILL"); } catch { /* already gone */ } }
    };
    await Promise.all([...this.running.keys()].filter((n) => n !== "postgres").map(end));
    await end("postgres");
  }
}
