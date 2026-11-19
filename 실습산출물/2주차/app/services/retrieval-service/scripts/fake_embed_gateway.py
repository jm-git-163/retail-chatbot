"""임시 검증용 가짜 임베딩 게이트웨이 — OpenAI 호환 POST /v1/embeddings 만 흉내 낸다(실제 bge-m3 아님).

벡터 = 문자 2-gram 해시를 1024차원에 더한 뒤 정규화(결정적). 의미 검색 품질은 없고 경로(호출·차원·색인)만 확인한다.
Ollama·LiteLLM 이 없을 때 임시 컨테이너 검증에만 쓴다:
  uv run uvicorn scripts.fake_embed_gateway:app --port 14000   (서비스 폴더에서)
"""
from __future__ import annotations

import hashlib
import math
import re

from fastapi import FastAPI, Request

DIM = 1024
app = FastAPI(title="fake-embed-gateway")


def hash_embed(text: str, dim: int = DIM) -> list[float]:
    v = [0.0] * dim
    t = re.sub(r"\s+", "", text)
    grams = [t[i:i + 2] for i in range(max(1, len(t) - 1))] or [t]
    for g in grams:
        h = int.from_bytes(hashlib.sha256(g.encode("utf-8")).digest()[:8], "big")
        v[h % dim] += 1.0 if (h >> 63) & 1 else -1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


@app.post("/v1/embeddings")
async def embeddings(req: Request):
    body = await req.json()
    inp = body["input"]
    texts = [inp] if isinstance(inp, str) else list(inp)
    return {"object": "list", "model": body.get("model"),
            "data": [{"object": "embedding", "index": i, "embedding": hash_embed(t)} for i, t in enumerate(texts)],
            "usage": {"prompt_tokens": 0, "total_tokens": 0}}
