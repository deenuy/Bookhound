# Operations guide: Bookhound on a Mac mini

How to start, stop, restart and check the Bookhound services on the Mac mini, what happens when the Mac restarts, and what the health lines mean. The commands are in `infra/ctl.sh`, and `make` runs them. `docs/DECISIONS.md` (decision 34) says why they work this way.

## Cheat sheet

Run these from the checkout on the Mac mini, or from another computer with `BOOKHOUND_REMOTE` set (see the last section).

```
make server-status                  health of each part. Exit 0 fine, 1 degraded, 2 down, 3 stopped
make server-start                   start all, in order, each one checked before the next
make server-stop                    stop all. They stay stopped after a restart of the Mac
make server-restart                 restart all, one at a time
make server-start SERVICE=api       one service. Its dependency (ai for api) is started first
make server-restart SERVICE=ai      restart one service
make server-status JSON=1           the same health, as JSON for other tools
make server-test                    test the commands with throwaway agents (on a Mac). Touches no service
```

Services: `ollama`, `ai`, `api`, `web`, `worker`, and `stream` and `mcp` when the optional click stream and MCP connector are installed. Postgres is shown in the status, but no command here starts, stops or restarts it. It is shared with other projects.

Before the first use, `make server` installs the services (see the README). After an update, run `bash infra/services.sh` from the checkout, with Homebrew on the path: `PATH=/opt/homebrew/bin:$PATH bash infra/services.sh`. It rewrites the agents and restarts the Bookhound services, and it leaves Postgres alone. `make server` also runs the full set-up, with Homebrew and npm, so it is for a first install in a terminal.

## Daily use

- **Check in the morning:** `make server-status`. It prints one line for each part, and a reason for each line that is not fine.
- **After a change to the code:** `make server-restart`. The restart reads the agent files again, so a change to `infra/services.sh` takes effect.
- **One part is stuck:** `make server-restart SERVICE=worker`. Restarting one service does not restart the others.
- **Maintenance:** `make server-stop`, then do the work. Nothing answers on the ports until `make server-start`. Postgres keeps running.
- **Running a command twice** is harmless. A start of something that runs does nothing. A stop of something stopped does nothing.
- **Two commands at once:** the second one waits for the first, up to a minute, and then says who holds the lock. A lock left behind by a command that has ended is removed by the next command.

### Exit codes

| Code | Meaning | What to do |
| --- | --- | --- |
| 0 | Every required part is fine. Optional parts may be off. | Nothing |
| 1 | Degraded: something answers but a warning applies, such as a restart loop, swap in use, or a queue that has stopped | Read the reason under the line |
| 2 | Down: a required part does not answer, or Postgres does not, or the command cannot run now | Read the reason, and do what it says |
| 3 | Stopped on purpose: every service was stopped with `make server-stop` | Run `make server-start` when you want them back |
| 64 | A wrong name, or a wrong option | Use one of the names listed in the message |

## What happens when the Mac restarts

These facts were checked on the Mac mini on 27 December 2026, by reading its settings only:

- **FileVault is on.** Nothing starts until someone types the password at the startup screen. The Mac does not get past that screen by itself, so Bookhound and Postgres stay down until then.
- **Automatic login is off, and macOS does not offer it while FileVault is on.** After the startup screen, the login window waits for the account, unless the unlock also logs the account in. Test that once (see below) before relying on it.
- **Bookhound's services and Postgres are launch agents.** A launch agent starts at login, not at boot. So after the password is typed, Postgres and the Bookhound services start together.
- **The agents start in any order.** `ai` and `worker` wait for Postgres before they start, so a late database is not a crash loop. `api` and `web` start without waiting, and their own lines are fine once they answer. The `ai` line shows whether ai reaches the database. Nothing needs a manual step.
- **A service that crashes is started again by launchd** after about ten seconds. Repeated restarts show in the status as a warning, with the count.
- **Power failure:** the Mac is set to start again after a power cut (`autorestart` is on), but it stops at the FileVault screen until someone types the password.

### The choices for the owner

Nothing in this list has been changed on the Mac mini. Each one changes a security or system setting, so each is the owner's decision.

| Option | What happens at a restart | The risk |
| --- | --- | --- |
| A. Keep FileVault, type the password after each restart (today) | Bookhound comes back after the password, with no action from you | Down until someone is at the Mac. A power cut needs someone there |
| B. Keep FileVault, and restart planned restarts with `sudo fdesetup authrestart` | A planned restart does not need the password at the startup screen. Power cuts still wait | The password is typed into a terminal, and the command is run by hand. It is for planned restarts only. Test it once |
| C. Turn FileVault off, and turn on automatic login for this account | The Mac boots to a logged-in desktop, and everything starts without anyone | The disk is not encrypted. Whoever has the Mac can read the library, the notes and the reading history |
| D. Start the services at boot, as system daemons, with no login | Works without a login | Not recommended now. Ollama and Postgres here are per-user services. This needs root installs and a rewrite of the services, a large change |

Option A is what the Mac does now. Option C gives the most reliable restart and the weakest disk protection. Option B is the usual compromise for a Mac that stays in one place.

A login-time agent that starts missing services was not added. launch agents already start at login, restart crashed services, and wait for Postgres. A watchdog would also restart a service that someone stopped on purpose, unless it read the same stop record that launchd keeps. `make server-stop` already writes that record.

### Test the restart, once

Do this when you can sit at the Mac, after you have chosen an option above.

1. Run `make server-status`, and keep the output.
2. Run `make server-stop`, then restart the Mac from the Apple menu, and type the password at the startup screen if FileVault asks.
3. Wait two minutes. Run `make server-status`. Expect exit 3, "stopped on purpose". This shows that a stop survives a restart.
4. Run `make server-start`. Wait for it to finish, then run `make server-status`. Expect exit 0, or exit 1 for a warning you already know about.
5. Restart the Mac again, this time without stopping first. Wait two minutes, then run `make server-status`. Expect exit 0 once the password has been typed.
6. If the status is down after step 5, read the reason, and the last lines of `~/Library/Logs/bookhound/ai.log` and `worker.log`. A line "is waiting for Postgres" means Postgres came late, and it should clear by itself.

The tests in `infra/test_ctl.sh` cover the start, stop and restart commands, and the late database. They do not restart a Mac. Only this test does.

## What each health line means

Each line has a state word and an icon: `ok` (✓), `warn` (!), `down` (✗), `off` (○).

**Services** (required unless marked optional)

- **postgres** (never started here). `reachable` means the server answers on port 5432. The version is the one installed. If it is down, the line says to start it yourself with `brew services start postgresql@17`.
- **ollama.** Bookhound's own copy of Ollama, on port 11434. `answers` means its version API responds. The Ollama app is a different program.
- **ai.** `healthy, the database answers` means the Python service answers its health check and reaches Postgres. A `500` means the database check failed.
- **api.** `answers` means the Node service is running. It refuses a request that has no Tailscale login, with a JSON 403, by design. The check does not forge a login, so it cannot see ai. ai has its own line.
- **web.** The same check as api, through the web app. `answers, but the ai service does not` means api reports 503.
- **worker.** `reporting: <what it is doing>` means the worker wrote a heartbeat to the database in the last two minutes. `processing` may hold for longer, because one long document can take a while.
- **stream** (optional). Only when `NATS_URL` is set. It is off otherwise.
- **mcp** (optional). The read-only connector for other AI tools, on port 8600 unless `MCP_PORT` says otherwise. Only when `MCP_SERVER` is on. The check opens the port and sends nothing.
- **langfuse** (optional). Its health answer on port 3100. It is off when nothing answers, and that is fine unless Tailscale still publishes it, when it warns.

**Machine**

- **disk.** Free space on the disk that holds the checkout and the library. Warns below 10 GiB.
- **memory.** Swap in use. Warns at 80% or more, or when less than 10% of memory is free. Swap that stays high means the Mac is short of memory, and the services get slow.
- **serve.** Tailscale Serve must publish the web app on 443. Other entries belong to other projects, and are only counted. Warns when the web app is not on 443, or when the status cannot be read.
- **queue.** Documents waiting, ready and failed. Warns when work waits and there was no sign of work for 30 minutes, or when the models are not ready.
- **settings.** `.env` is present. The services read their settings from it, and nothing prints its values.

**Restarts.** A service shows `started N times since it was loaded`, when launchd has started it five or more times. This is a warning for a restart loop. `make server-restart SERVICE=x` starts the count again, so the count shows the history since the last restart.

## Troubleshooting

| You see | Do this |
| --- | --- |
| `Postgres is not answering` | Bookhound does not start Postgres, because other projects use it. Check it with `brew services list`, and start it with `brew services start postgresql@17`. Then run `make server-start` |
| `not installed. Run make server once` | Run `make server` in the checkout. It installs the agents |
| `it keeps exiting` | The last lines of the log are shown under the failure. Fix the cause, then `make server-restart SERVICE=name` |
| `did not become healthy within 60 s` | The port named in the message does not answer. The log lines show why. Fix it, then restart |
| `something else answers on port` | Another program holds the port. Find it with `lsof -nP -iTCP:4000 -sTCP:LISTEN`, then stop it or change the port in `.env` |
| `Another Bookhound command is running` | Wait for it. If the process named has gone, the next command removes the lock by itself |
| `The Tailscale command was not found` | Install Tailscale, or set `BOOKHOUND_TAILSCALE` to its path |
| `web is not on 443` | Run `bash infra/services.sh`. It adds the web app back to Serve, keeps the other entries, and restarts the Bookhound services |
| `waiting for models` | Run `make models`, or check Ollama, then the queue starts again |
| `nothing has changed for N min` | Run `make progress`, then `make server-restart SERVICE=worker` if it says stuck. A long scan does not cause this line, because every page counts as work |
| `This user has no login session` | Log in at the Mac, or run the command from a session on it. launchd cannot be reached without one |

The logs are in `~/Library/Logs/bookhound/`, one file for each service. The status shows the last lines with any credential masked, and it leaves out lines that may hold a secret. Read the full file when you need more.

## One database for the library, one for experiments

Bookhound uses the database that `DATABASE_URL` names, and a new installation calls it `bookhound`. On a computer that runs day and night, two databases are safer: `bookhound_prd` for the library, and `bookhound_dev` for anything that is tried out. A database administrator makes the second one, because the `bookhound` role can not create databases:

```sql
CREATE DATABASE bookhound_dev OWNER bookhound;
\connect bookhound_dev
CREATE EXTENSION IF NOT EXISTS vector;
```

The tables are made by Bookhound at its first start, from `db/schema.sql`, so both have the same schema. To try something, give the command another database and another folder for its files. `.env` stays as it is:

```bash
DATABASE_URL=postgresql://bookhound:your-password@127.0.0.1:5432/bookhound_dev \
DATA_DIR=$HOME/bookhound-dev/data LIBRARY_DIR=$HOME/bookhound-dev/books DUPLICATES_DIR= \
LANGFUSE_TRACING_ENVIRONMENT=dev uv run bookhound process-documents
```

`LANGFUSE_TRACING_ENVIRONMENT` keeps the traces of experiments apart from real use.

### Rename the library's database

1. Stop everything that is connected: `make server-stop SERVICE=worker`, then the same for `web`, `mcp`, `api` and `ai`. Postgres keeps running.
2. As the administrator, in the database `postgres`: `ALTER DATABASE bookhound RENAME TO bookhound_prd;`. It refuses while a program is connected, and changes nothing then.
3. Change the name at the end of `DATABASE_URL` in `.env`, and run `make server-start`.

Projects that use the MCP connector need no change. They know an address and a credential, and never the name of the database. Only a program with its own database login has to be told the new name.

## Other computers

From a Mac that is not the server, set `BOOKHOUND_REMOTE` to the server's login and address, in your shell, not in a file of the repository. Then the same commands run on the server, over ssh, in the folder `bookhound` in its home folder:

```
export BOOKHOUND_REMOTE=user@server-address
make server-status
```

Set `REMOTE_DIR` to use another folder. The server must have this version of `infra/ctl.sh`, and key-based ssh login. ssh runs with `BatchMode`, so it never asks for a password and waits.

## What these commands never touch

- **Postgres.** Never started, stopped, restarted, upgraded or configured. It is shared with other projects. The status reads it, and a start refuses to run while it is down.
- **Colima, Docker and the Vespa container.** Not started, stopped or read. Langfuse's port is checked, and nothing else about it.
- **Tailscale Serve.** The only change is `bash infra/services.sh`, which adds the web app on 443 when it is missing, and never resets or removes other entries. No command here turns on Funnel, and no port other than Bookhound's is published.
- **The library and the database.** No file in the library, the `.env` file or the database is read for its contents or changed.
- **Ollama models** and the Ollama app.
- **Privileges.** No command runs `sudo`. Every command runs as the account that owns the agents.
- **Network exposure.** Bookhound's services listen on 127.0.0.1 only, as before.
