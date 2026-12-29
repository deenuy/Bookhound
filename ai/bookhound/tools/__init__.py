"""The agent's tools. All of them read, none of them write, and every one runs inside the caller's scope.

That is the main defence against instructions hidden in a document: the worst a hijacked plan can do is another search.

To add a tool, write its file and list it in TOOLS. The planner's prompt and the names it may use follow from that list.
"""
from typing import Literal

from pydantic import model_validator

from .. import errors, log
from ..retrieval.search import Scope
from ..tracing import span
from . import get_outline, read_pages, recall_answers, search_library, search_passages
from .base import Call, Tool

# In the order the planner reads them.
TOOLS: dict[str, Tool] = {m.TOOL.name: m.TOOL for m in (search_passages, search_library, read_pages, recall_answers, get_outline)}
NEED_WORDS = {"search_passages", "search_library", "recall_answers"}
_log = log.get()


# A call that can only name a tool from the list above.
class ToolCall(Call):
    tool: Literal[tuple(TOOLS)]

    @model_validator(mode="after")
    def _has_words(self):
        if self.tool in NEED_WORDS and not self.query.strip():
            raise ValueError(f"{self.tool} needs search words in `query`")  # the model reads this and gets one more try
        return self


def run(call: ToolCall, scope: Scope) -> tuple[list[dict], str]:
    """Returns (evidence passages, note for the planner). A failing tool returns a note, not an exception."""
    with span(call.tool, "tool", input=call.model_dump(exclude_none=True)) as s:
        try:
            evidence, note = TOOLS[call.tool].run(call, scope)
        except Exception as e:  # the planner is told, and the run goes on with what the other tools found
            _log.warning("tool.failed", exc=e, tool=call.tool, component="agent", code=errors.classify(e).code)
            evidence, note = [], f"failed: {e}"
        s.update(output={"note": note, "passages": len(evidence)})
        return evidence, note
