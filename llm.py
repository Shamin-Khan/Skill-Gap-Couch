"""Tiny client for a local Ollama server. Every call fails softly (returns None)."""
import json
import os
import urllib.request

HOST = "http://127.0.0.1:11434"
PREFERRED = ["qwen3.5:4b", "qwen3.5:2b", "qwen3:4b", "gemma3:4b", "phi4-mini", "llama3.2:3b"]
EMBEDDERS = ["nomic-embed-text", "embeddinggemma", "all-minilm"]

# Ignore any system proxy: we only ever talk to this computer.
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _call(path, payload=None, timeout=180):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(HOST + path, data, {"Content-Type": "application/json"})
    try:
        with _opener.open(req, timeout=timeout) as res:
            return json.loads(res.read())
    except (OSError, ValueError):
        return None


def installed():
    res = _call("/api/tags", timeout=3) or {}
    # "cloud" models run on remote servers, so they are excluded.
    return [m["name"] for m in res.get("models", []) if "cloud" not in m["name"]]


def _pick(names, wanted):
    for w in wanted:
        for n in names:
            if n == w or n.startswith(w + ":"):
                return n
    return None


def chat_model():
    names = installed()
    forced = os.environ.get("SGC_MODEL")
    if forced:
        return _pick(names, [forced])
    others = [n for n in names if "embed" not in n and "minilm" not in n]
    return _pick(names, PREFERRED) or (others[0] if others else None)


def embed_model():
    return _pick(installed(), EMBEDDERS)


def ask_json(model, prompt, schema):
    if not model:
        return None
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "format": schema,
        "options": {"temperature": 0.2, "num_ctx": 8192},
    }
    res = _call("/api/chat", {**payload, "think": False})
    if res is None:  # some models reject the "think" switch
        res = _call("/api/chat", payload)
    try:
        out = json.loads(res["message"]["content"])
        return out if isinstance(out, dict) else None
    except (TypeError, KeyError, ValueError):
        return None


def embed(model, texts):
    res = _call("/api/embed", {"model": model, "input": texts}, timeout=60) if model else None
    vectors = (res or {}).get("embeddings")
    return vectors if vectors and len(vectors) == len(texts) else None
