"""워커 4종 — 2단계(혼합안, 설계서 G-2·§3.1).

① 검색 단계: search.run_search_stage(create_agent + 한도 미들웨어, chat-small) → 근거는 ToolMessage 에서 코드가 모은다.
② 생성 단계: 툴을 바인딩하지 않은 chat-large 스트림 1회(S4 는 안마다 1회)를 게이트(C-1~C-5)에 넣는다.
   사용자에게 가는 token 은 ②에서 게이트를 통과한 단위뿐이다.

재생성(critic 되돌림)은 이어 쓰기다: 보낸 문장을 "이미 보낸 문장"으로 넣고 보류 단위 자리만 다시 쓴다.
C-1~C-4 보류는 툴을 다시 부르지 않는다(state.retrieved 재사용). C-5 보류는 critique.research 일 때만 검색 단계를 1회 더 돈다.
"""
from __future__ import annotations

import asyncio
import difflib
import logging
import re
import time
from typing import Any, Literal

from langgraph.config import get_stream_writer
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from .. import spec
from ..context import LLMStreamInterrupted, LLMUnavailable, RequestCtx, ctx_of
from ..llm import log_model_call, model_name_of, usage_of
from ..logging_setup import log
from ..state import merge_by_id, seqno
from ..tools.evidence import tbd06_sufficient
from .gate import GateContext, check_unit, forbidden_from_evidence, prompt_fragments, s4_max_chars, split_sentences
from .prompts import GENERATION_RULES, generation_messages, variant_messages

LEAK = prompt_fragments(GENERATION_RULES)
from .search import run_search_stage

logger = logging.getLogger("agent.worker")


def _norm(s: str) -> str:
    return re.sub(r"[\s.,!?·'\"()\[\]{}~…:;-]+", "", s)


def is_near_duplicate(text: str, sent: set[str] | list[str], ratio: float = 0.85) -> bool:
    """이미 보낸 문장과 같은 말인가 — 공백·문장부호를 빼고, 한쪽이 다른 쪽에 통째로 들어 있거나(10자 이상)
    글자 유사도가 ratio 이상이면 같은 말로 본다. 재생성(critic 되돌림) 때 모델이 표현만 바꿔 같은 문장을
    다시 쓰는 문제(배포 실측: '반품 시 …지참해야 합니다' 3회 반복) 대응."""
    a = _norm(text)
    if not a:
        return True
    for s in sent:
        b = _norm(s)
        if not b:
            continue
        if a == b:
            return True
        short, long_ = (a, b) if len(a) <= len(b) else (b, a)
        if len(short) >= 10 and short in long_:
            return True
        if difflib.SequenceMatcher(None, a, b).ratio() >= ratio:
            return True
    return False


def emit(ev: dict) -> None:
    get_stream_writer()(ev)


def _question(state: dict) -> str:
    return state["request"]["message"]


class _Usage:
    def __init__(self) -> None:
        self.prompt = 0
        self.completion = 0
        self.model: str | None = None

    def add(self, chunk: Any) -> None:
        u = usage_of(chunk)
        self.prompt += u["prompt_tokens"]
        self.completion += u["completion_tokens"]
        self.model = model_name_of(chunk) or self.model

    def as_update(self, alias: str) -> dict:
        return {"model": self.model or alias, "prompt_tokens": self.prompt, "completion_tokens": self.completion}


def _chunk_text(chunk: Any) -> str:
    c = getattr(chunk, "content", "")
    if isinstance(c, str):
        return c
    if isinstance(c, list):   # 콘텐츠 블록 형식
        return "".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return ""


async def _search(ctx: RequestCtx, name: str, state: dict) -> tuple[list[dict], list[dict], Any]:
    sr = await run_search_stage(ctx, name, _question(state), state.get("entities") or {})
    return list(sr.collected.evidence.values()), list(sr.collected.facts.values()), sr


# ======================================================================= 문장 단위 워커(S1~S3)
def sentence_worker(name: str):
    nd = spec.node(name)

    async def fn(state: dict, config: RunnableConfig) -> Any:
        ctx = ctx_of(config)
        t_node = time.perf_counter()
        emit({"type": "agent", "node": nd["event_node"], "status": "start"})
        critique = state.get("critique") or {}
        first = critique.get("action") != "regenerate"
        loop = state.get("loop_count", 0)
        n0 = seqno(state)
        retrieved = list(state.get("retrieved") or [])
        upd: dict = {}
        tool_calls, outcome, trace_extra = 0, "reuse", {}
        products_totals: list[int] = []
        hits: list[dict] = []

        if first or critique.get("research"):
            new_ev, facts, sr = await _search(ctx, name, state)
            tool_calls, outcome = len(sr.tool_calls), sr.outcome
            products_totals, hits = sr.collected.products_totals, sr.collected.hits
            trace_extra["tool_errors"] = sr.collected.errors
            retrieved = merge_by_id(retrieved, new_ev)
            if new_ev:
                upd["retrieved"] = new_ev
            if facts and "facts" in nd["writes"]:
                upd["facts"] = facts

        passed: list[dict] = []
        held: list[dict] = []
        emitted = 0

        def send(text: str, unit: dict) -> None:
            nonlocal emitted
            emit({"type": "token", "seq": n0 + emitted, "text": text})
            emitted += 1
            passed.append(unit)

        evidence = retrieved
        generate = True
        if name == "faq_agent":
            evidence = [e for e in retrieved if e.get("kind") in ("policy", "faq")]
            if first or critique.get("research"):
                ok, bm25_only = tbd06_sufficient(hits, spec.limits()["relevance_rank_max"])
                trace_extra["tbd06"] = {"sufficient": ok, "bm25_only": bm25_only}
                if not ok:                              # 관련도 미달 → 생성하지 않음(AC-FR08-1)
                    generate, evidence = False, []
        if name == "product_agent" and first and products_totals and products_totals[0] == 0:
            # C-5 예외(설계서 §6.4, AC-FR02-1): 조건에 맞는 상품 0개 → 없음 + 완화 제안(kind=absence, 근거 ID 없음)
            at = _absence_text(state.get("entities") or {})
            send(at, {"id": f"{name}-p{loop}-absence", "kind": "absence", "text": at, "evidence_ids": [], "seq": n0})
            evidence = [e for e in retrieved if e.get("kind") == "product"]
            generate = bool(evidence)                   # 완화 재조회로 찾은 상품이 있을 때만 이어서 쓴다
        if generate and not evidence:
            # 근거 0개(검색 실패·한도 초과·타임아웃) — 같은 근거로 생성해도 모든 사실 문장이 C-5 이므로 모델을 부르지 않고 C-5 보류
            held.append({"unit": {"id": f"{name}-p{loop}-none", "text": ""}, "rule": "C-5", "detail": "근거 없음(검색 결과 0)"})
            generate = False

        usage = _Usage()
        if generate:
            sent_units = list(state.get("passed_units") or [])
            sent = [u.get("text", "") for u in sent_units if u.get("text")]
            held_prompt = [] if first else [{"text": h["unit"].get("text", ""), "rule": h["rule"], "detail": h.get("detail")}
                                             for h in (state.get("held_units") or []) if h["unit"].get("text")]
            msgs = generation_messages(name, _question(state), state["request"].get("history") or [], evidence, sent, held_prompt)
            gc = GateContext(evidence=evidence, user_text=_question(state),
                             forbidden=list(ctx.settings.forbidden_expressions) + forbidden_from_evidence(retrieved),
                             sent_texts=set(sent), leak_markers=LEAK)
            alias = ctx.settings.chat_large_alias
            timeout = min(float(nd["generation_s"]), ctx.remaining())
            idx = 0
            prev_model = (state.get("usage") or {}).get("model")

            def handle(sentence: str) -> None:
                nonlocal idx
                v = check_unit(sentence, gc)
                if not v.text or is_near_duplicate(v.text, gc.sent_texts):
                    return                              # 이어 쓰기에서 이미 보낸 문장(표현만 바꾼 것 포함)을 반복하면 버린다
                uid = f"{name}-p{loop}-u{idx}"
                idx += 1
                if v.ok:
                    gc.sent_texts.add(v.text)
                    send(v.text, {"id": uid, "kind": "fact", "text": v.text, "evidence_ids": v.evidence_ids, "seq": n0 + emitted})
                else:
                    held.append({"unit": {"id": uid, "text": v.text}, "rule": v.rule, "detail": v.detail})

            got_first = False
            t0 = time.perf_counter()
            try:
                async with asyncio.timeout(max(0.05, timeout)):
                    model = ctx.model("gen", alias, timeout)
                    buf = ""
                    async for chunk in model.astream(msgs):
                        usage.add(chunk)
                        text = _chunk_text(chunk)
                        if not text:
                            continue
                        if not got_first:
                            got_first = True
                            # 재생성 패스에서 응답 모델이 바뀌면(폴백) 문맥이 이어지지 않으므로 reset 후 보낸 단위를 다시 보낸다(설계서 §5.4)
                            if not first and prev_model and usage.model and usage.model != prev_model and sent:
                                emit({"type": "reset", "reason": f"응답 모델이 바뀌어({usage.model}) 답변을 다시 보냅니다"})
                                for s in sent:
                                    emit({"type": "token", "seq": n0 + emitted, "text": s})
                                    emitted += 1
                        buf += text
                        sents, buf = split_sentences(buf, final=False)
                        for s in sents:
                            handle(s)
                    for s in split_sentences(buf, final=True)[0]:
                        handle(s)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 — 타임아웃(asyncio.timeout → TimeoutError)·연결 오류·모델 오류
                log_model_call(alias, "gen", t0, usage.as_update(alias), f"error:{type(e).__name__}")
                if got_first:
                    raise LLMStreamInterrupted(f"생성 스트림 중단({type(e).__name__})") from None
                raise LLMUnavailable(f"생성 모델 호출 실패({type(e).__name__})") from None
            log_model_call(alias, "gen", t0, usage.as_update(alias), "ok")
            upd["usage"] = usage.as_update(alias)

        upd.update({"passed_units": passed, "held_units": held,
                    "trace": [{"node": name, "pass": loop, "ms": int((time.perf_counter() - t_node) * 1000),
                               "alias": ctx.settings.chat_large_alias, "tokens": emitted, "tool_calls": tool_calls,
                               "outcome": outcome, "held": [h["rule"] for h in held], **trace_extra}]})
        emit({"type": "agent", "node": nd["event_node"], "status": "end"})
        return Command(goto="critic", update=upd)

    fn.__name__ = name
    fn.__annotations__["return"] = Command[Literal["critic"]]
    return fn


def _absence_text(entities: dict) -> str:
    if entities.get("color"):
        hint = "색상 조건을 빼고 다시 찾아볼까요?"
    elif isinstance(entities.get("max_price"), (int, float)) and entities["max_price"] > 0:
        up = int(-(-entities["max_price"] * 1.2 // 1000) * 1000)
        hint = f"가격 상한을 {up:,}원으로 올려 볼까요?"
    elif entities.get("material"):
        hint = "소재 조건을 빼고 다시 찾아볼까요?"
    else:
        hint = "조건을 조금 넓혀서 다시 찾아볼까요?"
    return f"조건에 맞는 상품이 없어요. {hint}"


# ======================================================================= 안 단위 워커(S4)
def variant_worker(name: str):
    nd = spec.node(name)

    async def fn(state: dict, config: RunnableConfig) -> Any:
        ctx = ctx_of(config)
        lim = spec.limits()
        t_node = time.perf_counter()
        emit({"type": "agent", "node": nd["event_node"], "status": "start"})
        critique = state.get("critique") or {}
        first = critique.get("action") != "regenerate"
        p = sum(1 for t in state.get("trace", []) if t.get("node") == name)
        n0 = seqno(state)
        retries = dict(state.get("variant_retries") or {})
        retrieved = list(state.get("retrieved") or [])
        upd: dict = {}
        tool_calls, outcome, trace_extra = 0, "reuse", {}
        if first:
            new_ev, _facts, sr = await _search(ctx, name, state)
            tool_calls, outcome = len(sr.tool_calls), sr.outcome
            trace_extra["tool_errors"] = sr.collected.errors
            retrieved = merge_by_id(retrieved, new_ev)
            if new_ev:
                upd["retrieved"] = new_ev
        todo = [1, 2, 3] if first else list(critique.get("variants") or [])
        prev_reason = {str(h["unit"].get("variant")): h.get("detail") for h in (state.get("held_units") or [])}
        req = state["request"]
        evidence = [e for e in retrieved if e.get("kind") in ("product", "promotion", "brand_guide")]
        forbidden = list(dict.fromkeys(list(ctx.settings.forbidden_expressions) + forbidden_from_evidence(retrieved)))
        max_chars = s4_max_chars(req.get("channel"), req.get("length"))
        gc = GateContext(evidence=evidence, user_text=_question(state), forbidden=forbidden, max_chars=max_chars,
                         leak_markers=LEAK)
        passed, held, variants, warnings, emitted = [], [], {}, [], 0
        usage = _Usage()
        alias = ctx.settings.chat_large_alias
        for i, v in enumerate(todo):
            if ctx.remaining() < lim["min_budget_s_for_regen"]:     # 안 n 시작 전 남은 예산 < 25초 → 안 n~3 제외(S4-budget)
                for rest in todo[i:]:
                    variants[str(rest)] = {"variant": rest, "status": "excluded", "reason": "시간 예산 초과"}
                warnings.append(f"안 {v}~{todo[-1]}: 시간 예산 초과" if v != todo[-1] else f"안 {v}: 시간 예산 초과")
                break
            if not evidence:
                held.append({"unit": {"id": f"v{v}", "variant": v, "text": ""}, "rule": "C-5", "detail": "근거 없음"})
                continue
            msgs = variant_messages(_question(state), evidence, v, req.get("channel"), req.get("tone"), max_chars,
                                    forbidden, prev_reason.get(str(v)) if not first else None)
            timeout = min(float(lim["variant_timeout_s"]), ctx.remaining())
            got_first, text = False, ""
            t0 = time.perf_counter()
            try:
                async with asyncio.timeout(max(0.05, timeout)):
                    model = ctx.model("gen", alias, timeout)
                    async for chunk in model.astream(msgs):
                        usage.add(chunk)
                        piece = _chunk_text(chunk)
                        if piece:
                            got_first = True
                            text += piece
            except TimeoutError:                          # 안 하나 20초 초과 → 그 안 보류(C-5 아님, 사유 "생성 시간 초과")
                log_model_call(alias, "gen", t0, usage.as_update(alias), "timeout")
                held.append({"unit": {"id": f"v{v}", "variant": v, "text": ""}, "rule": "TIMEOUT", "detail": "생성 시간 초과"})
                continue
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                log_model_call(alias, "gen", t0, usage.as_update(alias), f"error:{type(e).__name__}")
                if got_first:
                    raise LLMStreamInterrupted(f"생성 스트림 중단({type(e).__name__})") from None
                raise LLMUnavailable(f"생성 모델 호출 실패({type(e).__name__})") from None
            log_model_call(alias, "gen", t0, usage.as_update(alias), "ok")
            verdict = check_unit(text, gc)
            if verdict.ok and verdict.text:
                emit({"type": "token", "seq": n0 + emitted, "text": verdict.text, "variant": v})
                emitted += 1
                passed.append({"id": f"v{v}", "kind": "fact", "variant": v, "text": verdict.text,
                               "evidence_ids": verdict.evidence_ids, "seq": n0 + emitted - 1})
                variants[str(v)] = {"variant": v, "status": "regenerated" if retries.get(str(v), 0) > 0 else "ok"}
            else:
                held.append({"unit": {"id": f"v{v}", "variant": v, "text": verdict.text},
                             "rule": verdict.rule or "C-5", "detail": verdict.detail or "빈 문구"})
        upd.update({"passed_units": passed, "held_units": held, "variants": variants, "warnings": warnings,
                    "trace": [{"node": name, "pass": p, "ms": int((time.perf_counter() - t_node) * 1000), "alias": alias,
                               "tokens": emitted, "tool_calls": tool_calls, "outcome": outcome,
                               "held": [h["rule"] for h in held], **trace_extra}]})
        if usage.prompt or usage.completion or usage.model or todo:
            upd["usage"] = usage.as_update(alias)
        emit({"type": "agent", "node": nd["event_node"], "status": "end"})
        return Command(goto="critic", update=upd)

    fn.__name__ = name
    fn.__annotations__["return"] = Command[Literal["critic"]]
    return fn


def worker(name: str):
    return variant_worker(name) if spec.node(name)["unit"] == "variant" else sentence_worker(name)


__all__ = ["worker", "emit", "log"]
