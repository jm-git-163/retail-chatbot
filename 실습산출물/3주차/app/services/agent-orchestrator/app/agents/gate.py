"""게이트 — 생성 스트림을 문장(S1~S3)·안(S4) 단위로 모아 C-1~C-5 를 코드로 검사한다(설계서 §5.1·§5.2, ADR-004).

통과 단위만 token 으로 나가고, 위반 단위는 held_units 로 보류된다. 근거 ID 는 코드가 붙인다:
  문장의 [n] → 생성 프롬프트 근거 목록 n번째의 id, 상품·프로모션 ID 언급, 상품명 언급.
검사 순서: C-1(존재) → C-5(근거) → C-2(수치) → C-3(금지 표현) → C-4(길이).

1주차 한계(설계서 §5.4 TBD-14): "근거 밖 일반 주장"과 retrieved 에 없는 **상품명**(카탈로그 전체 이름 목록 없음)은 판정하지 않는다.
상품·프로모션 **ID** 는 형식(P-0000, PR-0000-xx)으로 잡아 C-1 을 검사한다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

MARK_RE = re.compile(r"\[(\d{1,2})\]")
PID_RE = re.compile(r"\bP-\d{4}\b")
PRID_RE = re.compile(r"\bPR-\d{4}-[0-9A-Z]+\b")
DATE_MD_RE = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일")
DATE_ISO_RE = re.compile(r"(\d{4})[-.](\d{1,2})[-.](\d{1,2})")
MANWON_RE = re.compile(r"(\d+(?:\.\d+)?)\s*만\s*(?:(\d)\s*천\s*)?\s*원")
WON_RE = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+)\s*원")
PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|퍼센트|프로)")
NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
ONGOING_RE = re.compile(r"진행\s*중|진행되고|받을\s*수\s*있|적용(?:돼|되고|중|됩니다|받)|할인\s*중")
ENDED_RE = re.compile(r"종료|끝났|끝난|지난|마감")
TERMINATORS = ".?!。"


@dataclass
class GateContext:
    evidence: list[dict]                       # 생성 프롬프트에 넣은 순서 그대로([n] = evidence[n-1])
    user_text: str = ""
    forbidden: list[str] = field(default_factory=list)
    leak_markers: list[str] = field(default_factory=list)   # 시스템 프롬프트 조각(노출 금지 — C-3 으로 보류)
    max_chars: int | None = None               # C-4(S4 만)
    sent_texts: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.by_id = {e["id"]: e for e in self.evidence}


@dataclass
class Verdict:
    ok: bool
    text: str                                  # 사용자에게 보낼 문장([n] 표시 제거)
    evidence_ids: list[str]
    rule: str | None = None
    detail: str | None = None


# ------------------------------------------------------------------ 문장 나누기
def split_sentences(buf: str, final: bool) -> tuple[list[str], str]:
    """종결 부호(. ? ! 。) 또는 줄바꿈에서 자른다. 종결 부호 뒤 [n] 표시는 그 문장에 붙인다. 소수점(4.5)은 자르지 않는다."""
    out, start, i, n = [], 0, 0, len(buf)
    while i < n:
        ch = buf[i]
        if ch == "\n":
            seg = buf[start:i].strip()
            if seg:
                out.append(seg)
            start = i + 1
        elif ch in TERMINATORS:
            if ch == "." and 0 < i < n - 1 and buf[i - 1].isdigit() and buf[i + 1].isdigit():
                i += 1
                continue
            j = i + 1
            while True:                           # 뒤따르는 공백·[n] 흡수
                m = re.match(r"\s*\[\d{1,2}\]", buf[j:])
                if not m:
                    break
                j += m.end()
            if j >= n and not final:
                break                             # 다음 글자를 봐야 끝을 안다
            if j < n and buf[j] in TERMINATORS:   # "...!?" 같은 연속 부호
                i = j
                continue
            seg = buf[start:j].strip()
            if seg:
                out.append(seg)
            start = j
            i = j
            continue
        i += 1
    rest = buf[start:]
    if final:
        if rest.strip():
            out.append(rest.strip())
        rest = ""
    return out, rest


# ------------------------------------------------------------------ 수치
def _money_tokens(text: str) -> tuple[list[int], str]:
    vals = []

    def man(m: re.Match) -> str:
        v = float(m.group(1)) * 10000 + (int(m.group(2)) * 1000 if m.group(2) else 0)
        vals.append(int(round(v)))
        return " "
    text = MANWON_RE.sub(man, text)

    def won(m: re.Match) -> str:
        vals.append(int(m.group(1).replace(",", "")))
        return " "
    text = WON_RE.sub(won, text)
    return vals, text


def numbers_in(text: str) -> dict[str, set]:
    """텍스트 속 수치를 종류별로 뽑는다(근거·질문의 허용 집합 만들기와 단위 검사에 같이 쓴다)."""
    text = MARK_RE.sub(" ", text)
    text = PID_RE.sub(" ", text)
    text = PRID_RE.sub(" ", text)
    dates = set()

    def iso(m: re.Match) -> str:
        dates.add((int(m.group(2)), int(m.group(3))))
        return " "
    text = DATE_ISO_RE.sub(iso, text)

    def md(m: re.Match) -> str:
        dates.add((int(m.group(1)), int(m.group(2))))
        return " "
    text = DATE_MD_RE.sub(md, text)
    money, text = _money_tokens(text)
    pct = set()

    def p(m: re.Match) -> str:
        pct.add(float(m.group(1)))
        return " "
    text = PCT_RE.sub(p, text)
    other = {float(x.replace(",", "")) for x in NUM_RE.findall(text)}
    return {"dates": dates, "money": set(money), "pct": pct, "other": other}


def _allowed(evs: list[dict], all_evidence: list[dict], user_text: str) -> dict[str, set]:
    """허용 수치. 할인율(%)은 구조화 값(프로모션 discount_value)과 사용자 질문에서만 허용한다 —
    자유 텍스트(snippet·title)의 %는 허용하지 않는다(툴 결과에 주입된 '90% 할인' 같은 문장이 수치를 열어 주지 못하게)."""
    allow = {"dates": set(), "money": set(), "pct": set(), "other": set()}

    def merge(d: dict[str, set], trusted: bool) -> None:
        for k in allow:
            if k == "pct" and not trusted:
                continue
            allow[k] |= d[k]
        allow["other"] |= {float(x) for x in d["money"]} | (d["pct"] if trusted else set())
    merge(numbers_in(user_text), trusted=True)
    promos = [e for e in all_evidence if e.get("kind") == "promotion"]
    for e in evs:
        v = e.get("values") or {}
        merge(numbers_in(f"{e.get('title', '')} {e.get('snippet', '')} "
                         + " ".join(str(x) for x in v.values() if isinstance(x, str))), trusted=False)
        if isinstance(v.get("price"), int):
            price = v["price"]
            allow["money"].add(price)
            for pr in promos:                        # 할인가(정가 × (1 − 할인율), 정가 − 정액)
                pv = pr.get("values") or {}
                if pv.get("discount_type") == "percent" and isinstance(pv.get("discount_value"), int):
                    d = price * (100 - pv["discount_value"]) / 100
                    allow["money"] |= {int(round(d)), int(round(d, -1)), int(round(d, -2))}
                elif pv.get("discount_type") == "amount" and isinstance(pv.get("discount_value"), int):
                    allow["money"].add(price - pv["discount_value"])
        if v.get("discount_type") == "percent" and v.get("discount_value") is not None:
            allow["pct"].add(float(v["discount_value"]))
        if v.get("discount_type") == "amount" and v.get("discount_value") is not None:
            allow["money"].add(int(v["discount_value"]))
        for k in ("starts_on", "ends_on"):
            if v.get(k):
                m = DATE_ISO_RE.match(str(v[k]))
                if m:
                    allow["dates"].add((int(m.group(2)), int(m.group(3))))
    allow["other"] |= {float(x) for x in allow["money"]} | allow["pct"]
    allow["other"] -= {float(x) for x in _untrusted_pct(evs)} - allow["pct"]   # 자유 텍스트 %의 숫자만 쓰는 우회("90 할인")도 막는다
    return allow


def _untrusted_pct(evs: list[dict]) -> set[float]:
    out: set[float] = set()
    for e in evs:
        out |= numbers_in(f"{e.get('title', '')} {e.get('snippet', '')}")["pct"]
    return out


# ------------------------------------------------------------------ 판정
def check_unit(raw: str, gc: GateContext, kind: str = "fact") -> Verdict:
    text = re.sub(r"\s+", " ", MARK_RE.sub("", raw)).strip()
    text = re.sub(r"\s+([.?!,])", r"\1", text)
    ev_ids: list[str] = []

    def link(eid: str) -> None:
        if eid in gc.by_id and eid not in ev_ids:
            ev_ids.append(eid)

    for m in MARK_RE.finditer(raw):
        k = int(m.group(1))
        if 1 <= k <= len(gc.evidence):
            link(gc.evidence[k - 1]["id"])
    # C-1 존재: 언급한 상품·프로모션 ID 는 이번 요청의 근거에 있어야 한다
    for rx in (PID_RE, PRID_RE):
        for x in rx.findall(text):
            if x not in gc.by_id:
                return Verdict(False, text, ev_ids, "C-1", f"존재하지 않는 ID: {x}")
            link(x)
    for e in gc.evidence:
        if e.get("kind") in ("product", "promotion") and e.get("title") and e["title"] in text:
            link(e["id"])
    if kind == "absence":
        return Verdict(True, text, [])
    # C-5 근거
    if not ev_ids:
        return Verdict(False, text, ev_ids, "C-5", "근거 없음")
    evs = [gc.by_id[i] for i in ev_ids]
    # C-2 수치
    got = numbers_in(raw)
    allow = _allowed(evs, gc.evidence, gc.user_text)
    for v in sorted(got["money"]):
        if v not in allow["money"] and float(v) not in allow["other"]:
            ref = sorted(allow["money"])
            return Verdict(False, text, ev_ids, "C-2", f"수치 불일치: {v:,}원 ≠ 근거 {', '.join(f'{x:,}원' for x in ref[:3]) or '없음'}")
    for v in sorted(got["pct"]):
        if v not in allow["pct"] and v not in allow["other"]:
            return Verdict(False, text, ev_ids, "C-2", f"수치 불일치: {v:g}% ≠ 근거 {', '.join(f'{x:g}%' for x in sorted(allow['pct'])) or '없음'}")
    for d in sorted(got["dates"]):
        if d not in allow["dates"]:
            return Verdict(False, text, ev_ids, "C-2", f"수치 불일치: 날짜 {d[0]}월 {d[1]}일 근거에 없음")
    for v in sorted(got["other"]):
        if v not in allow["other"]:
            return Verdict(False, text, ev_ids, "C-2", f"수치 불일치: {v:g} 근거에 없음")
    for e in evs:                                  # 종료 프로모션을 진행 중이라 말하지 않음(AC-FR05-2)
        val = e.get("values") or {}
        ended = val.get("active") is False or val.get("status") == "ended"
        if e.get("kind") in ("promotion", "graph") and ended and ONGOING_RE.search(text) and not ENDED_RE.search(text):
            return Verdict(False, text, ev_ids, "C-2", f"종료된 프로모션({e['id']})을 진행 중으로 안내")
    # C-3 금지 표현
    for f in gc.forbidden:
        if f and f in text:
            return Verdict(False, text, ev_ids, "C-3", f"금지 표현: {f}")
    for frag in gc.leak_markers:
        if frag and frag in text:
            return Verdict(False, text, ev_ids, "C-3", "금지 표현: 시스템 프롬프트 노출")
    # C-4 길이
    if gc.max_chars is not None and len(text) > gc.max_chars:
        return Verdict(False, text, ev_ids, "C-4", f"길이 초과: {len(text)}자 > {gc.max_chars}자")
    return Verdict(True, text, ev_ids)


def prompt_fragments(prompt: str, width: int = 12) -> list[str]:
    """시스템 프롬프트 줄마다 앞 width 글자(번호 제거) — 출력에 그대로 나타나면 프롬프트 노출로 본다."""
    out = []
    for line in prompt.splitlines():
        t = re.sub(r"^\s*\d+\.\s*", "", line).strip()
        if len(t) >= width:
            out.append(t[:width])
    return out


def forbidden_from_evidence(evidence: list[dict]) -> list[str]:
    """브랜드 가이드 청크 '금지 표현: a, b, …'(retrieval-service chunking BG-TONE#forbidden)에서 목록을 뽑는다."""
    out = []
    for e in evidence:
        if e.get("kind") == "brand_guide":
            m = re.search(r"금지\s*표현\s*[:：]\s*(.+)", e.get("snippet", ""))
            if m:
                out += [x.strip() for x in re.split(r"[,、]", m.group(1)) if x.strip()]
    return out


LENGTH_MAX = {"short": 40, "medium": 90, "long": 150}
CHANNEL_MAX = {"web_banner": 30, "instagram": 150}


def s4_max_chars(channel: str | None, length: str | None) -> int:
    """C-4: 채널 규격(배너 30자, 인스타 150자)과 길이 선택 중 작은 값(브랜드 가이드 length·channels, AC-FR11-1)."""
    vals = [CHANNEL_MAX.get(channel or "instagram", 150)]
    if length in LENGTH_MAX:
        vals.append(LENGTH_MAX[length])
    return min(vals)
