"""The only file that talks to models. Everything else asks for text, JSON or vectors."""
import base64
import json
import re
from collections.abc import Iterator
from functools import lru_cache

import httpx
import numpy as np
from openai import APIStatusError, DefaultHttpxClient, OpenAI
from pydantic import BaseModel, ValidationError

from .. import log, record
from ..config import EMBED_DIMS, settings
from ..tracing import model_call
from . import offline

EMBED_TIMEOUT = 60  # a batch of passages is quick; a model that has not answered in a minute is stuck, so the work is tried again
CHAT_TIMEOUT = 300  # long answers and reading a page of a scan can take minutes on a Mac

_log = log.get()

# Qwen3 embeddings are instruction aware on the query side only.
QUERY_INSTRUCTION = "Instruct: Given a question, retrieve passages from technical books and papers that answer it\nQuery: "


def is_offline() -> bool:
    return settings().model_provider == "offline"


def _count(usage: dict, u) -> None:
    """Reads the token counts of an answer. Some services leave thinking out of completion_tokens and only add it to the total."""
    if not u:
        return
    done = getattr(u, "completion_tokens", 0) or 0
    usage["in"] = u.prompt_tokens or 0
    usage["out"] = max(done, (getattr(u, "total_tokens", 0) or 0) - usage["in"])
    usage["cached"] = getattr(getattr(u, "prompt_tokens_details", None), "cached_tokens", 0) or 0
    usage["thinking"] = max(getattr(getattr(u, "completion_tokens_details", None), "reasoning_tokens", 0) or 0, usage["out"] - done)


@lru_cache
def _client(base_url: str, timeout: float = CHAT_TIMEOUT) -> OpenAI:
    # Retries are bounded: two more tries with the SDK's backoff, then the error goes to the caller.
    return OpenAI(base_url=base_url, api_key=settings().model_api_key, timeout=timeout, max_retries=2,
                  http_client=DefaultHttpxClient(event_hooks=record.outgoing("model_service", "MODEL_BASE_URL or EMBED_BASE_URL names a computer outside")))


def embed(texts: list[str], query: bool = False) -> np.ndarray:
    """Returns L2-normalised float32 vectors of shape (n, EMBED_DIMS)."""
    s = settings()
    with model_call("embed_query" if query else "embed", s.embed_name, "embedding", address=s.embed_base_url) as usage:
        if is_offline():
            vecs = offline.embed(texts)
        else:
            inputs = [QUERY_INSTRUCTION + t for t in texts] if query else texts
            r = _client(s.embed_base_url, EMBED_TIMEOUT).embeddings.create(model=s.embed_model, input=inputs, encoding_format="float")
            vecs = np.array([d.embedding for d in r.data], dtype=np.float32)
            _count(usage, r.usage)
    if vecs.shape != (len(texts), EMBED_DIMS):
        raise RuntimeError(f"Expected {(len(texts), EMBED_DIMS)} from {s.embed_name}, got {vecs.shape}")
    return vecs / np.maximum(np.linalg.norm(vecs, axis=1, keepdims=True), 1e-9)


def _ollama() -> str | None:
    """The base address when the endpoint is Ollama, which can list and download models."""
    base = settings().model_base_url.removesuffix("/").removesuffix("/v1")
    try:
        return base if httpx.get(base + "/api/version", timeout=2).status_code == 200 else None
    except httpx.HTTPError:
        return None


def needed() -> dict[str, str]:
    """Model name to what it is for. One model can serve several purposes."""
    s, out = settings(), {}
    for name, use in ((s.embed_model, "search by meaning"), (s.chat_model, "answers"), (s.vision_model if s.vision_mode != "off" else "", "recognising documents"),
                      (s.decision_model, "quick checks"), (s.ocr_model, "reading scans"), (s.judge_model, "judging answers")):
        if name:
            out[name] = f"{out[name]} and {use}" if name in out else use
    return out


def status() -> dict:
    """What is installed and whether documents can be processed. Checked before every document, so it has to be cheap."""
    if is_offline():
        return {"ready": True, "server": True, "can_download": False, "offline": True, "models": []}
    base = _ollama()
    if not base:
        try:  # another OpenAI-compatible endpoint: it only has to answer
            up = httpx.get(settings().model_base_url.removesuffix("/") + "/models", timeout=5, headers={"Authorization": f"Bearer {settings().model_api_key}"}).status_code == 200
        except httpx.HTTPError:
            up = False
        return {"ready": up, "server": up, "can_download": False, "offline": False, "models": [{"name": n, "use": u, "installed": up} for n, u in needed().items()]}
    try:
        have = {m["name"] for m in httpx.get(base + "/api/tags", timeout=5).json()["models"]}
    except (httpx.HTTPError, KeyError, ValueError):
        have = set()
    items = [{"name": n, "use": u, "installed": n in have or n + ":latest" in have} for n, u in needed().items()]
    optional = {settings().decision_model, settings().ocr_model, settings().judge_model} - {settings().chat_model}  # there is a way to work without these
    return {"ready": all(i["installed"] or i["name"] in optional for i in items), "server": True, "can_download": True, "offline": False, "models": items}


def download() -> Iterator[dict]:
    """Downloads whatever is missing through Ollama and reports progress. Stopping and starting again resumes."""
    base = _ollama()
    if not base:
        yield {"error": "Ollama is not running"}
        return
    for name in [m["name"] for m in status()["models"] if not m["installed"]]:
        record.sent("model_download", "registry.ollama.ai", name, "the owner asked for the missing models, and Ollama fetches them")
        with httpx.stream("POST", base + "/api/pull", json={"model": name}, timeout=httpx.Timeout(30, read=300)) as r:
            for line in r.iter_lines():
                if not line:
                    continue
                e = json.loads(line)
                if "error" in e:
                    yield {"model": name, "error": e["error"]}
                    return
                yield {"model": name, "done": e.get("completed", 0), "total": e.get("total", 0)}
        yield {"model": name, "installed": True}


def unload(name: str) -> None:
    """Asks Ollama to take a model out of memory now, and not after its usual minutes. Another server keeps its own rules."""
    if base := _ollama():
        try:
            httpx.post(base + "/api/generate", json={"model": name, "keep_alive": 0}, timeout=10)
        except httpx.HTTPError as e:
            _log.warning("model.not_unloaded", exc=e, model=name)


def _options() -> dict:
    effort = settings().reasoning_effort
    return {"temperature": 0.1, **({"reasoning_effort": effort} if effort else {})}


SCHEMA = "\nReply with JSON that matches this schema:\n"
_unconstrained: set[str] = set()  # models whose server can not hold them to a schema


def _create_json(model: str, messages: list, fmt: dict):
    """Ollama's MLX engine answers 501 when it was built without its grammar library. The prompt holds the schema and the answer is checked, so plain text will do."""
    create = _client(settings().model_base_url).chat.completions.create
    if model not in _unconstrained:
        try:
            return create(model=model, messages=messages, response_format=fmt, **_options())
        except APIStatusError as e:
            if e.status_code != 501:
                raise
            _unconstrained.add(model)
    first, *rest = messages
    if form := _form(fmt["json_schema"]["schema"]):  # without a grammar, a model that is shown a schema sends the schema back
        first = {"role": "system", "content": first["content"].split(SCHEMA)[0] + "\nReply with one JSON object in this form:\n" + json.dumps(form)}
    return create(model=model, messages=[first, *rest], **_options())


def _form(schema: dict) -> dict | None:
    """The fields of a flat schema with what goes into each, such as {"acceptable": "pass or fail or unclear"}. None when it is not flat, and then the schema is needed."""
    fields = schema["properties"]
    if any("enum" not in p and p.get("type") not in ("string", "integer", "number", "boolean") for p in fields.values()):
        return None
    return {k: " or ".join(map(str, p["enum"])) if "enum" in p else p.get("description") or p["type"] for k, p in fields.items()}


def json_model(images: list[bytes] = ()) -> str:
    """The model that ask_json uses. The name is kept with what it made."""
    return settings().vision_model if images else settings().chat_model


def ask_json[T: BaseModel](purpose: str, schema: type[T], system: str, user: str, images: list[bytes] = (), model: str | None = None) -> T:
    """Structured output validated by Pydantic, with one repair attempt that shows the model its own error."""
    model = model or json_model(images)
    content: list | str = user
    if images:
        content = [{"type": "text", "text": user}] + [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(i).decode()}} for i in images]
    messages = [{"role": "system", "content": system + SCHEMA + json.dumps(schema.model_json_schema())},
                {"role": "user", "content": content}]
    fmt = {"type": "json_schema", "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()}}
    for attempt in (1, 2):
        with model_call(purpose, model, input=user) as usage:
            r = _create_json(model, messages, fmt)
            text = usage["output"] = r.choices[0].message.content or ""
            _count(usage, r.usage)
            try:
                return schema.model_validate_json(re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip())
            except ValidationError as e:
                wrong = e
                usage["problem"] = "; ".join(f"{'.'.join(map(str, p['loc'])) or 'answer'}: {p['type']}" for p in e.errors(include_input=False)[:5])
        if attempt == 2:
            raise wrong
        messages += [{"role": "assistant", "content": text}, {"role": "user", "content": f"That was not valid: {wrong}. Reply with corrected JSON only."}]
    raise AssertionError("unreachable")


def read_page(image: bytes) -> str:
    """The text of one page image. The caller must check it: a vision model can leave lines out or make them up."""
    s = settings()
    with model_call("ocr", s.ocr_model) as usage:
        r = _client(s.model_base_url).chat.completions.create(model=s.ocr_model, temperature=0, max_tokens=8192, messages=[{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(image).decode()}},
            {"type": "text", "text": "Text Recognition:"}]}])  # the wording this model was trained on
        _count(usage, r.usage)
    return re.sub(r"^```\w*$", "", r.choices[0].message.content or "", flags=re.M).strip()


MAX_FORM = 2500  # tokens. A small model held to a schema can go on for ever inside a string


def stream_json(purpose: str, schema: type[BaseModel], system: str, user: str) -> Iterator[str]:
    """Structured output as it is written, so that half of it can be shown. The caller checks the whole, because only the caller can say what to do then.
    The schema goes to the server, and into the text only when the server can not hold the model to it. That saves reading it with every question."""
    model, form = settings().chat_model, schema.model_json_schema()
    if model not in _unconstrained:
        try:
            yield from stream_text(purpose, system, user, response_format={"type": "json_schema", "json_schema": {"name": schema.__name__, "schema": form}}, max_tokens=MAX_FORM)
            return
        except APIStatusError as e:
            if e.status_code != 501:
                raise
            _unconstrained.add(model)
    yield from stream_text(purpose, system + SCHEMA + json.dumps(form), user, max_tokens=MAX_FORM)


def stream_text(purpose: str, system: str, user: str, **more) -> Iterator[str]:
    s = settings()
    with model_call(purpose, s.chat_model, input=user) as usage:
        parts = []
        try:
            for ev in _client(s.model_base_url).chat.completions.create(
                    model=s.chat_model, stream=True, stream_options={"include_usage": True},
                    messages=[{"role": "system", "content": system}, {"role": "user", "content": user}], **_options(), **more):
                _count(usage, ev.usage)
                if ev.choices and (t := ev.choices[0].delta.content):
                    parts.append(t)
                    yield t
        finally:
            usage["output"] = "".join(parts)
            if parts and not usage["in"]:  # the reader stopped the answer before the count arrived. The tokens were used, so they are estimated
                usage["in"], usage["out"] = (len(system) + len(user)) // 4, len(parts)


@lru_cache
def _cross_encoder():
    from sentence_transformers import CrossEncoder
    record.sent("model_download", "huggingface.co", settings().rerank_model, "RERANK_MODEL is set. The library looks there for the model, and may use the copy it has")
    return CrossEncoder(settings().rerank_model, max_length=1024)


def rerank(query: str, passages: list[str]) -> list[float] | None:
    """Cross-encoder scores, or None when no reranker is configured."""
    if not settings().rerank_model or not passages:
        return None
    with model_call("rerank", settings().rerank_model, "retriever", address=""):
        return [float(x) for x in _cross_encoder().predict([(query, p) for p in passages], batch_size=16)]
