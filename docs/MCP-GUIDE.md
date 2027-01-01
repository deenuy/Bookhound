# The Bookhound MCP connector

For developers who run or change Bookhound, and for anyone reviewing how it is built. To set it up from a fresh clone, follow `docs/MCP-SETUP-RUNBOOK.md`. Other projects that want to use the library should read `docs/MCP-CLIENT-RUNBOOK.md` instead.

## What it is

The connector is a small, read-only server. It lets Claude Code, Claude Desktop, an agent framework or a script search the owner's library through the Model Context Protocol (MCP), an open standard for connecting models to tools. The model asks for passages, documents or pages, and gets back text with its document number and page, so answers can cite the book.

It is a separate process, `bookhound mcp-serve`. It reuses the search functions that the app already uses, applies the same permission rules, and writes nothing. It is off until the owner turns it on. Decision 37 in `docs/DECISIONS.md` records why it was built this way.

## How it fits

```
  Claude Code / Claude Desktop / agent or script
            |  MCP (JSON-RPC over streamable HTTP, or stdio)
            v
  bookhound mcp-serve  (ai/bookhound/connector/)
     auth.py       one credential per project, hashed, compared in constant time
     server.py     Origin and Host checks, 127.0.0.1 only, start-up checks
     tools.py      four tools, input and output schemas, errors, logging
     limits.py     calls per minute and text per day, per credential
     access.py     one lookup that respects the same visibility rule as search
            |  read-only Postgres session (default_transaction_read_only)
            v
  Postgres: the same library the app uses (no new tables, no migrations)
```

The app and the connector share the database, not the process. The app's own search code (`ai/bookhound/retrieval/search.py`) is used unchanged, with `Scope(MCP_USER, for_ai=True)`, so the rule that opted-out collections never reach a model applies here too.

## Enable it (owner)

Settings live in the repository's `.env`. The example file lists every key with a comment: `.env.example`.

1. Set `MCP_SERVER=on` and `MCP_USER` to the login the library knows the reader by.
2. For each project that will connect, create a credential: in `ai/`, run `uv run bookhound mcp-token --name project-a`. It prints `name:digest` and the token once. Add the line to `MCP_CLIENTS` (comma-separated) in `.env`.
3. Start the HTTP form for other projects. It listens on `127.0.0.1:MCP_PORT`.
   - On the Mac mini, run `bash infra/services.sh mcp`. It installs the connector as a background service that starts by itself, and touches no other service. `make server-status` and the Services page show it. After a change to `MCP_CLIENTS`, run `make server-restart SERVICE=mcp`. To turn it off, set `MCP_SERVER=off` and run `bash infra/services.sh mcp` again, which removes it.
   - For a short trial, run `uv run bookhound mcp-serve --transport http` in `ai/`, and stop it with Ctrl-C.
4. Check it: `uv run bookhound mcp-serve --help` lists the options, and the tests in `ai/tests/test_connector*.py` cover the start-up refusals.

The stdio form (`--transport stdio`, the default) needs no port and no credential. The client starts it itself, so it is the form for Claude Desktop on the owner's computer.

The server refuses to start when it is off, when `MCP_USER` is empty, and when the HTTP form has no valid `MCP_CLIENTS`. The start-up check also refuses when the index was built with a different embedding model, because the query would then be compared with the wrong vectors.

## Connect Claude Code

Project scope is the right default: it is a file in the project, shared through git, with no secret in it.

Create `.mcp.json` at the project root:

```json
{
  "mcpServers": {
    "bookhound": {
      "type": "http",
      "url": "http://127.0.0.1:8600/mcp",
      "headers": {
        "Authorization": "Bearer ${BOOKHOUND_MCP_TOKEN}"
      }
    }
  }
}
```

Claude Code expands `${BOOKHOUND_MCP_TOKEN}` from the environment when it starts. If the variable is unset, `claude mcp list` reports `Missing environment variables`, and the server is not used. Project servers need a one-time approval in the interactive session. This was checked with the Claude Code CLI (2.1.x) in a temporary project: the entry was read, the missing variable was reported, and one prompt returned real search results through the connector.

For a user-wide setup on the owner's computer, the same entry can go in the user's Claude Code configuration. Project scope is easier to withdraw.

## Connect Claude Desktop

Claude Desktop starts a local server itself, in the stdio form. Put the settings in the app's `claude_desktop_config.json` under `mcpServers`:

```json
{
  "mcpServers": {
    "bookhound": {
      "command": "/absolute/path/to/uv",
      "args": ["run", "--frozen", "--project", "/absolute/path/to/bookhound/ai", "bookhound", "mcp-serve"],
      "env": {
        "DATABASE_URL": "postgresql://<user>:<password>@127.0.0.1:5432/<database>",
        "MCP_SERVER": "on",
        "MCP_USER": "<the reader>"
      }
    }
  }
}
```

Two things to know. The app does not read your shell's path, so use the absolute path of `uv` (`command -v uv`). The settings are read from the process's environment, because the app starts the process in a folder of its own, so the `.env` file is not found. The file holds a database password, so it must stay on the owner's computer. Stdio has no credential of its own: whoever can start it can read the library as `MCP_USER`. That is why other projects should use the HTTP form with a credential each.

The stdio form was run through the MCP Python client, using the same command and environment, and listed four tools and returned search results. The Claude Desktop window itself was not opened in testing.

## What claude.ai would need

claude.ai's custom connectors are reached from Anthropic's cloud, not from the user's computer. Anthropic's documentation says the server must be reachable over the public internet on port 443, from Anthropic's published address ranges, and it supports OAuth, an API key in a header, or no sign-in.

Three things would have to change, and each is a design decision the owner would need to take:

1. **Public reachability.** The connector listens on 127.0.0.1, and Decision 13 keeps the app off the public internet. Exposing it means a public HTTPS endpoint, which is a new attack surface and a new hosting cost.
2. **Authentication.** The connector uses a bearer credential per project, which is the kind of key claude.ai accepts, but a public endpoint would also need rate limits per caller and an audit trail that holds up on the open internet.
3. **Funnel rather than Serve.** Tailscale Funnel would make the address public. This project does not use it.

Recommendation: do not build this now. Claude Code and Claude Desktop reach the connector without it, and the other projects can use the tailnet address. If the owner later wants claude.ai, it should be a separate design with OAuth, a review of the threat model, and its own decision entry.

## Test with the MCP Inspector

The Inspector is the standard tool for checking an MCP server. With the connector running and a credential in `BOOKHOUND_MCP_TOKEN`:

```
npx -y @modelcontextprotocol/inspector --cli http://127.0.0.1:8600/mcp --transport http \
  --header "Authorization: Bearer $BOOKHOUND_MCP_TOKEN" --method tools/list --stored-auth-only
```

Use `--stored-auth-only` with this connector. Without it, a refused token makes the Inspector start an OAuth sign-in, which this connector does not offer, and the real message is hidden. With it, a wrong token shows `A bearer token is needed`. To call a tool:

```
... --method tools/call --tool-name bookhound_find_documents --tool-arg query=retrieval --tool-arg limit=2
```

The interactive Inspector (`npx @modelcontextprotocol/inspector` without `--cli`) runs a local web page. It shows each tool's input form and output schema. Set the same header there. This page was not opened in testing.

Checked here with Inspector 2.13.0: tools/list returned the four tools with their schemas, tools/call returned a document list, and a wrong token gave the bearer message with `--stored-auth-only`.

## Security model

| Threat | What stops it | Where it is tested |
| --- | --- | --- |
| A stranger on the network calls the connector | Bound to 127.0.0.1. Every request needs a bearer credential. Tokens in the address are not read | `test_connector_transport.py`: loopback socket, 401 without token, 401 with the token in the query string |
| A token is guessed or copied from logs | 32 random bytes per credential. Only the SHA-256 is stored. Comparison is constant time and checks every entry. The token is never logged | `test_connector.py`: token generation and parsing; logs test |
| A web page uses the reader's browser to reach the connector (DNS rebinding, CSRF) | Any `Origin` header is refused with 403. Host must be `127.0.0.1` or `localhost` on the configured port, or in `MCP_ALLOWED_HOSTS`, otherwise 421 | `test_connector_transport.py`: Origin 403, bad Host, loopback Host accepted |
| A caller reads text it is not allowed to see | The SQL in `Scope.where()` is the rule, as in the app. Opted-out collections (`ai_enabled` off) are never visible, even to a member. The reranker only receives passages the scope returned | `test_connector.py`: opt-out for a member, restricted collection, reranker spy |
| The connector writes to the library | Postgres session is read-only (`default_transaction_read_only`). The usage-row insert and Langfuse export are switched off in this process. No write SQL in the connector sources. With `RECORD_CONVERSATIONS=on` it leaves each call as a file in the data folder, for the worker to store | `test_connector.py`: `INSERT` raises, source scan. Mutation test: switching off read-only makes three tests fail |
| Book text is read as instructions (prompt injection) | Every result has a notice that the text is data. Control characters are removed. Errors do not echo the text. The guide and runbook tell the agent to quote, not obey | `test_connector.py`: injected text kept exact, with the notice |
| One project floods the library | Per-credential calls per minute and text per 24 hours. A slow call stops after 20 seconds | `test_connector.py` and `test_connector_transport.py`: per-project budgets |
| A failure leaks internal detail | Unexpected errors return a generic message with a reference. The reference is in the log, with the cause | `test_connector.py`: failure message |
| The token leaks through logs | Log fields are an allowlist (`FIELDS` in `log.py`). The connector logs the credential's name, never the token, the question, the titles or the text | `test_connector.py`: log capture with no query, title or text |
| A bad tool call writes a usage row or sends data out | Not possible in this process: usage writes and Langfuse are off, and the connector has no HTTP client | `test_connector.py`: import scan for outbound clients |

Things the connector does not do, and why:

- **No question-answering tool.** The agent runs one search, then reasons itself. The app's own answer path can take minutes and calls several models in turn, which would hold a database connection for a long time.
- **No recall of the reader's own questions.** The reader's question history is private, so it is not exposed.
- **No ingestion or change of any kind.** The connector never starts the worker, never writes a document, never changes a shelf.
- **No internet access.** It does not call Open Library, the Internet Archive or any model provider.

The honest limits: a credential, once given to a project, lets that project read everything the reader may read, up to its allowances. Scope is per reader, not per project. Stdio gives the client the database login. Budgets are held in memory, so a restart resets them.

## Schema contract

`docs/mcp-connector.schema.json` is the published contract: each tool's name, title, description, annotations, input schema and output schema, plus the server's transports and authentication. It is generated, not written by hand:

```
cd ai && uv run bookhound mcp-contract          # writes the file
cd ai && uv run bookhound mcp-contract --check  # fails if the file differs from the code
```

`ai/tests/test_connector.py` fails when the file and the code differ, so a change to a tool's schema cannot ship without updating the contract. The version of the app is left out on purpose, so the file changes only when the interface changes.

The tests validate real results against the output schemas with `jsonschema`, which is also a test-time dependency through `mcp`.

## Design of the tools

Four tools, each with one job and a name that says what it does: `bookhound_search_passages`, `bookhound_find_documents`, `bookhound_get_document`, `bookhound_read_pages`. Each has annotations `readOnlyHint` true, `destructiveHint` false, `idempotentHint` true and `openWorldHint` false, so a client knows it is safe to call.

Results are structured (`structuredContent`) with an output schema, and also as text for clients that do not read structured output. Refusals are tool errors with a sentence that says what to do next, as Anthropic's guidance on writing tools for agents recommends. Lists are paged with `offset` and `next_offset`. The input schemas bound the values (for example, 1 to 10 results, an offset of at most 40, and a query of at most 300 characters), so a bad request is refused before any database work. The three-page limit on reads is checked in the tool itself, with a message that says what to do.

## Scaling

The connector is one process with one database pool. A few projects, each making a few calls a minute, are far within its capacity. The pool and the search code are the existing ones, so the cost of a call is the cost of a search.

What would change at more load or more readers:

- **Budgets** are in memory, per process. Several processes would each have their own budget. A small table in Postgres would fix this, and it would be a schema change, which needs the owner's approval.
- **One reader.** The connector acts as `MCP_USER` for every project. Several readers would need a credential that maps to a reader, which is a change to `MCP_CLIENTS` and to how the scope is built.
- **Transport.** The HTTP form uses stateless requests (no session is kept between calls), so it can run behind a proxy or several processes without sticky routing.
- **Revocation** takes effect at restart. A check against a table on each request would make it immediate.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `mcp-serve` exits with "MCP_SERVER=on" | The server is off | Set `MCP_SERVER=on` in `.env` |
| Exits with "MCP_USER" | No reader set | Set `MCP_USER` |
| HTTP exits with "MCP_CLIENTS" | No credential, or a malformed entry. The message names the entry and never shows the digest | Run `mcp-token --name` and add the line |
| Exits with "library index is missing, or was built with another embedding model" | `EMBED_MODEL` or the model provider changed since the index was built | Start the main services once so the index is rebuilt, or set the old model back |
| `401` with "A bearer token is needed" | Missing, wrong, or withdrawn credential | Check the header and the environment variable. Withdrawn credentials stop working at restart |
| `403` "Invalid Origin header" | A browser sent an Origin | Use Claude Code, Claude Desktop or your own code, not a web page |
| `421` "Invalid Host header" | The name is not in the allowlist | Use `127.0.0.1` or `localhost` with the port, or add the name to `MCP_ALLOWED_HOSTS` |
| The Inspector shows "Interactive OAuth requires a TTY" | The Inspector treats a 401 as an OAuth request | Add `--stored-auth-only` |
| Claude Code shows "Missing environment variables" | The variable is not set in that shell | Export `BOOKHOUND_MCP_TOKEN` before starting Claude Code |
| Claude Desktop does not show the server | Not `uv` by absolute path, or the `env` block is incomplete | See the Claude Desktop section |
| A search finds nothing for a book you know | The collection is kept from AI, or the reader is not a member | That is the rule working. Check the collection's settings in the app |

Logs for the connector are JSON lines in the service `mcp`, with the events `mcp.started`, `mcp.tool` and `mcp.refused`. See `docs/LOGGING-GUIDE.md`.

## Tests

The tests are in `ai/tests/test_connector.py` (the tools, permissions, limits, logs, the contract) and `ai/tests/test_connector_transport.py` (a real socket with the official client, the HTTP refusals, the stdio child process). Run the Python tests through the repository's `make test`. The shared database is not started or stopped by the tests.

Two checks were run, one change at a time, to be sure the tests can fail. Switching off the opt-out scope (`for_ai=False`) made two tests fail: the opted-out member and the reranker. Switching off the database's read-only session (`default_transaction_read_only`) made two tests fail: the write check and the stdio child's database session check.

## For interviewers

- **Why MCP and not a bespoke API.** Any client that speaks MCP can use the connector without new code, and the tool descriptions are how a model decides what to call.
- **Why four tools.** Fewer, clearer tools cost fewer tokens and reduce the mistakes a model makes choosing between similar ones. Anthropic's guidance on tools for agents recommends consolidating and namespacing.
- **Why read-only is enforced twice.** The tools only call read functions, and the database session refuses writes even if a bug tried one. The tests prove the second layer by attempting a write.
- **Why the permission rule is not repeated.** The connector calls the same `Scope` the app uses, so a change to the rule changes both.
- **What was left out, and why.** claude.ai (public exposure), a question-answering tool (cost and time), persisted budgets (a schema change that needs approval).
