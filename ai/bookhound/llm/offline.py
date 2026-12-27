"""A deterministic baseline with no models. It keeps tests fast and repeatable, and it is the floor
that the real models have to beat in evals. Its scores say nothing about semantic quality."""
import re
import zlib

import numpy as np

from ..config import EMBED_DIMS

STOP = set("a an and are as at be by can do does for from how i in is it its of on or that the their this to was what when where which who why with you your between should would".split())


def stem(w: str) -> str:
    for suf in ("ations", "ation", "ing", "ies", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[: -len(suf)]
    return w


def terms(text: str) -> list[str]:
    return [stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP and len(w) > 1]


def embed(texts: list[str]) -> np.ndarray:
    """Feature hashing over stemmed words."""
    out = np.zeros((len(texts), EMBED_DIMS), dtype=np.float32)
    for i, t in enumerate(texts):
        for w in terms(t):
            h = zlib.crc32(w.encode())
            out[i, h % EMBED_DIMS] += 1 if h & 0x80000000 else -1
        out[i] = np.sign(out[i]) * np.sqrt(np.abs(out[i]))
    out[~out.any(axis=1), 0] = 1
    return out


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", re.sub(r"\s+", " ", text)) if len(s.strip()) > 25]


def overlap(claim: str, source: str) -> float:
    c = set(terms(claim))
    return len(c & set(terms(source))) / max(len(c), 1)


def write(question: str, passages: list[str]) -> str:
    """Extractive answer: the best-matching sentence of each of the top passages."""
    q, picked = set(terms(question)), []
    for n, p in enumerate(passages[:6], 1):
        best = max(sentences(p) or [p[:200]], key=lambda s: len(q & set(terms(s))))
        score = len(q & set(terms(best)))
        if score >= 2 or score == len(q):
            picked.append((score, n, best))
    picked.sort(key=lambda x: (-x[0], x[1]))
    return "\n\n".join(f"{s} [{n}]" for _, n, s in picked[:3])
