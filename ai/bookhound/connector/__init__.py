"""A read-only Model Context Protocol server, so that the owner's own AI tools can search the library.

This is the server side. `online/mcp.py` is a client, which calls Firecrawl. Here Bookhound answers.
Decision 37 in docs/DECISIONS.md says what it may and may not do, and docs/MCP-GUIDE.md says how to use it.
"""
