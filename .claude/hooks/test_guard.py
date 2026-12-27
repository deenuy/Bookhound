"""Run with: python3 .claude/hooks/test_guard.py"""
import json
import subprocess
import sys
from pathlib import Path

GUARD = Path(__file__).with_name("guard.py")
KEY = "sk-" + "a1B2" * 8

BLOCK, ASK, ALLOW = "block", "ask", "allow"
SHELL = [
    (BLOCK, "git reset --hard HEAD~1"), (BLOCK, "git -C . reset --hard"), (BLOCK, "git push --force origin main"), (BLOCK, "git push -f"),
    (BLOCK, "git push origin +main"), (BLOCK, "git add -A"), (BLOCK, "git add . && git commit -m x"), (BLOCK, "git clean -fd"),
    (BLOCK, "rm -rf ~/.bookhound"), (BLOCK, "rm -rf ."), (BLOCK, "rm -fr *"), (BLOCK, "rm -r '/opt/homebrew/var/postgresql@17'"),
    (BLOCK, "psql bookhound -c 'DROP TABLE documents'"), (BLOCK, "psql -c \"delete from annotations\""), (BLOCK, "dropdb other_project"),
    (BLOCK, "brew services restart postgresql@17"), (BLOCK, "brew upgrade pgvector"), (BLOCK, "tailscale funnel 3000"), (BLOCK, "bash -c 'git reset --hard'"),
    (ASK, "git push -u origin main"), (ASK, "git push --force-with-lease"), (ASK, "git tag v0.4.0"), (ASK, "gh pr merge 3 --squash"), (ASK, "rm -r docs/old"),
    (ASK, "cd ai && uv run bookhound regenerate-embeddings"), (ASK, "infra/setup.sh"), (ASK, "make server"), (ASK, "cat .env"),
    (ALLOW, "git commit -m 'Explain why git reset --hard and git add -A are stopped'"), (ALLOW, "git add ai/bookhound/search.py .gitignore"), (ALLOW, "git tag --list"),
    (ALLOW, "psql bookhound -c 'SELECT count(*) FROM documents'"), (ALLOW, "make check"), (ALLOW, "make clean"), (ALLOW, "rm notes.txt"), (ALLOW, "cat .env.example"),
    (ALLOW, "brew services list"), (ALLOW, "cd ai && uv run bookhound status"), (ALLOW, "grep -rn 'DROP TABLE' db"), (ALLOW, "git checkout -b fix/reranker"),
]
FILES = [
    (BLOCK, "ai/bookhound/x.py", f"KEY = '{KEY}'"), (BLOCK, "web/lib.ts", "const API_KEY = 'abcdefghij0123456789'"), (BLOCK, "desktop/runtime/api/server.mjs", "x"),
    (BLOCK, "README.md", "Fast \u2014 and local"), (ASK, "db/schema.sql", "SELECT 1"), (ASK, "api/src/account.ts", "x"), (ASK, ".claude/hooks/guard.py", "x"), (ASK, ".env", "DEV_USER=local"),
    (ALLOW, "ai/bookhound/agent.py", "password = settings().model_api_key"), (ALLOW, "docs/DECISIONS.md", "A plain sentence."), (ALLOW, "ai/tests/test_pure.py", "assert True"),
]


def decide(event: object) -> str:
    r = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(event), capture_output=True, text=True)
    if r.returncode == 2:
        assert r.stderr.strip(), "a stop must say why"
        return BLOCK
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout.strip() else ALLOW


wrong = []
for want, command in SHELL:
    got = decide({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": "/repo"})
    wrong += [f"{command}: wanted {want}, got {got}"] if got != want else []
for want, path, text in FILES:
    for event in ({"tool_name": "Write", "tool_input": {"file_path": f"/repo/{path}", "content": text}, "cwd": "/repo"}, {"tool_name": "Edit", "tool_input": {"file_path": f"/repo/{path}", "new_string": text}, "cwd": "/repo"}):
        got = decide(event)
        wrong += [f"{event['tool_name']} {path}: wanted {want}, got {got}"] if got != want else []
if decide({"unexpected": True}) != BLOCK:
    wrong.append("an action that can not be read must be stopped")
print("\n".join(wrong) or f"Safety checks: {len(SHELL) + 2 * len(FILES) + 1} cases as expected")
sys.exit(bool(wrong))
