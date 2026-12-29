"""What setup.sh installs, in which version, and how many known vulnerabilities each part has. It changes nothing.

It runs before anything is installed, so it uses only the Python that comes with the system (3.9 on a Mac) and no packages.
Only the names and versions of public packages leave the computer. The counts come from OSV.dev, matched by exact version,
the same source as the Services page. When nobody could answer, the count is a dash and never a zero.

usage: python3 infra/components.py [--demo] [--installed]     --installed says what is there now, for the end of the setup
       python3 infra/components.py --badge                    the packages' counts as JSON, for the badge in the README (security.yml)
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAC = platform.system() == "Darwin"
OSV = "https://api.osv.dev/v1"
LEVELS = ("critical", "high", "medium", "low")
LABELS = {"CRITICAL": "critical", "HIGH": "high", "MODERATE": "medium", "MEDIUM": "medium", "LOW": "low"}
# Homebrew makes pgvector for PostgreSQL 18 and 19 only, so a Mac gets 18. The same choice as new_postgres in dev.sh
# Where OSV keeps each program. The same list as in api/src/services/scan.ts
PROGRAMS = {"node": ("Bitnami", "node", ""), "postgres": ("Bitnami", "postgresql", ""), "python": ("Bitnami", "python", ""),
            "ollama": ("Go", "github.com/ollama/ollama", "v"), "uv": ("PyPI", "uv", "")}
BREW = {"postgres": "postgresql@18", "pgvector": "pgvector", "node": "node", "uv": "uv", "ollama": "ollama"}


def get(url: str, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"user-agent": "bookhound-setup/1", "content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=20) as r:
        return json.load(r)


def run(*command: str) -> str:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def attempt(job, *args):
    """The answer, or None when there is no network or the source has a bad day. A setup never stops for this."""
    try:
        return job(*args)
    except Exception:  # noqa: BLE001
        return None


# ---- Versions

def number(text: str) -> str:
    found = re.search(r"\d+(?:\.\d+)+", text)
    return found.group() if found else ""


def psql() -> str:
    """The same places, in the same order, as find_psql in dev.sh."""
    places = [os.environ.get("PG_BIN", ""), str(Path(shutil.which("psql") or "/none/psql").parent), *(f"/opt/homebrew/opt/postgresql@{v}/bin" for v in (17, 18, 16)),
              "/usr/local/opt/postgresql@17/bin", "/Applications/Postgres.app/Contents/Versions/latest/bin"]
    return next((f"{p}/psql" for p in places if p and Path(p, "psql").exists()), "")


def pgvector(client: str) -> str:
    """The version that this Postgres offers, from the file that the server reads as well."""
    if not client:
        return ""
    share = run(str(Path(os.path.realpath(client)).parent / "pg_config"), "--sharedir").strip() or run(str(Path(client).parent / "pg_config"), "--sharedir").strip()
    files = [Path(share, "extension/vector.control")] if share else []
    files += sorted(Path("/usr/share/postgresql").glob("*/extension/vector.control"), reverse=True)
    return next((number(f.read_text()) for f in files if f.exists()), "")


def installed() -> dict[str, str]:
    client, venv = psql(), ROOT / "ai/.venv/pyvenv.cfg"
    return {"postgres": number(run(client, "--version")) if client else "", "pgvector": pgvector(client), "node": number(run("node", "--version")),
            "uv": number(run("uv", "--version")), "ollama": number(run("ollama", "--version")),
            "python": next((number(line) for line in venv.read_text().splitlines() if line.startswith("version")), "") if venv.exists() else ""}


def newest() -> dict[str, str]:
    """What would be installed now. A Mac asks Homebrew, Linux asks each project, because its package sources are not added yet."""
    if MAC:
        found = json.loads(run("brew", "info", "--json=v2", *BREW.values()) or '{"formulae": []}')["formulae"]
        by_name = {f["name"]: f["versions"]["stable"] for f in found}
        return {k: by_name.get(v, "") for k, v in BREW.items()}
    asks = {"node": lambda: next(r["version"][1:] for r in get("https://nodejs.org/dist/index.json") if r["version"].startswith("v24.")),
            "postgres": lambda: next(f"17.{r['latestMinor']}" for r in get("https://www.postgresql.org/versions.json") if r["major"] == "17"),
            "uv": lambda: get("https://pypi.org/pypi/uv/json")["info"]["version"],
            "ollama": lambda: number(urllib.request.urlopen("https://github.com/ollama/ollama/releases/latest", timeout=20).geturl())}
    with ThreadPoolExecutor(4) as pool:
        return dict(zip(asks, pool.map(lambda ask: attempt(ask) or "", asks.values())))


def packages() -> dict[str, list[tuple[str, str]]]:
    """Names and versions from the two lock files. Local packages have no public address and are left out."""
    npm, python = set(), set()
    for path, p in json.loads((ROOT / "package-lock.json").read_text())["packages"].items():
        if path and not p.get("link") and str(p.get("resolved", "")).startswith("https://"):
            npm.add((p.get("name") or path.split("node_modules/")[-1], p["version"]))
    for block in (ROOT / "ai/uv.lock").read_text().split("[[package]]")[1:]:
        name, version = re.search(r'^name = "(.+)"', block, re.M), re.search(r'^version = "(.+)"', block, re.M)
        if name and version and not re.search(r"^source = \{ (editable|virtual) =", block, re.M):
            python.add((name.group(1), version.group(1)))
    return {"npm": sorted(npm), "PyPI": sorted(python)}


# ---- Known vulnerabilities

def level(advisory: dict) -> str:
    label = str((advisory.get("database_specific") or {}).get("severity") or "").upper()
    if label not in LABELS:  # some records have no level of their own, and the GitHub record of the same fault does
        other = next((a for a in advisory.get("aliases") or [] if a.startswith("GHSA-")), "")
        if other and other != advisory["id"]:
            label = str(((attempt(get, f"{OSV}/vulns/{other}") or {}).get("database_specific") or {}).get("severity") or "").upper()
    return LABELS.get(label, "unrated")


def tally(advisories: list[dict]) -> dict[str, int]:
    """One fault can have several records, so it counts once, by its CVE number."""
    with ThreadPoolExecutor(12) as pool:
        levels = list(pool.map(level, advisories))
    by_id: dict[str, str] = {}
    for a, found in zip(advisories, levels):
        name = next((x for x in [a["id"], *(a.get("aliases") or [])] if x.startswith("CVE-")), a["id"])
        if by_id.get(name, "unrated") == "unrated":
            by_id[name] = found
    return {k: list(by_id.values()).count(k) for k in (*LEVELS, "unrated")}


def of_program(name: str, version: str) -> dict[str, int]:
    system, package, prefix = PROGRAMS[name]
    return tally(get(f"{OSV}/query", {"version": prefix + version, "package": {"name": package, "ecosystem": system}}).get("vulns", []))


def of_packages(system: str, wanted: list[tuple[str, str]]) -> dict[str, int]:
    ids: set[str] = set()
    for i in range(0, len(wanted), 500):
        asked = [{"package": {"name": n, "ecosystem": system}, "version": v} for n, v in wanted[i:i + 500]]
        ids |= {v["id"] for r in get(f"{OSV}/querybatch", {"queries": asked})["results"] for v in r.get("vulns", [])}
    with ThreadPoolExecutor(12) as pool:
        return tally(list(pool.map(lambda i: get(f"{OSV}/vulns/{i}"), sorted(ids))))


def how(k: str) -> str:
    """The command, when Homebrew installed it. A shared Postgres is the reader's decision, because other projects stop with it."""
    formula = re.search(r"/Cellar/([^/]+)/", os.path.realpath(psql() if k == "postgres" else shutil.which(k) or ""))
    return (f": brew upgrade {formula.group(1)}" if formula else ", use the way you installed it") + (". Other projects may use the same server" if k == "postgres" else "")


COLOUR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def shown(c: dict[str, int] | None) -> str:
    if c is None:
        return "-"
    text = "  ".join(f"{k[0].upper()}({c[k]})" for k in LEVELS) + (f"  ?({c['unrated']})" if c["unrated"] else "")
    return f"\033[31m{text}\033[0m" if COLOUR and c["critical"] + c["high"] else text


# ---- Models

def setting(name: str) -> str:
    for file in (ROOT / ".env", ROOT / ".env.example"):
        if file.exists() and (found := re.search(rf"^{name}=(.*)$", file.read_text(), re.M)):
            return found.group(1).strip().strip("\"'")
    return ""


def size(model: str) -> str:
    name, _, tag = model.partition(":")
    layers = get(f"https://registry.ollama.ai/v2/{name if '/' in name else 'library/' + name}/manifests/{tag or 'latest'}")["layers"]
    return f"{sum(x['size'] for x in layers) / 1e9:.1f} GB"


# ---- The table

def badge() -> int:
    """All packages together, in the form that shields.io reads. No answer is an error, so that an old count is kept and never replaced by a wrong one."""
    counts = [of_packages(system, wanted) for system, wanted in packages().items()]
    c = {k: sum(x[k] for x in counts) for k in (*LEVELS, "unrated")}
    colour = "critical" if c["critical"] else "orange" if c["high"] else "yellow" if c["medium"] + c["unrated"] else "brightgreen"
    print(json.dumps({"schemaVersion": 1, "label": "known CVEs", "message": shown(c).replace("  ", " "), "color": colour}))
    return 0


def main() -> int:
    if "--badge" in sys.argv:
        return badge()
    demo, after = "--demo" in sys.argv, "--installed" in sys.argv
    have, new, lists = installed(), {} if after else attempt(newest) or {}, packages()
    names = {"postgres": ("PostgreSQL", "documents, words, vectors and the work queue"), "pgvector": ("pgvector", "search by meaning, inside PostgreSQL"),
             "node": ("Node.js", "the pages and the API"), "uv": ("uv", "installs Python and its packages"), "python": ("Python", "ingestion, search and the agent"),
             "ollama": ("Ollama", "runs the models on this computer")}
    if demo:
        names.pop("ollama")
    old_node = tuple(map(int, (have["node"] or "0.0").split(".")[:2])) < (22, 18)  # the oldest that runs the API
    if old_node and not after:
        have["node"] = ""

    with ThreadPoolExecutor(8) as pool:
        counts = {k: pool.submit(attempt, of_program, k, have[k] or new.get(k, "")) for k in names if k in PROGRAMS and (have[k] or new.get(k))}
        later = {k: pool.submit(attempt, of_program, k, new[k]) for k in names if k in PROGRAMS and have[k] and new.get(k) and new[k] != have[k]}
        libraries = {k: pool.submit(attempt, of_packages, k, v) for k, v in lists.items()}
        models = [] if demo else list(dict.fromkeys(m for m in (setting("EMBED_MODEL"), setting("CHAT_MODEL"), setting("VISION_MODEL")) if m))
        sizes = {m: pool.submit(attempt, size, m) for m in models}

    row = "  {:<18} {:<12} {:<20} {:<30} {}".format
    print(row("Part", "Version" if after else "You have", "" if after else "Setup installs", "Known CVEs", "What it is for"))
    print(row("-" * 18, "-" * 12, "" if after else "-" * 20, "-" * 30, "-" * 30))
    pad = lambda text: text + " " * (30 - len(re.sub(r"\033\[\d+m", "", text)))  # noqa: E731  colour codes take no room
    for k, (title, use) in names.items():
        plan = "" if after else "nothing, it is there" if have[k] else new.get(k) or ("3.12 or later" if k == "python" else "the newest")
        print(row(title, have[k] or "missing", plan, pad(shown(counts[k].result()) if k in counts else "-"), use))
    for k, title, use in (("npm", "Node packages", "Next.js, React, Fastify, PDF.js"), ("PyPI", "Python packages", "LangGraph, FastAPI, PDF and EPUB readers")):
        print(row(title, str(len(lists[k])) if after else "", "" if after else f"{len(lists[k])} packages", pad(shown(libraries[k].result())), use))
    for m in models:
        print(row("Model", "", sizes[m].result() or "size unknown", pad("-"), f"{m}, downloaded only with --models"))

    print("\n  C critical, H high, M medium, L low, from OSV.dev for these exact versions. A dash means not known, which is not zero.")
    if not any(f.result() for f in (*counts.values(), *libraries.values())):
        print("  OSV.dev did not answer, so no count is known. The setup works without it. Later: make components")
    for k, count in later.items():
        now, then = counts[k].result(), count.result()
        if now and then and sum(now.values()) > sum(then.values()):
            print(f"  {names[k][0]} {new[k]} has fewer: {shown(then)}. Setup keeps your {have[k]}. To upgrade it yourself{how(k)}")
    print("  make audit lists the vulnerable packages by name, and which have a fix.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
