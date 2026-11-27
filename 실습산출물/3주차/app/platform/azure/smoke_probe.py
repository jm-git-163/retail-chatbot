"""W3-P7-01 smoke probe: run healthz, hybrid and graph once inside the query pod, read from stdin:
  Get-Content -Raw smoke_probe.py | kubectl -n app exec -i deploy/retrieval-service -- python -
ASCII only (Korean queries are backslash-u escapes) so pipe encoding cannot break it. Last JSON line "pass" is the verdict.
"""
import json
import urllib.request as u

B = "http://127.0.0.1:8091"


def post(path, body):
    r = u.Request(B + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    return json.loads(u.urlopen(r, timeout=10).read())


h = json.loads(u.urlopen(B + "/healthz", timeout=5).read())
hy = post("/search/hybrid", {"query": "\uc628\ub77c\uc778\uc5d0\uc11c \uc0b0 \uac78 \ub9e4\uc7a5\uc5d0\uc11c \ubc18\ud488", "top_k": 3})
gr = post("/search/graph", {"query": "\ub9b0\ub128 \uc154\uce20 \ud560\uc778"})
ok = h.get("status") == "ok" and len(hy["hits"]) > 0 and len(gr["facts"]) > 0
print(json.dumps({"healthz": h, "hybrid_hits": len(hy["hits"]), "graph_facts": len(gr["facts"]),
                  "top_hit": (hy["hits"] or [{}])[0].get("chunk_id"), "pass": ok}, ensure_ascii=True))
