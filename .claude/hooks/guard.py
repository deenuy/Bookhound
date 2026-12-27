"""Runs before every shell command and file edit an agent makes. The controls are listed in AGENTS.md.

Exit 2 stops the action and tells the agent why. "ask" hands the decision to the person. Anything else goes ahead.
It catches mistakes, not a determined attacker, so it adds to the rules in AGENTS.md and does not replace them.
"""
import json
import re
import sys
from pathlib import Path

DATA = r"(\.bookhound|library-data|postgresql@|/var/postgres)"
CLIENT = r"\b(psql|pgcli|pg_restore|dropdb|dropuser)\b"
DESTROYS = r"\b(drop\s+(table|database|schema|role|index|column|extension)|truncate\b|delete\s+from|alter\s+table[^;]*\bdrop\b)"

# (control, pattern, what to say). Quoted text is left out first, so a commit message can mention any of these.
BLOCK = [
    ("reversible", r"\bgit\b[^;&|]*\breset\b[^;&|]*--hard", "git reset --hard throws away uncommitted work. Use git stash."),
    ("reversible", r"\bgit\b[^;&|]*\bclean\b[^;&|]*\s-\w*f", "git clean -f deletes files that were never committed. List them and ask."),
    ("history", r"\bgit\b[^;&|]*\bpush\b[^;&|]*\s(-\w*f\w*|--force|\+\S+)(\s|$)", "A forced push can overwrite other people's commits. Use --force-with-lease, and only when asked."),
    ("staging", r"\bgit\b[^;&|]*\badd\b[^;&|]*\s(-A|--all|\.)(\s|$)", "Broad staging can commit .env or build output. Name the files."),
    ("data", r"\b(rm|trash|mv)\b[^;&|]*" + DATA, "That is a library or a database. Notes and highlights exist only there."),
    ("scope", r"\brm\b[^;&|]*\s-\w*r\w*[^;&|]*\s([~/*.]|\.git|\$HOME)/?(\s|$)", "That deletes far more than one thing. Name the exact folder."),
    ("shared server", r"\bbrew\b[^;&|]*\b(stop|restart|kill|upgrade|reinstall|uninstall|remove|unlink)\b[^;&|]*(postgres|pgvector)", "Other projects use this Postgres server. Ask the owner to do it."),
    ("shared server", r"\bpg_ctl\b[^;&|]*\b(stop|restart|kill|initdb)\b", "Other projects use this Postgres server. Ask the owner to do it."),
    ("private", r"\btailscale\b[^;&|]*\bfunnel\b", "Funnel would put a private library on the public internet. See rule 7."),
]
ASK = [
    ("publish", r"\bgit\b[^;&|]*\bpush\b", "This publishes commits."),
    ("publish", r"\bgit\b[^;&|]*\btag\b\s+(-\w+\s+)*v?\d|\bgh\b\s+(release\s+create|pr\s+merge|repo\s+(edit|delete))|\bnpm\s+publish\b", "This publishes a release or changes the repository."),
    ("scope", r"\brm\b[^;&|]*\s-\w*r|\bfind\b[^;&|]*\s-delete\b|\bgit\b[^;&|]*\b(checkout|restore)\b[^;&|]*\s\.(\s|$)|\bgit\b[^;&|]*\bbranch\b[^;&|]*\s-D", "This removes files or work. Check the exact scope."),
    ("long work", r"\bbookhound\b[^;&|]*\b(regenerate-embeddings|remove-document|reset-password)\b", "This changes the real library, and can take days to undo."),
    ("server", r"\binfra/(setup|services)\.sh|\bmake\b[^;&|]*\bserver\b", "This installs background services and publishes the app on the tailnet."),
    ("secrets", r"\b(cat|less|more|head|tail|grep|bat|source)\b[^;&|]*(^|[\s/])\.env(\s|$)", "This could show passwords or keys from .env."),
]

SECRET = r"(sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|(API_KEY|SECRET|TOKEN|PASSWORD|PRIVATE_KEY)\w*[\"']?\s*[=:]\s*[\"'][A-Za-z0-9_/+=-]{16,}[\"'])"
BUILT = r"(^|/)(desktop/(runtime|dist)|web/(\.next|public/pdfjs)|node_modules|\.venv)/"
GATED = {
    "db/schema.sql": "the data model, applied at every start",
    "ai/bookhound/search.py": "Scope, the permission rule in Python",
    "api/src/db.ts": "VISIBLE, the permission rule in Node",
    "api/src/server.ts": "identity and the local key",
    "api/src/account.ts": "passwords and sessions",
    ".claude/settings.json": "the safety controls",
    ".claude/hooks/guard.py": "the safety controls",
    ".env": "local settings and keys. Back it up first",
}


def shell(command: str):
    if re.search(CLIENT, command):
        text = command
        for f in re.findall(r"(?:-f\s*|--file[= ]|<\s*)([^\s;|&<]+\.sql)", command):
            text += "\n" + (Path(f).read_text(errors="ignore") if Path(f).is_file() else "")
        if re.search(DESTROYS, text, re.I) or re.search(r"\bdrop(db|user)\b", command):
            return "block", "data", "Destructive SQL on a server that other projects share. Write the statement, and let the owner run it."
    # Text handed to another shell is a command, so only then are quotes kept.
    plain = command if re.search(r"\b(ba|z)?sh\s+-\w*c\b|\beval\b", command) else re.sub(r"'[^']*'|\"[^\"]*\"", lambda m: m[0][1:-1] if " " not in m[0] else "Q", command)
    for decision, rules in (("block", BLOCK), ("ask", ASK)):
        for control, pattern, why in rules:
            if re.search(pattern, plain):
                return decision, control, why


def edit(path: str, text: str, root: str):
    path = path.replace(root.rstrip("/") + "/", "", 1) if root else path
    if re.search(BUILT, path):
        return "block", "built files", f"{path} is built from the source. Change the source instead."
    if re.search(SECRET, text) and not path.endswith("test_guard.py"):
        return "block", "secrets", "That looks like a real key or password. Keep it in .env, which is never committed."
    if "\u2014" in text or "\u2013" in text:
        return "block", "writing", "No em or en dashes. Use a comma, a full stop or 'to'. Code that must match one can write \\u2014."
    if path in GATED:
        return "ask", "gated file", f"{path} holds {GATED[path]}. Say what changes and which services it touches."


def main() -> int:
    try:
        event = json.load(sys.stdin)
        tool, given = event["tool_name"], event["tool_input"]
        if tool == "Bash":
            found = shell(given["command"])
        else:
            text = "\n".join([str(given.get(k) or "") for k in ("content", "new_string", "new_source")] + [str(e.get("new_string", "")) for e in given.get("edits") or []])
            found = edit(given.get("file_path") or given.get("notebook_path") or "", text, event.get("cwd", ""))
    except (ValueError, KeyError, TypeError) as e:
        print(f"The safety check could not read this action ({type(e).__name__}), so it was stopped.", file=sys.stderr)
        return 2
    if not found:
        return 0
    decision, control, why = found
    if decision == "block":
        print(f"Stopped ({control}). {why}", file=sys.stderr)
        return 2
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": f"{control}: {why}"}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
