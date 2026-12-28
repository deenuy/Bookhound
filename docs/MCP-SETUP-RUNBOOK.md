# Set up the MCP connector: a runbook from a fresh clone

This is for anyone who has cloned Bookhound and wants their own AI tools to search their own library: Claude Code, Claude Desktop, an agent framework or a script. You need no knowledge of the code. The connector uses the Model Context Protocol (MCP), an open standard that connects models to tools.

When you finish, a tool of yours can find books by title, author or topic, search inside them, list chapters, and read pages with a page number to cite. It can not change anything.

This repository holds code only. Your books, the database, the settings and the tokens stay on your computer, and `.gitignore` keeps `.env` and the data folders out of git.

| Step | What you do |
| --- | --- |
| 1 | Get a library to search |
| 2 | Turn the connector on |
| 3 | Make a credential for each project |
| 4 | Start it |
| 5 | Test it |
| 6 | Connect your AI tool |
| 7 | Keep it running |

## Before you start

- **Bookhound works on this computer.** Follow "Quick start on a Mac" in the [README](../README.md), or "Try it without any models" for a sample library. The second one also works on Linux.
- **uv** is installed. Bookhound uses it for Python.
- **Port 8600** is free. `MCP_PORT` in `.env` changes it.

Think about where the text goes. The connector sends passages from your books to the program that asks, and that program gives them to its model. If the model runs in the cloud, those passages leave your computer. A collection can be kept out of this altogether:

```bash
cd ai && uv run bookhound set-collection "Client matters" --no-ai
```

## 1. Get a library to search

Add a folder on the Add page, or use the sample library from the README. Then check that something is ready. Run every command from the `ai/` folder of the repository, unless a step says otherwise:

```bash
uv run bookhound status
```

Books that are identified can be found by title, author and topic. Search inside a book needs it to be `ready`, which takes longer.

## 2. Turn the connector on

Add these lines to `.env` in the repository's root folder. If the names are there already, change their values:

```
MCP_SERVER=on
MCP_USER=you
```

`MCP_USER` is the reader whose library is shown. Use the login Bookhound knows you by: the value of `DEV_USER` when you run it on your own computer, or your Tailscale login, such as `you@example.com`, on a server.

## 3. Make a credential for each project

Each project gets its own, so that you can withdraw one without touching the others. This keeps the token off the screen and out of the shell history. Replace `my-project` in every line:

```bash
umask 077; mkdir -p ~/bookhound-tokens
uv run bookhound mcp-token --name my-project > ~/bookhound-tokens/new
grep -oE 'my-project:[0-9a-f]{64}' ~/bookhound-tokens/new
sed -n 's/^Token for .*: //p' ~/bookhound-tokens/new | tr -d '\n' > ~/bookhound-tokens/my-project.txt
rm ~/bookhound-tokens/new
```

The third line prints an entry such as `my-project:3f1c...`. It is a hash and not the token. Put it in `.env`, and separate several entries with commas:

```
MCP_CLIENTS=my-project:3f1c...
```

## 4. Start it

```bash
uv run bookhound mcp-serve --transport http
```

It listens on `http://127.0.0.1:8600/mcp`, for programs on this computer only. Leave it running and open a second terminal for the next step. Ctrl-C stops it.

## 5. Test it

In `ai/`, ask for the list of tools with the token, then without it:

```bash
curl -s http://127.0.0.1:8600/mcp -H "Authorization: Bearer $(cat ~/bookhound-tokens/my-project.txt)" \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | grep -oE '"name":"bookhound_[a-z_]+"'
```

You should see four names: `bookhound_search_passages`, `bookhound_find_documents`, `bookhound_get_document` and `bookhound_read_pages`. The same command without the `Authorization` header prints nothing, because the request is refused.

Now a real search. Change the words to a topic you have:

```bash
curl -s http://127.0.0.1:8600/mcp -H "Authorization: Bearer $(cat ~/bookhound-tokens/my-project.txt)" \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"bookhound_find_documents","arguments":{"query":"retrieval","limit":3}}}'
```

The answer holds `document_id`, `title`, `authors`, `year` and `topics` for each book.

## 6. Connect your AI tool

Claude Code, in the folder of your other project. Create `.mcp.json`. It holds no secret, so it can be committed:

```json
{
  "mcpServers": {
    "bookhound": {
      "type": "http",
      "url": "http://127.0.0.1:8600/mcp",
      "headers": { "Authorization": "Bearer ${BOOKHOUND_MCP_TOKEN}" }
    }
  }
}
```

Then start it with the token in the environment, and approve the server when it asks:

```bash
BOOKHOUND_MCP_TOKEN="$(cat ~/bookhound-tokens/my-project.txt)" claude
```

Ask: "Which books do we have on retrieval? Give title, author and one line on each."

For everything else, give the other project the [client runbook](MCP-CLIENT-RUNBOOK.md) and the [JSON Schema](mcp-connector.schema.json). The runbook has the set-up for Claude Desktop, the Claude Agent SDK, LangChain and plain Python, an example for each kind of search, and a prompt that a coding agent can follow to connect by itself.

When the other project has stored the token in its own secret settings and you have saved it in a password manager, delete the file:

```bash
rm ~/bookhound-tokens/my-project.txt
```

### From another computer

The connector never listens on the network. An SSH tunnel is the simplest safe way in. Run this on the other computer and leave it open:

```bash
ssh -N -L 8600:127.0.0.1:8600 you@your-server
```

The address there is then the same, `http://127.0.0.1:8600/mcp`. Do not put the connector on the public internet.

## 7. Keep it running

**On a Mac that runs Bookhound's background services** (installed by `infra/setup.sh`), from the repository's root folder:

```bash
bash infra/services.sh mcp
```

This installs the connector as a service that starts when you log in, and touches no other service. `make server-status` and the Services page show it.

**Elsewhere**, let your own process manager, such as systemd, run the command from step 4 in the `ai/` folder. Bookhound has no ready-made service file for Linux yet.

| To do this | Do that |
| --- | --- |
| Add a project | Step 3, then restart the connector |
| Withdraw a project | Remove its entry from `MCP_CLIENTS`, then restart the connector |
| Restart it as a service | `make server-restart SERVICE=mcp` |
| Change how much a project may read | `MCP_CALLS_PER_MINUTE` and `MCP_DAILY_TEXT_LIMIT` in `.env`, then restart |
| Turn it off | `MCP_SERVER=off` in `.env`, then `bash infra/services.sh mcp`, which removes the service |

## If it does not work

| You see | Do this |
| --- | --- |
| "The connector is off" | Set `MCP_SERVER=on` in the `.env` of the repository's root folder |
| "Set MCP_USER" or "Set MCP_CLIENTS" | Step 2 or step 3 is not finished |
| "library index is missing, or was built with another embedding model" | Start Bookhound once with `make start`, then try again |
| "address already in use" | Another program has the port. Set `MCP_PORT` in `.env`, and change the address in your tool too |
| `A bearer token is needed` | The token is missing or wrong, or the connector was not restarted after `MCP_CLIENTS` changed |
| Books are found, but no passages | The books are not read in full yet. See `uv run bookhound status` |
| Nothing is found at all | The library is empty, the collection is kept from AI, or `MCP_USER` may not see it |

More causes are in the [connector guide](MCP-GUIDE.md), which also explains the design and the security model.

## Help and changes

Questions and bug reports are welcome. [SUPPORT.md](../SUPPORT.md) says where, and [CONTRIBUTING.md](../CONTRIBUTING.md) how to change the code. Report a security problem privately, as [SECURITY.md](../SECURITY.md) describes. Never paste a token, a `.env` file or text from your books into an issue.
