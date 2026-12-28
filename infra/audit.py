"""Known vulnerabilities in the packages, as a table. `make audit` runs it, and so does GitHub every day (security.yml).

It fails when something that runs has a known vulnerability that nobody has looked at. An advisory with no fix, in code
that Bookhound does not use, is listed in ACCEPTED with the reason, and is shown every time. The tools that only build
the Mac app are shown and do not fail the check, because they are not part of what people run.

Only package names and versions leave the computer: npm audit asks the npm registry, and pip-audit asks PyPI.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEVELS = ("critical", "high", "moderate", "low")
# Remove an entry as soon as a fixed version exists.
ACCEPTED = {
    "CVE-2026-137940": "pillow. No fixed version yet. It needs ImageMath, which Bookhound never calls",
}


def run(command: list[str], folder: Path) -> str:
    """The output. Both tools exit with 1 when they find something, so only an answer that is not JSON is a failure."""
    return subprocess.run(command, cwd=folder, capture_output=True, text=True).stdout


def npm(folder: Path, *extra: str, only: str = "") -> dict[str, int]:
    """Vulnerable packages by level. `only` counts one package by name."""
    found = json.loads(run(["npm", "audit", "--package-lock-only", "--json", *extra], folder))["vulnerabilities"]
    return {level: sum(v["severity"] == level for name, v in found.items() if name == only or not only) for level in LEVELS}


def python() -> list[dict]:
    """One entry for each advisory: the package, its version, the ids it is known by, and the versions with a fix."""
    with tempfile.TemporaryDirectory() as folder:
        listed = Path(folder) / "requirements.txt"
        subprocess.run(["uv", "export", "--frozen", "--all-extras", "--no-emit-project", "--quiet", "--output-file", str(listed)],
                       cwd=ROOT / "ai", check=True, stdout=subprocess.DEVNULL)
        answer = json.loads(run(["uvx", "--quiet", "pip-audit", "--requirement", str(listed), "--disable-pip", "--progress-spinner", "off",
                                 "--format", "json"], ROOT / "ai"))
    return [{"name": d["name"], "version": d["version"], "ids": {v["id"], *v.get("aliases", [])}, "fix": v["fix_versions"]}
            for d in answer["dependencies"] for v in d.get("vulns", [])]


def words(counts: dict[str, int]) -> str:
    return ", ".join(f"{n} {level}" for level, n in counts.items() if n) or "none"


def main() -> int:
    advisories = python()
    if "--names" in sys.argv:  # for make audit-fix
        print("\n".join(sorted({a["name"] for a in advisories if a["fix"]})))
        return 0
    app, ships, desktop = npm(ROOT), npm(ROOT / "desktop", "--omit=dev"), npm(ROOT / "desktop")
    electron = npm(ROOT / "desktop", only="electron")  # a development package to npm, and yet it is inside the app
    ships = {level: ships[level] + electron[level] for level in LEVELS}
    tools = {level: desktop[level] - ships[level] for level in LEVELS}
    known = [a for a in advisories if a["ids"] & ACCEPTED.keys()]
    new = [a for a in advisories if a not in known]
    rows = [
        ("Web and API (npm)", words(app), not any(app.values())),
        ("AI service (Python)", ", ".join([f"{a['name']} {a['version']}: {min(a['ids'])}" for a in new] + ([f"{len(known)} accepted"] if known else [])) or "none", not new),
        ("Mac app, what ships (npm)", words(ships), not any(ships.values())),
        ("Mac app, build tools only (npm)", words(tools), None),
    ]
    lines = ["| Part | Known vulnerabilities | Result |", "| --- | --- | --- |"]
    lines += [f"| {part} | {found} | {'shown only' if ok is None else 'pass' if ok else 'FAIL'} |" for part, found, ok in rows]
    lines += [f"\nAccepted: {min(a['ids'] & ACCEPTED.keys())}, {ACCEPTED[min(a['ids'] & ACCEPTED.keys())]}." for a in known]
    lines += [f"\n{i} is accepted in infra/audit.py and is no longer found. Remove it." for i in ACCEPTED if not any(i in a["ids"] for a in known)]
    lines += [f"\n{a['name']} now has a fixed version. Run make audit-fix." for a in known if a["fix"]]
    text = "\n".join(lines)
    print(text)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as fh:
            fh.write(f"## Known vulnerabilities\n\n{text}\n")
    return 0 if all(ok is not False for _, _, ok in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
