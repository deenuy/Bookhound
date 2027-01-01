from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

EMBED_DIMS = 1024  # fixed by the schema, deliberately not configurable

DOC_TYPES = ["book", "paper", "article", "report", "slides", "email", "other"]

# A closed list keeps facets stable. An open vocabulary would drift to thousands of near-duplicates.
TOPICS = {
    "Search and retrieval": ["search", "retrieval", "index", "bm25", "ranking", "query"],
    "Recommender systems": ["recommender", "recommendation", "collaborative filtering", "co-read"],
    "Language models": ["language model", "llm", "transformer", "prompt", "attention"],
    "Agents": ["agent", "agentic", "tool use", "planning", "orchestration"],
    "Evaluation": ["evaluation", "evals", "benchmark", "metric", "error analysis"],
    "Machine learning": ["machine learning", "training", "neural", "gradient", "classifier"],
    "Data engineering": ["pipeline", "warehouse", "streaming", "etl", "ingestion", "data platform"],
    "Databases": ["postgres", "database", "sql", "transaction", "storage engine"],
    "Distributed systems": ["distributed", "consensus", "replication", "latency", "queue"],
    "Software engineering": ["software", "refactoring", "testing", "architecture", "code review"],
    "Cloud and infrastructure": ["cloud", "kubernetes", "deployment", "terraform", "network"],
    "Security and privacy": ["security", "privacy", "encryption", "threat", "authentication"],
    "Computer vision": ["vision", "image", "ocr", "document layout"],
    "Product and leadership": ["leadership", "management", "strategy", "organisation", "team"],
    "Mathematics and statistics": ["probability", "statistics", "theorem", "linear algebra"],
    "Business and finance": ["market", "finance", "investment", "revenue", "economics"],
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    database_url: str = "postgresql://bookhound:bookhound@127.0.0.1:5432/bookhound"
    library_dir: str = ""   # added once on first start. More folders are added in the app
    duplicates_dir: str = ""  # extra copies are moved here. Empty: every file stays where it is
    local_key: str = ""     # set by the desktop app. Requests without it are refused
    data_dir: Path = Path.home() / ".bookhound"

    model_provider: str = "openai_compatible"
    model_base_url: str = "http://127.0.0.1:11434/v1"
    model_api_key: str = "ollama"
    chat_model: str = "qwen3.5:9b"
    vision_model: str = "qwen3.5:9b"
    reasoning_effort: str = "none"
    embed_base_url: str = "http://127.0.0.1:11434/v1"
    embed_model: str = "qwen3-embedding:0.6b"
    vision_mode: str = "uncertain"
    ocr_model: str = ""     # reads scanned pages, always checked against the classical engine. Empty: the classical engine alone
    rerank_model: str = ""
    answer_mode: Literal["blocks", "prose"] = "blocks"  # typed blocks, such as a table or a list of books, or running text as before
    follow_ups: bool = True  # after an answer, suggest what to ask next. One more model call, made after the answer is shown
    personalise_ask: bool = False  # readers may say how they like to be answered. Off until an eval shows that answers stay as well supported
    books_only: bool = False  # the first step turns away what no book can answer, such as a share price, before anything is searched
    feature_warmth: bool = False  # a friendly line before and after each answer, written by code. Needs PERSONALISE_ASK, where a reader can turn it off
    feature_persona_agents: bool = False  # the agents of the question box: the interview coach and the executive advisor. Needs ANSWER_MODE=blocks
    quality_leave_out: str = ""  # test searches that the figures on the Quality page leave out, as from/to in ISO time, comma-separated. Nothing is deleted
    record_conversations: bool = False  # what each conversation searched, found, cited and sent out, and how it ended: record.py
    record_keep_days: int = 0  # details of that record older than this are deleted. 0 keeps them for ever
    judge_model: str = ""   # reads finished answers when the computer is free, and says whether they are right. Best from another family than CHAT_MODEL. Empty: off
    min_similarity: float = 0.5  # vectors always have a nearest neighbour, relevant or not. Fits EMBED_MODEL above, so tune it with evals after a change
    decision_base_url: str = "http://127.0.0.1:11434"
    decision_model: str = ""
    decide_yes_at: float = 1.01   # out of range on purpose: nothing is accepted until thresholds are measured
    decide_no_at: float = -0.01

    # Find books online. Off until the owner turns it on, and only the words typed by a reader leave this computer.
    online_search: bool = False
    online_sources: str = "openlibrary,internet_archive"  # firecrawl is listed here only when it is set up
    web_search_mcp_url: str = ""               # searxNcrawl, for example http://127.0.0.1:9555/mcp. Used when `web` is in ONLINE_SOURCES
    searxng_url: str = ""                      # asked directly when the MCP server does not answer, for example http://127.0.0.1:8080
    web_search_key: str = ""
    web_search_engines: str = "duckduckgo"     # what SearXNG may ask. Empty leaves it to SearXNG
    online_contact: str = ""     # added to the User-Agent when a source asks for one. Empty by default
    firecrawl_mcp_url: str = ""  # hosted: https://mcp.firecrawl.dev/v2/mcp. Self-hosted: the address of your own server
    firecrawl_api_key: str = ""

    # The MCP connector: read-only search of this library for the owner's own tools. Off until MCP_SERVER=on.
    mcp_server: bool = False
    mcp_user: str = ""              # the reader whose library the connector shows. Required when on
    mcp_clients: str = ""           # one credential per project, as name:SHA-256, comma-separated. `bookhound mcp-token --name` makes one
    mcp_port: int = 8600            # HTTP form only. It always listens on 127.0.0.1
    mcp_allowed_hosts: str = ""     # extra Host values, comma-separated, for a name that Tailscale Serve gives
    mcp_calls_per_minute: int = 30
    mcp_daily_text_limit: int = 100_000  # characters of book text one connector may receive in 24 hours

    # The Logs page. The service logs are sent to OpenSearch, which keeps the last LOG_SEARCH_DAYS days. Off until LOG_SEARCH=on.
    log_search: bool = False
    opensearch_url: str = "http://127.0.0.1:9200"  # a separate OpenSearch for Bookhound, on this computer only
    log_search_days: int = 45

    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_base_url: str = "https://cloud.langfuse.com"
    trace_content: bool = False

    @property
    def embed_name(self) -> str:
        return "offline-hash" if self.model_provider == "offline" else self.embed_model


@lru_cache
def settings() -> Settings:
    return Settings()
