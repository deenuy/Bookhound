"""What a tool is. Each tool is one file in this folder that ends in `TOOL = Tool(...)`."""
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel, Field

from ..config import DOC_TYPES
from ..retrieval.search import Scope


# The planner fills this in. The model reads this schema, so a docstring here would change the prompt.
class Call(BaseModel):
    tool: str
    why: str = Field(description="What this step should find, in under twelve words")
    query: str = Field("", description="For the search tools and recall_answers. A self-contained phrase, not a question fragment")
    document_id: int | None = Field(None, description="Required for read_pages and get_outline. Narrows search_passages")
    start_page: int | None = None
    end_page: int | None = None
    doc_type: str | None = Field(None, description="Optional filter: " + ", ".join(DOC_TYPES))


@dataclass(frozen=True)
class Tool:
    """`run` takes the call and the reader's scope. It returns passages that can be cited, and a note for the planner."""
    name: str
    about: str  # what the planner is told
    run: Callable[[Call, Scope], tuple[list[dict], str]]
