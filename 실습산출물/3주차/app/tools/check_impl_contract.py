"""W1-P4-02 계약(OpenAPI 정본) ↔ 구현(springdoc 덤프·게이트웨이 라우트) 대조 — 서비스 자체 테스트와 독립된 오케스트레이터 검사.

사용: uv run --with pyyaml app/tools/check_impl_contract.py [--chat-impl F] [--catalog-impl F] [--routes F] [--json OUT]
판정(엔드포인트 = 경로 + 메서드 단위):
  E1 경로·메서드 집합 일치(계약에만 있음 / 구현에만 있음 모두 불일치)
  E2 파라미터 (name, in, required) 집합 일치
  E3 응답 코드 집합 일치
  E4 요청 본문 스키마: 재귀 비교($ref·allOf 펼침, 중첩 객체·배열 items·페이지 래퍼 안쪽까지) — 속성 이름·required·type·enum·nullable
  E5 응답 본문 스키마(코드별, application/json): 위와 같음
  G1 게이트웨이: 계약의 모든 엔드포인트가 정확히 한 라우트(순서 우선)에 매칭되고 메서드가 허용되며 대상이 맞는 서비스
  G2 SSE: POST /api/chat/stream 이 걸리는 라우트의 metadata.response-timeout 이 음수(해제)이고, 그 밖의 엔드포인트 라우트는 해제되지 않음
판정하지 않는 것: format(int32/int64)·pattern·길이·최소·최대 제약·설명(springdoc 생성 차이), 경로가 참조하지 않는 스키마
(chat 의 StreamEvent 계열 — springdoc 에 없음), 런타임 동작.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SVC = ROOT / "app" / "services"
METHODS = ("get", "post", "put", "patch", "delete")


def load(p: Path) -> dict:
    t = p.read_text(encoding="utf-8")
    return json.loads(t) if p.suffix == ".json" else yaml.safe_load(t)


def deref(doc: dict, node, seen=None):
    """$ref·allOf 를 펼친 스키마(얕은 병합)."""
    seen = seen or set()
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        ref = node["$ref"]
        if ref in seen:
            return {}
        cur = doc
        for part in ref.lstrip("#/").split("/"):
            cur = cur[part]
        return deref(doc, cur, seen | {ref})
    if "allOf" in node:
        out = {"type": "object", "properties": {}, "required": []}
        for sub in node["allOf"]:
            s = deref(doc, sub, seen)
            out["properties"].update(s.get("properties", {}))
            out["required"] += s.get("required", [])
        for k, v in node.items():
            if k != "allOf":
                out.setdefault(k, v)
        return out
    return node


def shape(doc: dict, schema, depth: int = 0) -> dict:
    """비교용 모양(재귀): 객체 = {props: {이름: 모양}, required}, 배열 = {array: 원소 모양},
    스칼라 = {type, enum, nullable}. format·pattern·길이 제약·설명은 비교하지 않는다(springdoc 생성 차이)."""
    s = deref(doc, schema or {})
    if depth > 8:
        return {"depth": "cut"}
    if s.get("type") == "array" or "items" in s:
        return {"array": shape(doc, s.get("items", {}), depth + 1)}
    if s.get("properties") or s.get("type") == "object":
        props = s.get("properties", {})
        return {"props": {k: shape(doc, v, depth + 1) for k, v in sorted(props.items())},
                "required": sorted(set(s.get("required", [])))}
    out = {"type": s.get("type")}
    if "enum" in s:
        out["enum"] = sorted(str(x) for x in s["enum"] if x is not None)
    out["nullable"] = bool(s.get("nullable", False))
    return out


def diff_shape(a, b, path: str = "") -> list[str]:
    """두 모양의 차이를 경로와 함께 나열(최대 5개 메시지로 요약은 호출자가)."""
    if a == b:
        return []
    if not (isinstance(a, dict) and isinstance(b, dict)):
        return [f"{path or '/'}: {a} ≠ {b}"]
    out = []
    if "props" in a and "props" in b:
        ka, kb = set(a["props"]), set(b["props"])
        if ka - kb:
            out.append(f"{path or '/'}: 구현에 없는 속성 {sorted(ka - kb)}")
        if kb - ka:
            out.append(f"{path or '/'}: 계약에 없는 속성 {sorted(kb - ka)}")
        if a["required"] != b["required"]:
            out.append(f"{path or '/'}: required 계약 {a['required']} ≠ 구현 {b['required']}")
        for k in sorted(ka & kb):
            out += diff_shape(a["props"][k], b["props"][k], f"{path}.{k}")
        return out
    if "array" in a and "array" in b:
        return diff_shape(a["array"], b["array"], f"{path}[]")
    return [f"{path or '/'}: 계약 {a} ≠ 구현 {b}"]


def params(doc: dict, op: dict, path_item: dict) -> set:
    out = set()
    for p in list(path_item.get("parameters", [])) + list(op.get("parameters", [])):
        p = deref(doc, p)
        out.add((p["name"], p["in"], bool(p.get("required", False))))
    return out


def body(doc: dict, op: dict):
    rb = deref(doc, op.get("requestBody", {}))
    c = rb.get("content", {}).get("application/json")
    return shape(doc, c["schema"]) if c else None


def responses(doc: dict, op: dict) -> dict:
    out = {}
    for code, r in op.get("responses", {}).items():
        r = deref(doc, r)
        c = r.get("content", {}).get("application/json")
        out[str(code)] = shape(doc, c["schema"]) if c else None
    return out


def endpoints(doc: dict) -> dict:
    out = {}
    for path, item in doc.get("paths", {}).items():
        for m in METHODS:
            if m in item:
                out[(m.upper(), path)] = (item[m], item)
    return out


def compare(contract: dict, impl: dict) -> list[dict]:
    rows = []
    ce, ie = endpoints(contract), endpoints(impl)
    for key in sorted(set(ce) | set(ie), key=lambda k: (k[1], k[0])):
        m, path = key
        diffs = []
        if key not in ie:
            diffs.append("E1 구현에 없음")
        elif key not in ce:
            diffs.append("E1 계약에 없음")
        else:
            (cop, citem), (iop, iitem) = ce[key], ie[key]
            cp, ip = params(contract, cop, citem), params(impl, iop, iitem)
            if cp != ip:
                diffs.append(f"E2 파라미터 계약-구현 {sorted(cp - ip)} / 구현-계약 {sorted(ip - cp)}")
            cr, ir = responses(contract, cop), responses(impl, iop)
            if set(cr) != set(ir):
                diffs.append(f"E3 응답 코드 계약 {sorted(cr)} ≠ 구현 {sorted(ir)}")
            cb, ib = body(contract, cop), body(impl, iop)
            if cb != ib:
                diffs += [f"E4 요청 본문 {d}" for d in diff_shape(cb, ib)][:5]
            for code in sorted(set(cr) & set(ir)):
                if cr[code] != ir[code]:
                    diffs += [f"E5 응답 {code} {d}" for d in diff_shape(cr[code], ir[code])][:5]
        rows.append({"endpoint": f"{m} {path}", "contract": key in ce, "impl": key in ie, "ok": not diffs, "diffs": diffs})
    return rows


def path_match(pattern: str, path: str) -> bool:
    if pattern.endswith("/**"):
        base = pattern[:-3]
        return path == base or path.startswith(base + "/")
    return fnmatch.fnmatchcase(path, pattern)


def check_routes(routes: dict, contracts: dict[str, dict]) -> list[dict]:
    """G1: 계약 엔드포인트 → 첫 매칭 라우트(order 순)의 메서드·대상 서비스."""
    want_host = {"chat": "chat-service", "catalog": "catalog-service"}
    rs = sorted(routes["routes"], key=lambda r: r["order"])
    rows = []
    for name, doc in contracts.items():
        for (m, path) in sorted(endpoints(doc), key=lambda k: (k[1], k[0])):
            concrete = path.replace("{", "x").replace("}", "")
            hit = next((r for r in rs if any(path_match(p, concrete) for p in r["paths"]) and (not r.get("methods") or m in r["methods"])), None)
            diffs = []
            if hit is None:
                diffs.append("G1 매칭 라우트 없음")
            elif want_host[name] not in hit["uri"]:
                diffs.append(f"G1 대상 {hit['uri']} ≠ {want_host[name]}")
            if hit is not None:
                try:
                    rt = float(hit.get("metadata", {}).get("response-timeout", "nan"))
                except (TypeError, ValueError):
                    rt = float("nan")
                is_sse = (m, path) == ("POST", "/api/chat/stream")
                if is_sse and not rt < 0:
                    diffs.append(f"G2 SSE 라우트 {hit['id']} 응답 타임아웃 해제 아님(response-timeout={hit.get('metadata', {}).get('response-timeout')})")
                if not is_sse and rt < 0:
                    diffs.append(f"G2 일반 라우트 {hit['id']} 응답 타임아웃이 해제됨")
            rows.append({"endpoint": f"{m} {path}", "route": hit["id"] if hit else "-", "ok": not diffs, "diffs": diffs})
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chat-impl", default=str(SVC / "chat-service/build/contract/chat-service-openapi.json"))
    ap.add_argument("--catalog-impl", default=str(SVC / "catalog-service/build/contract/catalog-service-openapi.json"))
    ap.add_argument("--routes", default=str(SVC / "api-gateway/build/contract/api-gateway-routes.json"))
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    contracts = {"chat": load(ROOT / "P3_설계/api/chat.yaml"), "catalog": load(ROOT / "P3_설계/api/catalog.yaml")}
    impls = {"chat": load(Path(a.chat_impl)), "catalog": load(Path(a.catalog_impl))}
    result = {k: compare(contracts[k], impls[k]) for k in contracts}
    result["gateway"] = check_routes(load(Path(a.routes)), contracts)
    print("| 서비스 | 엔드포인트 | 계약 | 구현 | 일치 | 차이 |\n|---|---|---|---|---|---|")
    for k in ("chat", "catalog"):
        for r in result[k]:
            print(f"| {k} | {r['endpoint']} | {'O' if r['contract'] else '-'} | {'O' if r['impl'] else '-'} | {'O' if r['ok'] else 'X'} | {'; '.join(r['diffs'])} |")
    print("\n| 게이트웨이 | 엔드포인트 | 매칭 라우트 | 일치 | 차이 |\n|---|---|---|---|---|")
    for r in result["gateway"]:
        print(f"| api-gateway | {r['endpoint']} | {r['route']} | {'O' if r['ok'] else 'X'} | {'; '.join(r['diffs'])} |")
    bad = sum(1 for k in result for r in result[k] if not r["ok"])
    total = sum(len(result[k]) for k in result)
    print(f"\n불일치 {bad} / {total}\n종합: {'PASS' if bad == 0 else 'FAIL'}")
    if a.json:
        Path(a.json).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
