"""W1-P3-04 개정 1 — create_agent 스트림 필터·반복 상한 실측(가짜 모델, 네트워크 없음)."""
import asyncio, json, re
from importlib.metadata import version
from langchain.agents import create_agent
from langchain.agents.middleware import ToolCallLimitMiddleware, ModelCallLimitMiddleware
from langchain.messages import AIMessage
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.tools import tool
from langgraph.errors import GraphRecursionError

print("versions:", {k: version(k) for k in ("langchain", "langgraph", "langchain-core")})

@tool
def get_products(q: str) -> str:
    """상품 조회(가짜)"""
    return '{"items":[],"total":0}'

class FM(GenericFakeChatModel):
    def bind_tools(self, tools, **kw):
        return self


from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessageChunk
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult


class StreamFM(BaseChatModel):
    """텍스트 청크를 먼저, tool_call_chunks 를 턴 끝에 보내는 가짜 모델(OpenAI 호환 스트림 순서를 흉내)."""
    turns: list

    @property
    def _llm_type(self):
        return "stream-fake"

    def bind_tools(self, tools, **kw):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        m = self.turns.pop(0)
        return ChatResult(generations=[ChatGeneration(message=m)])

    def _stream(self, messages, stop=None, run_manager=None, **kw):
        m = self.turns.pop(0)
        for w in re.findall(r"\S+\s*", m.content):
            ch = ChatGenerationChunk(message=AIMessageChunk(content=w, id=m.id))
            if run_manager:
                run_manager.on_llm_new_token(w, chunk=ch)
            yield ch
        for i, tc in enumerate(m.tool_calls):
            ch = ChatGenerationChunk(message=AIMessageChunk(content="", id=m.id, tool_call_chunks=[
                {"name": tc["name"], "args": json.dumps(tc["args"]), "id": tc["id"], "index": i}]))
            if run_manager:
                run_manager.on_llm_new_token("", chunk=ch)
            yield ch

def model(n_tools: int, stream: bool):
    turns = [AIMessage(content=f"도구전문장{i}. 검색할게요.", id=f"ai-{i}",
                       tool_calls=[{"name": "get_products", "args": {"q": "x"}, "id": f"t{i}"}]) for i in range(n_tools)]
    turns.append(AIMessage(content="최종 첫 문장입니다. 최종 둘째 문장입니다.", id="ai-final"))
    return FM(messages=iter(turns), disable_streaming=not stream)

async def filter_test():
    print("\n## A. 스트림 필터 — 툴 호출 턴에 텍스트가 있는 경우(툴 1회 → 최종)")
    turns = [AIMessage(content="도구전문장0. 검색할게요.", id="ai-0", tool_calls=[{"name": "get_products", "args": {"q": "x"}, "id": "t0"}]),
             AIMessage(content="최종 첫 문장입니다. 최종 둘째 문장입니다.", id="ai-final")]
    agent = create_agent(StreamFM(turns=turns), tools=[get_products], system_prompt="s", name="product_agent")
    order = []
    by_node, per_msg, tool_turns = [], {}, set()
    async for mode, data in agent.astream({"messages": [{"role": "user", "content": "hi"}]}, {"recursion_limit": 25},
                                          stream_mode=["messages", "updates"]):
        if mode == "messages":
            chunk, meta = data
            order.append(("chunk", chunk.id, chunk.content, bool(getattr(chunk, "tool_call_chunks", None))))
            if meta.get("langgraph_node") == "model" and isinstance(chunk.content, str) and chunk.content:
                by_node.append(chunk.content)
                per_msg.setdefault(chunk.id, []).append(chunk.content)
            if getattr(chunk, "tool_call_chunks", None):
                tool_turns.add(chunk.id)
        else:
            for node, upd in data.items():
                for m in (upd or {}).get("messages", []) if isinstance(upd, dict) else []:
                    if getattr(m, "tool_calls", None):
                        tool_turns.add(m.id)
    naive = "".join(by_node)
    final_only = "".join(t for mid, parts in per_msg.items() if mid not in tool_turns for t in parts)
    print("A1 langgraph_node=='model' 필터만:", repr(naive))
    print("A1 판정:", "툴 호출 턴 텍스트 섞임" if "도구전문장" in naive else "섞이지 않음")
    print("A2 '툴 호출 없는 AI 메시지(id)'만:", repr(final_only))
    print("A2 판정:", "최종 턴만" if "도구전문장" not in final_only and "최종" in final_only else "실패")
    first_tc = next(i for i, o in enumerate(order) if o[3]) if any(o[3] for o in order) else None
    print("A3 청크 순서(앞 6개):", order[:6], "· 첫 tool_call_chunk 위치:", first_tc)
    print("A3 툴 호출 턴 id:", sorted(tool_turns), "— 판정 시점: 그 턴의 updates(model 노드 완료) 이후. 즉 턴이 끝나기 전에는 tool_calls 유무를 확정할 수 없음")

async def two_phase_test():
    print("\n## B. 2단계(수집은 코드, 생성은 툴 없는 모델 스트림) — 생성 스트림 청크 전부가 최종 답변인지")
    gen = GenericFakeChatModel(messages=iter([AIMessage(content="최종 첫 문장입니다. 최종 둘째 문장입니다.")]))
    chunks = [c async for c in gen.astream("prompt")]
    has_tc = any(getattr(c, "tool_call_chunks", None) for c in chunks)
    print("B1 청크 수:", len(chunks), "tool_call_chunks 있음:", has_tc, "본문:", repr("".join(c.content for c in chunks)))

def limit_test():
    print("\n## C. 반복 상한 — 순차 툴 N회에 필요한 최소 recursion_limit(미들웨어 없음 / 있음)")
    rows = []
    for mw in (False, True):
        for n in (1, 2, 3, 4, 5):
            need = None
            for rl in range(1, 40):
                middleware = [ModelCallLimitMiddleware(run_limit=n + 1, exit_behavior="end"),
                              ToolCallLimitMiddleware(run_limit=n, exit_behavior="continue")] if mw else []
                a = create_agent(model(n, False), tools=[get_products], system_prompt="s", middleware=middleware)
                try:
                    a.invoke({"messages": [{"role": "user", "content": "hi"}]}, {"recursion_limit": rl})
                    need = rl
                    break
                except GraphRecursionError:
                    continue
            rows.append((mw, n, need))
            print(f"C 미들웨어={mw} 순차 툴 {n}회 → 최소 recursion_limit {need}")
    print("\n## D. 상한 초과 동작(ToolCallLimit run_limit=2, continue / ModelCallLimit run_limit=3, end), 모델은 툴 4회 시도")
    a = create_agent(model(4, False), tools=[get_products], system_prompt="s",
                     middleware=[ModelCallLimitMiddleware(run_limit=3, exit_behavior="end"),
                                 ToolCallLimitMiddleware(run_limit=2, exit_behavior="continue")])
    out = a.invoke({"messages": [{"role": "user", "content": "hi"}]}, {"recursion_limit": 50})
    for m in out["messages"]:
        print("D", type(m).__name__, repr(str(m.content)[:90]), getattr(m, "tool_calls", "") and "tool_calls")
    print("\n## E. recursion_limit 8 에서 순차 툴 4회(검수관 q4 재현, 미들웨어 없음)")
    try:
        create_agent(model(4, False), tools=[get_products], system_prompt="s").invoke(
            {"messages": [{"role": "user", "content": "hi"}]}, {"recursion_limit": 8})
        print("E 결과: 완료")
    except GraphRecursionError as e:
        print("E 결과: GraphRecursionError", str(e).splitlines()[0][:80])

asyncio.run(filter_test())
asyncio.run(two_phase_test())
limit_test()


def thread_test():
    print("\n## F. 체크포인터 + 같은 thread_id 재호출 시 누적 리듀서(operator.add) 동작")
    import operator
    from typing import Annotated, TypedDict
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import StateGraph, START, END

    class S(TypedDict, total=False):
        warnings: Annotated[list, operator.add]

    def node(state):
        return {"warnings": ["턴 경고"]}
    g = StateGraph(S); g.add_node("n", node); g.add_edge(START, "n"); g.add_edge("n", END)
    app = g.compile(checkpointer=InMemorySaver())
    a1 = app.invoke({}, {"configurable": {"thread_id": "conversation-c01"}})
    a2 = app.invoke({}, {"configurable": {"thread_id": "conversation-c01"}})
    b = app.invoke({}, {"configurable": {"thread_id": "request-r02"}})
    print("F1 같은 thread 2회째 warnings:", a2["warnings"], "(1회째:", a1["warnings"], ")")
    print("F2 새 thread(request_id) warnings:", b["warnings"])
    nocp = g.compile()
    print("F3 체크포인터 없음 2회째:", nocp.invoke({})["warnings"], nocp.invoke({})["warnings"])


thread_test()


def search_stage_test():
    """G. 혼합안 검색 단계 — graph_spec 의 워커별 한도로 create_agent 를 만들고, 상위 StateGraph 노드 안에서 실행한다.
    가짜 모델은 한도보다 2회 더 툴을 부르려 한다. 기대: GraphRecursionError 없이 끝나고, 실제 실행된 툴 결과 수 = tool_call_limit(차단 메시지 제외)."""
    print("\n## G. 혼합안 검색 단계(create_agent + 한도 미들웨어, 상위 그래프 노드 안에서 실행)")
    import sys as _s
    from pathlib import Path as _P
    from typing import TypedDict
    from langchain.messages import ToolMessage
    from langgraph.graph import StateGraph, START, END
    spec_path = _P(_s.argv[1]) if len(_s.argv) > 1 else None
    spec = json.loads(spec_path.read_text(encoding="utf-8")) if spec_path else None
    workers = {n: v for n, v in spec["nodes"].items() if v["kind"] == "worker"} if spec else {"demo": {"tool_call_limit": 3, "model_call_limit": 4, "search_recursion_limit": 20}}
    for name, v in workers.items():
        n, m, rl = v["tool_call_limit"], v["model_call_limit"], v["search_recursion_limit"]
        sub = create_agent(model(n + 2, False), tools=[get_products], system_prompt="검색만",
                           middleware=[ModelCallLimitMiddleware(run_limit=m, exit_behavior="end"),
                                       ToolCallLimitMiddleware(run_limit=n, exit_behavior="continue")], name=f"{name}_search")

        class S(TypedDict, total=False):
            retrieved: list
            outcome: str

        def node(state):
            got, outcome = [], "ok"
            try:
                for upd in sub.stream({"messages": [{"role": "user", "content": "q"}]}, {"recursion_limit": rl}, stream_mode="updates"):
                    for _, u in upd.items():
                        for msg in (u or {}).get("messages", []) if isinstance(u, dict) else []:
                            if isinstance(msg, ToolMessage) and "limit exceeded" not in str(msg.content):
                                got.append(msg.tool_call_id)
            except GraphRecursionError:
                outcome = "GraphRecursionError"
            return {"retrieved": got, "outcome": outcome}
        g = StateGraph(S); g.add_node("w", node); g.add_edge(START, "w"); g.add_edge("w", END)
        out = g.compile().invoke({}, {"recursion_limit": 25})
        ok = out["outcome"] == "ok" and len(out["retrieved"]) == n
        print(f"G {name}: tool_call_limit={n} model_call_limit={m} recursion_limit={rl} · 모델 시도 {n + 2}회 → 실행된 툴 결과 {len(out['retrieved'])}개, 결과 {out['outcome']} → {'OK' if ok else 'NG'}")
    print("G-err: recursion_limit 을 graph_spec 값(5N+6)보다 1 작게 주면(근거 없이 진행 경로 확인)")
    v = next(iter(workers.values()))
    n, m, rl = v["tool_call_limit"], v["model_call_limit"], v["search_recursion_limit"] - 1
    sub = create_agent(model(n + 2, False), tools=[get_products], system_prompt="s",
                       middleware=[ModelCallLimitMiddleware(run_limit=m, exit_behavior="end"), ToolCallLimitMiddleware(run_limit=n, exit_behavior="continue")])
    got = 0
    try:
        for upd in sub.stream({"messages": [{"role": "user", "content": "q"}]}, {"recursion_limit": rl}, stream_mode="updates"):
            got += sum(1 for u in upd.values() if isinstance(u, dict) for msg in u.get("messages", []) if isinstance(msg, ToolMessage))
        print(f"G-err recursion_limit={rl}: 완료(툴 결과 {got})")
    except GraphRecursionError:
        print(f"G-err recursion_limit={rl}: GraphRecursionError — 그 전까지 updates 로 모은 툴 결과 {got}개는 남음(근거 없이 진행 → C-5)")


def over_limit_test():
    print("\n## C2. 모델이 한도보다 더 많이 툴을 시도할 때 최소 recursion_limit(모델 run_limit N+1·end, 툴 run_limit N·continue)")
    for extra in (0, 1, 2, 5):
        for n in (1, 2, 3, 4):
            need = None
            for rl in range(1, 60):
                a = create_agent(model(n + extra, False), tools=[get_products], system_prompt="s",
                                 middleware=[ModelCallLimitMiddleware(run_limit=n + 1, exit_behavior="end"),
                                             ToolCallLimitMiddleware(run_limit=n, exit_behavior="continue")])
                try:
                    a.invoke({"messages": [{"role": "user", "content": "hi"}]}, {"recursion_limit": rl})
                    need = rl
                    break
                except GraphRecursionError:
                    pass
            print(f"C2 모델 시도 N+{extra}회, N={n} → 최소 recursion_limit {need} (5N+5={5*n+5}, 5N+6={5*n+6})")


over_limit_test()


search_stage_test()
