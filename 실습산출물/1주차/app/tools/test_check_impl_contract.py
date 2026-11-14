"""check_impl_contract.py 음성 시험 — 구현 덤프 사본을 변조해 규칙마다 불일치(FAIL)가 나는지 확인한다.

사용: uv run --with pyyaml app/tools/test_check_impl_contract.py   (먼저 세 서비스 test 를 돌려 build/contract 덤프를 만든다)
"""
from __future__ import annotations

import copy
import io
import json
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_impl_contract as c  # noqa: E402

CHAT = c.SVC / "chat-service/build/contract/chat-service-openapi.json"
CAT = c.SVC / "catalog-service/build/contract/catalog-service-openapi.json"
ROUTES = c.SVC / "api-gateway/build/contract/api-gateway-routes.json"


def schema_of(doc, ref_holder):
    ref = ref_holder["$ref"].split("/")[-1]
    return doc["components"]["schemas"][ref]


def m_drop_path(d):            # E1
    d["paths"].pop("/api/catalog/stores")


def m_extra_path(d):           # E1(구현에만)
    d["paths"]["/api/catalog/secret"] = {"get": {"responses": {"200": {"description": "x"}}}}


def m_param_required(d):       # E2
    for p in d["paths"]["/api/catalog/products"]["get"]["parameters"]:
        if p["name"] == "page":
            p["required"] = True


def m_drop_param(d):           # E2
    ps = d["paths"]["/api/catalog/products"]["get"]["parameters"]
    ps[:] = [p for p in ps if p["name"] != "q"]


def m_drop_404(d):             # E3
    d["paths"]["/api/catalog/products/{productId}"]["get"]["responses"].pop("404")


def m_rename_resp_prop(d):     # E5
    sch = d["paths"]["/api/catalog/products/{productId}"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    s = schema_of(d, sch)
    props = s["properties"]
    k = sorted(props)[0]
    props[k + "_x"] = props.pop(k)


def m_chat_body_required(d):   # E4
    sch = d["paths"]["/api/chat/stream"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    s = schema_of(d, sch)
    s["required"] = [r for r in s.get("required", []) if r != "message"]


def r_route_target(r):         # G1
    for x in r["routes"]:
        if x["id"] == "catalog":
            x["uri"] = "http://chat-service.app:8081"


def r_route_method(r):         # G1
    for x in r["routes"]:
        if x["id"] == "chat-stream":
            x["methods"] = ["GET"]
        if x["id"] == "chat":
            x["methods"] = ["GET"]


def comp(d, name):
    return d["components"]["schemas"][name]


def m_nested_rename(d):        # E5 재귀(페이지 래퍼 안쪽) — 검수관 T1
    props = comp(d, "Conversation")["properties"]
    props["name"] = props.pop("title")


def m_enum_change(d):          # E5 재귀 enum — 검수관 T6
    props = comp(d, "Message")["properties"]
    role = props["role"]
    role.setdefault("enum", []).append("system")


def m_type_change(d):          # E5 재귀 type — 검수관 T7
    comp(d, "Message")["properties"]["created_at"] = {"type": "integer"}


def m_nullable_change(d):      # E5 재귀 nullable
    for name, s in d["components"]["schemas"].items():
        for k, v in s.get("properties", {}).items():
            if isinstance(v, dict) and v.get("nullable"):
                v["nullable"] = False
                return
    raise AssertionError("nullable 속성이 없음 — 사례가 헛돎")


def r_drop_sse_route(r):       # G2 — 검수관 T4
    r["routes"] = [x for x in r["routes"] if x["id"] != "chat-stream"]


def r_drop_sse_timeout(r):     # G2 — 검수관 T5
    for x in r["routes"]:
        if x["id"] == "chat-stream":
            x["metadata"].pop("response-timeout", None)


CASES = [
    ("E1 구현에서 경로 삭제", "catalog", m_drop_path), ("E1 계약에 없는 경로 추가", "catalog", m_extra_path),
    ("E2 page required=true", "catalog", m_param_required), ("E2 파라미터 q 삭제", "catalog", m_drop_param),
    ("E3 404 응답 삭제", "catalog", m_drop_404), ("E5 응답 속성 이름 변경", "catalog", m_rename_resp_prop),
    ("E4 요청 required 에서 message 제거", "chat", m_chat_body_required),
    ("G1 catalog 라우트 대상 변경", "routes", r_route_target), ("G1 POST 허용 라우트 없음", "routes", r_route_method),
    ("E5 페이지 래퍼 안 Conversation.title → name(T1)", "chat", m_nested_rename),
    ("E5 Message.role enum 에 system 추가(T6)", "chat", m_enum_change),
    ("E5 Message.created_at 타입 integer(T7)", "chat", m_type_change),
    ("E5 nullable 속성을 nullable:false 로", "chat", m_nullable_change),
    ("G2 chat-stream 라우트 삭제(T4)", "routes", r_drop_sse_route),
    ("G2 SSE 응답 타임아웃 해제 삭제(T5)", "routes", r_drop_sse_timeout),
]


def run(chat: Path, cat: Path, routes: Path) -> str:
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = c.main(["--chat-impl", str(chat), "--catalog-impl", str(cat), "--routes", str(routes)])
    return "PASS" if rc == 0 else "FAIL"


def main() -> int:
    ok = True
    print("| 사례 | 기대 | 결과 |\n|---|---|---|")
    base = run(CHAT, CAT, ROUTES)
    print(f"| 원본 | PASS | {base} |")
    ok &= base == "PASS"
    src = {"chat": json.loads(CHAT.read_text(encoding="utf-8")), "catalog": json.loads(CAT.read_text(encoding="utf-8")),
           "routes": json.loads(ROUTES.read_text(encoding="utf-8"))}
    with tempfile.TemporaryDirectory() as td:
        for name, target, fn in CASES:
            docs = copy.deepcopy(src)
            fn(docs[target])
            paths = {}
            for k, v in docs.items():
                paths[k] = Path(td) / f"{k}.json"
                paths[k].write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
            v = run(paths["chat"], paths["catalog"], paths["routes"])
            print(f"| {name} | FAIL | {v} |")
            ok &= v == "FAIL"
    print(f"\n종합: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
