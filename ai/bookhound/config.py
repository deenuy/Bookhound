from functools import lru_cache
from pathlib import Path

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
    min_similarity: float = 0.15  # vectors always have a nearest neighbour, relevant or not. Tune with evals
    decision_base_url: str = "http://127.0.0.1:11434"
    decision_model: str = ""
    decide_yes_at: float = 1.01   # out of range on purpose: nothing is accepted until thresholds are measured
    decide_no_at: float = -0.01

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
