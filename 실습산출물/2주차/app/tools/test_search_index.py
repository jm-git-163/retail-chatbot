"""W1-P3-02 검색 인덱스 실측 — 임시 Elasticsearch·Qdrant 컨테이너에 정의 파일을 그대로 적용하고 분석·검색을 확인한다.

ES
  1) es-index-kb.json 을 수정 없이 PUT /kb-v1 (F12: 그대로 PUT 가능해야 함). 대조: _comment 를 넣은 본문은 400
  2) _analyze: 사용자 사전 없는 nori(이전 설정) vs kb-v1 의 ko_text — 도메인어 토큰 비교
  3) 시드 77청크(정책 조항 23·FAQ 20·톤 가이드 4·상품 30)를 kb-v1 과 사전 없는 kb-nodict 에 색인
  4) match body 검색: 이불·린넨·차렵이불·극세사·워셔블·청약철회·도서산간 — 기대 문서가 맞는지 대조
Qdrant
  5) qdrant-kb.json 의 collection → payload_indexes → alias 순서로 적용, 예시 payload 로 점 1개 upsert, 별칭으로 필터 조회
끝나면 두 컨테이너를 삭제하고 남은 개수를 출력한다.

사용: python app/tools/test_search_index.py   (Docker 필요, ES nori 플러그인은 컨테이너 안에서 설치 — 인터넷 필요)
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLAT = ROOT / "app" / "platform" / "data"
SEED = ROOT / "app" / "data" / "seed"
ES_IMG, QD_IMG = "elasticsearch:8.15.3", "qdrant/qdrant:v1.12.4"
ES_NAME, QD_NAME = "w1p302-estest", "w1p302-qdtest"
ES, QD = "http://localhost:19200", "http://localhost:16333"
FAILS: list[str] = []


def sh(*args, check=True) -> str:
    r = subprocess.run(list(args), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(args)} → {r.returncode}: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def http(method: str, url: str, body=None, raw: bytes | None = None) -> tuple[int, dict]:
    data = raw if raw is not None else (json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None)
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def wait(url: str, sec: int = 180) -> None:
    for _ in range(sec):
        try:
            urllib.request.urlopen(url, timeout=3)
            return
        except Exception:  # noqa: BLE001
            time.sleep(1)
    raise RuntimeError(f"준비 시간 초과: {url}")


def check(label: str, ok: bool, detail: str) -> None:
    print(f"| {label} | {'OK' if ok else 'FAIL'} | {detail} |")
    if not ok:
        FAILS.append(label)


def chunks() -> list[dict]:
    out = []
    for d in json.loads((SEED / "policy_docs.json").read_text(encoding="utf-8")):
        for c in d["clauses"]:
            out.append({"doc_id": d["id"], "chunk_id": f"{d['id']}#{c['no']}", "title": d["title"], "body": f"{c['title']}. {c['text']}",
                        "doc_type": "policy", "source": d["source"], "valid_from": d["valid_from"], "tags": d["tags"], "clause_no": c["no"]})
    for f in json.loads((SEED / "faqs.json").read_text(encoding="utf-8")):
        out.append({"doc_id": f["id"], "chunk_id": f["id"], "title": f["question"], "body": f"{f['question']} {f['answer']}",
                    "doc_type": "faq", "source": f["source"], "valid_from": f["valid_from"], "tags": f["related_policy_ids"]})
    bg = json.loads((SEED / "brand_guide.json").read_text(encoding="utf-8"))
    parts = {"tone": " ".join(f"{k}: {v}" for k, v in bg["tone"].items()), "forbidden": "금지 표현: " + ", ".join(bg["forbidden_expressions"]),
             "channels": json.dumps(bg["channels"], ensure_ascii=False), "length": json.dumps(bg["length"], ensure_ascii=False)}
    for k, v in parts.items():
        out.append({"doc_id": bg["id"], "chunk_id": f"{bg['id']}#{k}", "title": bg["title"], "body": v, "doc_type": "brand_guide",
                    "source": bg["source"], "valid_from": bg["valid_from"], "tags": bg["tags"]})
    for p in json.loads((SEED / "products.json").read_text(encoding="utf-8")):
        body = f"{p['name']} {p['material']} {' '.join(p['colors'])} {' '.join(p['tags'])} {p['description']}"
        out.append({"doc_id": p["id"], "chunk_id": p["id"], "title": p["name"], "body": body, "doc_type": "product",
                    "source": "모아리빙 상품 정보(합성)", "valid_from": "2026-01-01", "tags": p["tags"], "product_id": p["id"]})
    return out


def analyze(index: str | None, text: str, tokenizer=None) -> list[str]:
    if index:
        _, r = http("POST", f"{ES}/{index}/_analyze", {"analyzer": "ko_text", "text": text})
    else:
        _, r = http("POST", f"{ES}/_analyze", {"tokenizer": tokenizer, "filter": [{"type": "nori_part_of_speech"}, "lowercase"], "text": text})
    return [t["token"] for t in r.get("tokens", [])]


def search(index: str, q: str, field: str = "body") -> list[str]:
    _, r = http("POST", f"{ES}/{index}/_search", {"size": 50, "query": {"match": {field: q}}, "_source": ["chunk_id"]})
    return sorted(h["_source"]["chunk_id"] for h in r["hits"]["hits"])


def run_es() -> None:
    print("\n## Elasticsearch\n")
    sh("docker", "run", "-d", "--name", ES_NAME, "-p", "19200:9200", "-e", "discovery.type=single-node", "-e", "xpack.security.enabled=false",
       "-e", "ES_JAVA_OPTS=-Xms512m -Xmx512m", ES_IMG)
    print(f"$ docker run -d --name {ES_NAME} {ES_IMG} (single-node, security off)")
    print("$ bin/elasticsearch-plugin install --batch analysis-nori → " + sh("docker", "exec", ES_NAME, "bin/elasticsearch-plugin", "install", "--batch", "analysis-nori").splitlines()[-1])
    sh("docker", "restart", ES_NAME)
    wait(ES)
    _, info = http("GET", ES)
    print(f"ES {info['version']['number']} 준비, 플러그인: {sh('docker', 'exec', ES_NAME, 'bin/elasticsearch-plugin', 'list')}\n")
    print("| 확인 | 결과 | 값 |\n|---|---|---|")

    raw = (PLAT / "es-index-kb.json").read_bytes()
    code, r = http("PUT", f"{ES}/kb-v1", raw=raw)
    check("PUT /kb-v1 ← es-index-kb.json 그대로", code == 200 and r.get("acknowledged"), f"HTTP {code} {json.dumps(r, ensure_ascii=False)[:120]}")
    bad = json.loads(raw)
    bad = {"_comment": "설명", **bad}
    code, r = http("PUT", f"{ES}/kb-bad", bad)
    reason = r.get("error", {}).get("reason", "")
    check("대조: _comment 넣은 본문은 거부", code == 400 and "_comment" in reason, f"HTTP {code} {reason[:120]}")
    nodict = json.loads(raw)
    del nodict["settings"]["analysis"]["tokenizer"]["ko_nori_mixed"]["user_dictionary_rules"]
    nodict.pop("aliases")
    code, _ = http("PUT", f"{ES}/kb-nodict", nodict)
    check("PUT /kb-nodict(사전 없는 이전 설정, 비교용)", code == 200, f"HTTP {code}")
    _, al = http("GET", f"{ES}/_alias/kb")
    check("별칭 kb → kb-v1", list(al) == ["kb-v1"], str(list(al)))

    print("\n### _analyze — 이전(사전 없음) vs 수정(kb-v1 ko_text)\n\n| 입력 | 이전 토큰 | 수정 토큰 | 필수 토큰 | 결과 |\n|---|---|---|---|---|")
    base_tok = {"type": "nori_tokenizer", "decompound_mode": "mixed"}
    cases = [("린넨", ["린넨"]), ("워셔블", ["워셔블"]), ("극세사", ["극세사"]), ("모달 차렵이불 세트(퀸)", ["차렵이불", "차렵", "이불"]),
             ("차렵이불", ["차렵이불", "이불"]), ("반품(청약철회) 정책", ["청약철회"]), ("제주·도서산간 배송", ["도서산간"]),
             ("와이드 슬랙스", ["슬랙스"]), ("린넨 셔츠 원피스", ["린넨", "원피스"]), ("상품 하자나 오배송은", ["하자", "오배송"]),
             ("울 블렌드 라운드 니트", ["블렌드"]), ("린넨 이지 팬츠 베이지", ["린넨", "이지", "베이지"]), ("서울 강남점 겨울 이불", ["서울", "겨울", "이불"])]
    for text, must in cases:
        before, after = analyze(None, text, base_tok), analyze("kb-v1", text)
        ok = all(m in after for m in must)
        print(f"| {text} | {before} | {after} | {must} | {'OK' if ok else 'FAIL'} |")
        if not ok:
            FAILS.append(f"analyze {text}")

    docs = chunks()
    for idx in ("kb-v1", "kb-nodict"):
        lines = []
        for d in docs:
            lines.append(json.dumps({"index": {"_index": idx, "_id": d["chunk_id"]}}, ensure_ascii=False))
            lines.append(json.dumps(d, ensure_ascii=False))
        code, r = http("POST", f"{ES}/_bulk?refresh=true", raw=("\n".join(lines) + "\n").encode("utf-8"))
        errs = [i for i in r.get("items", []) if i["index"].get("error")]
        _, cnt = http("GET", f"{ES}/{idx}/_count")
        check(f"색인 {idx}", code == 200 and not errs and cnt["count"] == 77, f"청크 {cnt['count']}(기대 77: 정책 23·FAQ 20·톤 4·상품 30), 오류 {len(errs)}")

    print("\n### match body 검색 — 사전 없음(kb-nodict) vs 수정(kb-v1)\n\n| 질의 | kb-nodict 적중 | kb-v1 적중 | 반드시 포함 | 결과 |\n|---|---|---|---|---|")
    queries = [("이불", ["P-1024", "P-1025", "P-1027"]), ("린넨", ["P-1003", "P-1004", "P-1007", "P-1016", "P-1020", "P-1021", "P-1023"]),
               ("차렵이불", ["P-1024"]), ("극세사", ["P-1027", "P-1030"]), ("워셔블", ["P-1028"]),
               ("청약철회", ["POL-RETURN#제1조"]), ("도서산간", ["POL-SHIP-REMOTE#제1조", "FAQ-20"])]
    for q, must in queries:
        old, new = search("kb-nodict", q), search("kb-v1", q)
        ok = all(m in new for m in must)
        print(f"| {q} | {len(old)}건 {old[:8]} | {len(new)}건 {new[:10]} | {must} | {'OK' if ok else 'FAIL'} |")
        if not ok:
            FAILS.append(f"search {q}")
    # 상품명만 든 title 필드 — 설명문 보조 없이 이름 토큰만으로 찾히는지(qc 실측 조건: 이름 '모달 차렵이불 세트'에서 '이불' 손실)
    print("\n### match title(상품명·문서 제목만) 검색 — 사전 없음 vs 수정\n\n| 질의 | kb-nodict 적중 | kb-v1 적중 | 반드시 포함 | 결과 |\n|---|---|---|---|---|")
    tq = [("이불", ["P-1024", "P-1025", "P-1027"]), ("차렵이불", ["P-1024"]), ("극세사", ["P-1027", "P-1030"]),
          ("하자", ["POL-DEFECT#제1조"]), ("블렌드", ["P-1011"])]
    for q, must in tq:
        old, new = search("kb-nodict", q, "title"), search("kb-v1", q, "title")
        ok = all(m in new for m in must)
        print(f"| {q} | {len(old)}건 {old[:8]} | {len(new)}건 {new[:10]} | {must} | {'OK' if ok else 'FAIL'} |")
        if not ok:
            FAILS.append(f"title search {q}")
    # 오탐 대조: 사전 없는 '린넨'(→[린]) 은 다른 '린' 단어와도 맞는다
    print(f"\n오탐 대조 _analyze('린스 린넨'): 이전 {analyze(None, '린스 린넨', {'type': 'nori_tokenizer', 'decompound_mode': 'mixed'})} / 수정 {analyze('kb-v1', '린스 린넨')}\n")
    # 같은 인덱스를 별칭으로 검색
    check("별칭 kb 로 '린넨' 검색 = kb-v1 결과", search("kb", "린넨") == search("kb-v1", "린넨"), f"{len(search('kb', '린넨'))}건")


def run_qdrant() -> None:
    print("\n## Qdrant\n")
    sh("docker", "run", "-d", "--name", QD_NAME, "-p", "16333:6333", QD_IMG)
    print(f"$ docker run -d --name {QD_NAME} {QD_IMG}")
    wait(f"{QD}/readyz")
    print("| 확인 | 결과 | 값 |\n|---|---|---|")
    spec = json.loads((PLAT / "qdrant-kb.json").read_text(encoding="utf-8"))
    name = spec["collection_name"]
    code, r = http("PUT", f"{QD}/collections/{name}", spec["collection"])
    check(f"PUT /collections/{name} ← collection", code == 200 and r.get("result") is True, f"HTTP {code}")
    for ix in spec["payload_indexes"]:
        code, r = http("PUT", f"{QD}/collections/{name}/index?wait=true", ix)
        check(f"payload index {ix['field_name']}:{ix['field_schema']}", code == 200, f"HTTP {code} {r.get('status')}")
    code, r = http("POST", f"{QD}/collections/aliases", spec["alias"])
    check("POST /collections/aliases ← alias", code == 200 and r.get("result") is True, f"HTTP {code}")
    _, info = http("GET", f"{QD}/collections/{name}")
    vec = info["result"]["config"]["params"]["vectors"]
    schema = {k: v["data_type"] for k, v in info["result"]["payload_schema"].items()}
    check("컬렉션 설정 1024·Cosine", vec == {"size": 1024, "distance": "Cosine"}, str(vec))
    check("payload_schema", schema == {i["field_name"]: i["field_schema"] for i in spec["payload_indexes"]}, str(schema))
    point = {"id": 1, "vector": [0.01] * 1024, "payload": spec["point_payload_example"]}
    code, r = http("PUT", f"{QD}/collections/kb/points?wait=true", {"points": [point]})
    check("별칭 kb 로 예시 payload 점 upsert", code == 200, f"HTTP {code} {r.get('status')}")
    flt = {"filter": {"must": [{"key": "doc_type", "match": {"value": "policy"}},
                               {"key": "valid_from", "range": {"lte": "2026-11-14T00:00:00+09:00"}}]}, "limit": 5, "with_payload": True}
    code, r = http("POST", f"{QD}/collections/kb/points/scroll", flt)
    pts = r.get("result", {}).get("points", [])
    check("별칭 kb 필터 조회(doc_type=policy, valid_from ≤ 기준일)", code == 200 and len(pts) == 1 and pts[0]["payload"]["chunk_id"] == "POL-OMNI#제1조",
          f"HTTP {code} {len(pts)}건 {[p['payload']['chunk_id'] for p in pts]}")
    es_fields = set(json.loads((PLAT / "es-index-kb.json").read_text(encoding="utf-8"))["mappings"]["properties"])
    check("payload 필드 ⊂ ES 필드(이름 통일)", set(spec["point_payload_example"]) <= es_fields, str(sorted(spec["point_payload_example"])))


def main() -> int:
    print(f"# W1-P3-02 검색 인덱스 실측 ({time.strftime('%Y-%m-%d %H:%M:%S')})")
    try:
        run_es()
        run_qdrant()
    except Exception as e:  # noqa: BLE001
        FAILS.append(f"예외: {e}")
        print(f"\n예외: {e}")
    finally:
        for n in (ES_NAME, QD_NAME):
            sh("docker", "rm", "-f", n, check=False)
        left = sh("docker", "ps", "-a", "--filter", f"name={ES_NAME}", "--filter", f"name={QD_NAME}", "-q", check=False)
        print(f"\n$ docker rm -f {ES_NAME} {QD_NAME} → 남은 컨테이너: {len(left.split()) if left else 0}")
    print(f"\n종합: {'PASS' if not FAILS else 'FAIL — ' + '; '.join(FAILS)}")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
