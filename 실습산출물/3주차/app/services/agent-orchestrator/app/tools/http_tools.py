"""툴 5종 — retrieval-service·catalog-service 를 httpx 로 부른다(설계서 §6, 툴 계약 app/tools/contracts/*.json).

- 입력 이름 → API 파라미터: 계약의 x-api-mapping(body.* / query:* / path:* / tool)을 그대로 해석한다.
- 오류: 예외를 던지지 않고 error.schema.json 형식 {"error": {code, message, retryable, upstream, http_status, request_id}} 을 돌려준다.
  HTTP 매핑은 error.schema.json x-http-mapping(400 BAD_INPUT, 404 NOT_FOUND, 5xx·연결 실패 UPSTREAM_ERROR, 타임아웃 TIMEOUT).
- retryable 오류는 검색 단계 남은 시간 안에서 같은 입력으로 1회 재시도(limits.tool_retry_max, 툴 호출 1회 안 — N에 안 들어감).
- 툴 1회 타임아웃 = min(툴 timeout_s 5초, 검색 단계 남은 시간).
- 응답이 계약 output_schema 에 맞지 않으면 "계약 오류" → UPSTREAM_ERROR(설계에 행이 없어 이 구현이 정함. code 마다 retryable 값은 하나라 true).
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import date, datetime
from typing import Any

import httpx
from jsonschema import Draft202012Validator
from langchain_core.tools import StructuredTool

from .. import spec
from ..context import KST, RequestCtx
from ..logging_setup import log

logger = logging.getLogger("agent.tools")
UPSTREAM = {"search_hybrid": "retrieval-service", "search_graph": "retrieval-service",
            "get_products": "catalog-service", "get_promotions": "catalog-service", "get_categories": "catalog-service"}
_CATEGORY_CACHE: dict[str, list[dict]] = {}   # get_categories: 프로세스 안 캐시(계약 description)


class ToolFailure(Exception):
    def __init__(self, code: str, message: str, http_status: int | None):
        super().__init__(message)
        self.code, self.message, self.http_status = code, message, http_status


def _validator(kind: str, name: str) -> Draft202012Validator:
    return Draft202012Validator(spec.tool_contracts()[name][kind])


def error_result(name: str, code: str, message: str, http_status: int | None, request_id: str) -> dict:
    return {"error": {"code": code, "message": message[:300], "retryable": spec.http_retryable()[code],
                      "upstream": UPSTREAM[name], "http_status": http_status, "request_id": request_id}}


def _map_status(status: int) -> str:
    if status == 400:
        return "BAD_INPUT"
    if status == 404:
        return "NOT_FOUND"
    return "UPSTREAM_ERROR"   # 5xx(500·502·503·504) 및 그 밖의 비정상 상태


class ToolClient:
    """요청 하나의 툴 실행기. stage_deadline = 검색 단계가 끝나야 하는 단조 시각."""

    def __init__(self, ctx: RequestCtx, stage_deadline: float):
        self.ctx = ctx
        self.stage_deadline = stage_deadline
        self.http = ctx.deps.http
        self.limits = spec.limits()
        self.calls: list[dict] = []   # trace 용(이름·결과 코드·재시도 수)

    # ------------------------------------------------------------ 공통 HTTP
    def _timeout(self, name: str) -> float:
        left = min(self.stage_deadline, self.ctx.deadline) - self.ctx.deps.clock()
        return max(0.05, min(float(spec.tool_contracts()[name]["timeout_s"]), left))

    async def _request(self, name: str, method: str, url: str, *, params: dict | None = None,
                       body: dict | None = None, allow_404: bool = False) -> Any:
        headers = {"X-Request-Id": self.ctx.request_id}
        try:
            r = await asyncio.wait_for(
                self.http.request(method, url, params=params, json=body, headers=headers, timeout=self._timeout(name)),
                timeout=self._timeout(name))
        except (httpx.TimeoutException, asyncio.TimeoutError):
            raise ToolFailure("TIMEOUT", f"{UPSTREAM[name]} {self.limits['tool_timeout_s']}초 초과", None)
        except httpx.HTTPError as e:   # 연결 실패(DNS·거부)
            raise ToolFailure("UPSTREAM_ERROR", f"{UPSTREAM[name]} 연결 실패({type(e).__name__})", None)
        if allow_404 and r.status_code == 404:
            return None
        if r.status_code >= 400:
            msg = ""
            try:
                msg = str(r.json().get("message", ""))[:200]
            except Exception:  # noqa: BLE001
                msg = r.text[:200]
            raise ToolFailure(_map_status(r.status_code), f"{UPSTREAM[name]} {r.status_code} {msg}".strip(), r.status_code)
        try:
            return r.json()
        except ValueError:
            raise ToolFailure("UPSTREAM_ERROR", f"{UPSTREAM[name]} 계약 오류: JSON 아님", r.status_code)

    # ------------------------------------------------------------ 툴 본체(계약 x-api-mapping)
    async def _search_hybrid(self, a: dict) -> dict:
        body = {k: a[k] for k in ("query", "top_k", "filters") if k in a}                # body.query·top_k·filters
        return await self._request("search_hybrid", "POST", f"{self.ctx.settings.retrieval_url}/search/hybrid", body=body)

    async def _search_graph(self, a: dict) -> dict:
        body = {"query": a["query"], "at": a.get("at") or self.ctx.now.isoformat()}     # body.query·at(기본 = 요청 시각)
        return await self._request("search_graph", "POST", f"{self.ctx.settings.retrieval_url}/search/graph", body=body)

    async def _get_products(self, a: dict) -> dict:
        base = f"{self.ctx.settings.catalog_url}/api/catalog/products"
        if a.get("ids"):                                                                  # path:productId(id 마다)
            items, missing = [], []
            for pid in a["ids"]:
                p = await self._request("get_products", "GET", f"{base}/{pid}", allow_404=True)
                (missing.append(pid) if p is None else items.append(p))
            return {"items": items, "total": len(items), "missing_ids": missing}
        q = {"q": "q", "category_id": "categoryId", "material": "material", "color": "color",
             "min_price": "minPrice", "max_price": "maxPrice", "size": "size"}
        params = {q[k]: a[k] for k in q if k in a}
        page = await self._request("get_products", "GET", base, params=params)
        if isinstance(page, dict):
            page = {k: v for k, v in page.items() if k not in ("page", "size")}           # x-omitted
        return page

    async def _get_promotions(self, a: dict) -> dict:
        base = f"{self.ctx.settings.catalog_url}/api/catalog/promotions"
        at = a.get("at")
        if a.get("ids"):                                                                  # path:promotionId(종료 포함)
            items, missing = [], []
            for prid in a["ids"]:
                p = await self._request("get_promotions", "GET", f"{base}/{prid}", allow_404=True)
                (missing.append(prid) if p is None else items.append(p))
            out = {"items": items, "missing_ids": missing}
        else:
            q = {"product_id": "productId", "category_id": "categoryId", "channel": "channel", "at": "activeAt"}
            params = {q[k]: a[k] for k in q if k in a}
            page = await self._request("get_promotions", "GET", base, params=params)
            out = {k: v for k, v in page.items() if k not in ("page", "size", "total")} if isinstance(page, dict) else page
        if isinstance(out, dict) and isinstance(out.get("items"), list):
            day = _kst_date(at) if at else self.ctx.now.astimezone(KST).date()
            for it in out["items"]:                                                       # x-filled-by-tool: items[].active
                if isinstance(it, dict):
                    it["active"] = _active(it, day)
        return out

    async def _get_categories(self, a: dict) -> dict:
        key = self.ctx.settings.catalog_url
        if key not in _CATEGORY_CACHE:
            rows = await self._request("get_categories", "GET", f"{self.ctx.settings.catalog_url}/api/catalog/categories")
            if not isinstance(rows, list):
                raise ToolFailure("UPSTREAM_ERROR", "catalog-service 계약 오류: categories 가 배열이 아님", 200)
            _CATEGORY_CACHE[key] = [{"id": r.get("id"), "name": r.get("name"), "parent_id": r.get("parent_id")} for r in rows
                                    if isinstance(r, dict)]
        rows = _CATEGORY_CACHE[key]
        name = a.get("name")
        if not name:
            return {"items": rows}
        exact = [r for r in rows if r["name"] == name]
        return {"items": exact or [r for r in rows if name in (r["name"] or "") or (r["name"] or "") in name]}

    # ------------------------------------------------------------ 진입점
    async def call(self, name: str, args: dict) -> dict:
        rid = self.ctx.request_id
        args = {k: v for k, v in (args or {}).items() if v is not None}
        bad = sorted(_validator("input_schema", name).iter_errors(args), key=lambda e: list(e.path))
        if bad:   # 계약 input_schema 위반 — 업스트림을 부르지 않고 BAD_INPUT(모델이 입력을 고쳐 다시 부를 수 있음)
            res = error_result(name, "BAD_INPUT", f"입력 오류: {bad[0].message[:150]}", None, rid)
            self.calls.append({"tool": name, "code": "BAD_INPUT", "retries": 0})
            return res
        fn = getattr(self, f"_{name}")
        retries = 0
        while True:
            try:
                out = await fn(args)
                errs = list(_validator("output_schema", name).iter_errors(out))
                if errs:
                    raise ToolFailure("UPSTREAM_ERROR", f"{UPSTREAM[name]} 계약 오류: {errs[0].message[:150]}", 200)
                self.calls.append({"tool": name, "code": "OK", "retries": retries})
                return out
            except ToolFailure as f:
                retryable = spec.http_retryable()[f.code]
                left = min(self.stage_deadline, self.ctx.deadline) - self.ctx.deps.clock()
                if retryable and retries < self.limits["tool_retry_max"] and left > 0.1:
                    retries += 1
                    continue
                log(logger, logging.WARNING, "tool_error", tool=name, code=f.code, http_status=f.http_status, retries=retries)
                self.calls.append({"tool": name, "code": f.code, "retries": retries})
                return error_result(name, f.code, f.message, f.http_status, rid)

    def langchain_tools(self, names: list[str]) -> list[StructuredTool]:
        """create_agent 에 붙일 툴. args_schema = 계약 input_schema(dict) — langchain-core 1.8 은 dict 스키마 입력을
        검증하지 않고 그대로 넘기므로(설치본 tools/base.py _parse_input) call() 이 jsonschema 로 검증한다."""
        out = []
        for name in names:
            c = spec.tool_contracts()[name]
            schema = {k: v for k, v in c["input_schema"].items() if k != "$schema"}

            def make(n: str):
                async def run(**kwargs: Any) -> str:
                    return json.dumps(await self.call(n, kwargs), ensure_ascii=False)
                return run

            out.append(StructuredTool.from_function(coroutine=make(name), name=name, description=c["description"],
                                                    args_schema=schema))
        return out


def _kst_date(at: str) -> date:
    return datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone(KST).date()


def _active(p: dict, day: date) -> bool:
    try:
        return date.fromisoformat(p["starts_on"]) <= day <= date.fromisoformat(p["ends_on"])
    except (KeyError, TypeError, ValueError):
        return False


def clear_category_cache() -> None:
    _CATEGORY_CACHE.clear()
