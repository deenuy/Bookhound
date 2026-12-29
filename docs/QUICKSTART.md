# Quickstart: from nothing to a running app

Three commands and one yes. You need a Mac with [Homebrew](https://brew.sh), or Ubuntu or Debian. On Windows, see [the last section](#windows).

## 1. Get it running

```bash
git clone https://github.com/deenuy/Bookhound.git
cd Bookhound
./setup.sh --demo
```

This sets up the app with a sample library. It downloads no models. Your browser opens **http://localhost:3000** when it is ready.

**What you see, in this order**

| | The script shows | You do |
| --- | --- | --- |
| 1 | Every part, the version you have, the version it would install, and its known CVEs | Look |
| 2 | The numbered steps it is about to take | Type `y` |
| 3 | One line for each step, with the time it took | Wait |
| 4 | The check: database, vectors, ingestion, search and an answer | Every line says `ok` |
| 5 | The commands to start the app, and a prompt for a coding agent | Keep them |

To look first and change nothing: `./setup.sh --check`.

**How to read the CVE column.** `C(0)  H(2)  M(5)  L(1)` means no critical, two high, five medium and one low known vulnerability in exactly that version, from [OSV.dev](https://osv.dev). `?` counts those without a level. A dash means that nobody could answer, which is not the same as zero. Only the names and versions of public packages are sent. Many of these faults need something that Bookhound does not do, so read a number as a reason to look, not as proof of a hole. `make audit` names the packages.

**What it leaves alone.** A program that is there already is kept, and never upgraded. If PostgreSQL runs on your computer, Bookhound adds its own databases to it and touches no other. The script removes nothing and can be run again at any time.

## 2. See that it works

```bash
make verify
```

It reads the sample documents in and uses them. Each line is something that was done, not a setting that was looked at:

| Line | What it proves |
| --- | --- |
| Database | PostgreSQL answers, and the tables are there |
| Vector store | pgvector calculates a distance, and it is right |
| Ingestion | Documents went through the whole pipeline |
| Vector index | Every passage has a vector, and the index over them is built |
| Search by words | A known phrase finds its page |
| Search by meaning | A question finds its page through the vectors alone |
| Ask | A question is answered, with the page it came from |

The sample library uses simple built-in vectors, so this proves that the path works and not how good the models are. `make verify MODELS=1` also asks your real models, once you have them.

## 3. Use your own library

```bash
./setup.sh --models                    # adds Ollama and downloads the models, several GB
make start                             # opens the app
make add FOLDER="/path/to/my/books"    # in a second terminal
```

[Add documents](ADD-DOCUMENTS-RUNBOOK.md) says what happens to them. 16 GB of memory is comfortable, and with less a smaller chat model is chosen.

## 4. Or let a coding agent do it

Open the folder in your coding agent and paste this:

```text
Set up and run Bookhound from this folder. Read AGENTS.md first and keep its rules.
1. Run ./setup.sh --check. Show me the parts, their versions and their CVE counts, and wait for my yes.
2. Run ./setup.sh --yes. If a step fails, read .dev/logs/setup.log, fix the cause and run it again. Never stop, restart or upgrade a PostgreSQL that is already running.
3. Run make verify. Every line must say ok.
4. Run make demo in the background, open http://localhost:3000, search for "rank fusion" and tell me what you see.
```

## Every day

| I want to | Command |
| --- | --- |
| Start with my library | `make start` |
| Start with the sample library | `make demo` |
| Stop | Ctrl-C, or `make stop` from another terminal |
| See what runs, and how far the library is | `make status` |
| See the parts, versions and CVE counts again | `make components` |
| Get the newest version | `git pull`, then `make start` |
| See all commands | `make` |

## When something is wrong

| You see | Do |
| --- | --- |
| A step says `FAIL` | The end of the log is printed below it, and all of it is in `.dev/logs/setup.log`. Fix the cause and run `./setup.sh` again. Finished steps are quick |
| Homebrew or Apple's command line tools are missing | Run the command that the script names. They ask for your password, so the script leaves them to you |
| No Postgres answers | On a Mac `brew services start postgresql@18`, or the version that `brew services list` shows, on Ubuntu `sudo service postgresql start` |
| This server does not offer pgvector | Your PostgreSQL came from somewhere else. Add pgvector to it, or name the `bin` folder of one that has it: `PG_BIN=/path/to/bin ./setup.sh` |
| Port 3000 is used | Close the other program, or set another `WEB_PORT` in `.env` |
| A model did not answer | `make models` |
| Everything is odd after an update | `make clean-start`. It keeps your settings, database and library |

Still stuck? [Open an issue](https://github.com/deenuy/Bookhound/issues) with the last lines of the log. Look through them first: they can hold folder names.

## Windows

In PowerShell. Bookhound runs in the Linux that Windows offers (WSL 2), and you use it in your normal browser.

```powershell
git clone https://github.com/deenuy/Bookhound.git
cd Bookhound
powershell -ExecutionPolicy Bypass -File setup.ps1 -Demo
```

Windows may have to turn that Linux on and restart. Run the last line again after that.

**Next:** [the architecture in pictures](ARCHITECTURE-AT-A-GLANCE.md) · [add documents](ADD-DOCUMENTS-RUNBOOK.md) · [contribute](../CONTRIBUTING.md)
