"""PostgreSQL + Apache AGE 그래프 어댑터 — Neo4j community 대체 후보(W3-P3-01 §5, ADR-007 평가).

GraphStore.run(statement, params) 계약을 그대로 지킨다. 다른 점은 이 파일 안에서만 처리한다.
- 문장: `platform/data/age-queries.cypher`(같은 @name, AGE 가 지원하는 openCypher 부분집합으로 다시 씀).
  `/*sql*/` 로 시작하는 문장은 SQL 그대로 실행(그래프·레이블·인덱스 DDL, `platform/data/age-schema.sql`).
- 실행: `SELECT * FROM ag_catalog.cypher('<graph>', $$ … $$, $1) AS (열 agtype, …)`.
  열 목록은 문장의 마지막 RETURN 절 별칭(AS x)에서 뽑는다. 매개변수 맵은 $1(agtype) 하나로 넘긴다 —
  AGE 는 매개변수를 prepared statement 로만 받는다(age-manual prepared_statements). psycopg 3 는 서버 측 바인딩이라 %s → $1.
- 날짜: AGE 에는 date()/datetime() 이 없다. `at`(오프셋 있는 ISO date-time)을 여기서 KST 날짜 문자열 `today` 로 바꿔 넘기고,
  프로모션 시작·종료일은 'yyyy-MM-dd' 문자열로 저장해 문자열 비교(사전순 = 날짜순)한다.
- 인증: 로컬 = 비밀번호(.env → Secret), Azure = Entra 토큰을 비밀번호로(워크로드 ID, pg_auth=entra). 토큰은 연결할 때만 필요.
- 연결: 연결 1개 + 잠금(그래프 질의는 수 ms, 동시성 낮음 — 설계서 §5.4 한계). 45분이 지나면 다시 연결(토큰 1시간).
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .cypher import INGEST_ORDER, QUERY_TEMPLATES, parse_statements
from .identity import POSTGRES_SCOPE, TokenProvider

KST = timezone(timedelta(hours=9))
SQL_PREFIX = "/*sql*/"
RECONNECT_AFTER_S = 45 * 60
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")


def check_ident(name: str) -> str:
    if not _IDENT.match(name):
        raise ValueError(f"invalid identifier: {name!r}")
    return name


# ── 문장 분석 ───────────────────────────────────────────────────────────────────

def _top_level_split(text: str, sep: str = ",") -> list[str]:
    out, depth, cur, quote = [], 0, [], None
    for ch in text:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "'\"":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == sep and depth == 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    return [x.strip() for x in out if x.strip()]


def return_columns(statement: str) -> list[str]:
    """마지막 RETURN 절의 별칭 목록. 모든 항목에 'AS 이름' 이 있어야 한다(없으면 ValueError — 문장 작성 규칙)."""
    m = list(re.finditer(r"\bRETURN\b(\s+DISTINCT\b)?", statement, re.I))
    if not m:
        return []
    tail = statement[m[-1].end():]
    tail = re.split(r"\b(ORDER\s+BY|SKIP|LIMIT)\b", tail, maxsplit=1, flags=re.I)[0].rstrip().rstrip(";")
    cols = []
    for item in _top_level_split(tail):
        a = re.search(r"\bAS\s+([A-Za-z_][A-Za-z0-9_]*)\s*$", item, re.I)
        if not a:
            raise ValueError(f"RETURN item needs 'AS alias' for AGE: {item!r}")
        cols.append(a.group(1))
    return cols


def build_sql(graph: str, statement: str, has_params: bool) -> tuple[str, list[str]]:
    cy = statement.strip().rstrip(";")
    if "$$" in cy:
        raise ValueError("statement must not contain $$")
    cols = return_columns(cy) or ["_unused"]
    coldefs = ", ".join(f'"{c}" ag_catalog.agtype' for c in cols)
    third = ", %s" if has_params else ""
    return f"SELECT * FROM ag_catalog.cypher('{check_ident(graph)}', $$ {cy} $${third}) AS ({coldefs})", cols


_SUFFIX = re.compile(r"::(numeric|integer|float|vertex|edge|path)\b")


def parse_agtype(v: Any) -> Any:
    """agtype 텍스트 → 파이썬 값. 숫자 꼬리표(::numeric 등)는 문자열 밖에서만 지운다."""
    if v is None or not isinstance(v, str):
        return v
    try:
        return json.loads(v)
    except ValueError:
        out, quote, i = [], False, 0
        while i < len(v):
            ch = v[i]
            if ch == '"' and (i == 0 or v[i - 1] != "\\"):
                quote = not quote
            if not quote and v.startswith("::", i):
                m = _SUFFIX.match(v, i)
                if m:
                    i = m.end()
                    continue
            out.append(ch)
            i += 1
        return json.loads("".join(out))


def kst_date(at: str) -> str:
    dt = datetime.fromisoformat(at)
    if dt.tzinfo is None:
        raise ValueError("at must include a UTC offset")
    return dt.astimezone(KST).date().isoformat()


def age_params(params: dict | None) -> dict:
    p = dict(params or {})
    if "at" in p:
        p["today"] = kst_date(p.pop("at"))
    return p


# ── 파일 로더 ───────────────────────────────────────────────────────────────────

def load_age_statements(platform_dir: Path) -> dict[str, str]:
    stmts = parse_statements((platform_dir / "age-queries.cypher").read_text(encoding="utf-8"))
    missing = [n for n in (*QUERY_TEMPLATES, *INGEST_ORDER) if n not in stmts]
    if missing:
        raise ValueError(f"age-queries.cypher missing statements: {missing}")
    for name in QUERY_TEMPLATES:
        return_columns(stmts[name])  # 별칭 규칙 위반을 기동 때 잡는다
    return stmts


_ROLE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@-]{0,62}$")


def quote_role(name: str) -> str:
    """관리 ID 이름(id-retail-retrieval 처럼 '-' 포함)을 큰따옴표 식별자로. 허용 문자 밖이면 거부(주입 방지)."""
    if not _ROLE.match(name):
        raise ValueError(f"invalid role name: {name!r}")
    return f'"{name}"'


def load_age_ddl(platform_dir: Path, graph: str, reader: str = "") -> list[str]:
    """그래프 DDL + (reader 가 있으면) 읽기 권한. 권한은 그래프를 만든 소유자(색인 Job)가 직접 준다 —
    Azure 관리자는 superuser 가 아니라 남이 소유한 스키마에 권한을 줄 수 없기 때문(R1 차단 4)."""
    text = (platform_dir / "age-schema.sql").read_text(encoding="utf-8")
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("--"))
    g = check_ident(graph)
    out = [SQL_PREFIX + s.strip().replace("{graph}", g) for s in text.split(";") if s.strip()]
    if reader:
        r = quote_role(reader)
        out += [SQL_PREFIX + f'GRANT USAGE ON SCHEMA "{g}" TO {r}',
                SQL_PREFIX + f'GRANT SELECT ON ALL TABLES IN SCHEMA "{g}" TO {r}',
                SQL_PREFIX + f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{g}" GRANT SELECT ON TABLES TO {r}']
    return out


# ── 저장소 ──────────────────────────────────────────────────────────────────────

class AgeGraphStore:
    def __init__(self, host: str, port: int, database: str, user: str, graph: str, timeout: float,
                 password: str = "", auth: str = "password", sslmode: str = "prefer", token: TokenProvider | None = None):
        self.conninfo = dict(host=host, port=port, dbname=database, user=user, sslmode=sslmode)
        self.graph, self.timeout, self.auth = check_ident(graph), timeout, auth
        self._password = password
        self._token = token or (TokenProvider(POSTGRES_SCOPE) if auth == "entra" else None)
        self._conn = None
        self._opened = 0.0
        self._lock = asyncio.Lock()

    def __repr__(self) -> str:
        return f"AgeGraphStore(host={self.conninfo['host']!r}, graph={self.graph!r}, auth={self.auth!r})"

    async def _connect(self):
        import psycopg

        pw = await self._token.get() if self.auth == "entra" else self._password
        conn = await psycopg.AsyncConnection.connect(**self.conninfo, password=pw, autocommit=True,
                                                     connect_timeout=max(1, int(self.timeout)))
        try:  # 로컬 apache/age 이미지는 세션마다 LOAD 가 필요. Azure 는 shared_preload_libraries 라 LOAD 하면 권한 오류 → 무시
            await conn.execute("LOAD 'age'")
        except psycopg.Error:
            pass
        await conn.execute('SET search_path = ag_catalog, "$user", public')
        return conn

    async def _get(self):
        if self._conn is None or self._conn.closed or time.time() - self._opened > RECONNECT_AFTER_S:
            if self._conn is not None and not self._conn.closed:
                await self._conn.close()
            self._conn = await self._connect()
            self._opened = time.time()
        return self._conn

    async def run(self, statement: str, params: dict | None = None, timeout: float | None = None) -> list[dict]:
        # 잠금 대기·(재)연결·질의를 모두 한 시간 상한 안에(R1: 대기 시간 상한 없음 수정)
        return await asyncio.wait_for(self._locked_run(statement, params), timeout=timeout or self.timeout)

    async def _locked_run(self, statement: str, params: dict | None) -> list[dict]:
        async with self._lock:
            conn = await self._get()
            try:
                return await self._run(conn, statement, params)
            except BaseException:
                await conn.close()  # 상태를 모르는 연결(시간 초과 취소 포함)은 버린다 — 다음 호출이 다시 연결
                raise

    async def _run(self, conn, statement: str, params: dict | None) -> list[dict]:
        if statement.startswith(SQL_PREFIX):
            await conn.execute(statement[len(SQL_PREFIX):])
            return []
        p = age_params(params)
        sql, cols = build_sql(self.graph, statement, bool(p))
        cur = await conn.execute(sql, [json.dumps(p, ensure_ascii=False)] if p else None)
        rows = await cur.fetchall()
        return [{c: parse_agtype(v) for c, v in zip(cols, r)} for r in rows]

    async def ping(self) -> None:
        async with self._lock:
            conn = await self._get()
            await asyncio.wait_for(conn.execute("SELECT 1"), timeout=2)

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
