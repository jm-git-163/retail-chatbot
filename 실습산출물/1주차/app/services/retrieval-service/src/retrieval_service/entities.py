"""질문 → 엔티티(상품·카테고리·브랜드) 키워드 매칭 → 템플릿 선택.

이름 사전: 시드(products·categories·brands.json). Neo4j 노드 name 도 같은 시드에서 MERGE 되므로 값이 같다.
정규화: NFKC → 소문자 → 공백·가운뎃점(·)·괄호 기호 제거. 사전 별칭:
  - 원래 이름, 상품은 상품 ID(P-1023)도
  - 괄호 부분을 뺀 이름(예: "모달 차렵이불 세트(퀸)" → "모달 차렵이불 세트")
  - 카테고리 이름을 "·" 로 나눈 조각(예: "니트·가디건" → "니트", "가디건")
  - 카테고리 그룹(group_name: 의류·리빙) → 그 그룹의 카테고리 전부(데이터설계서 §5.2 "리빙" 해석 규칙)
매칭: 정규화한 질문에서 별칭이 나오는 위치를 모두 찾고, 긴 일치부터 겹치지 않게 고른다(가장 긴 일치).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

PROMOTION_KW = ("할인", "프로모션", "세일", "쿠폰", "행사", "이벤트", "특가", "기획전")
CO_PURCHASE_KW = ("함께구매", "함께사", "같이사", "같이구매", "함께살", "같이살", "어울리", "어울릴", "코디",
                  "같이입", "함께입", "짝꿍")  # "같이 쓰" 는 쿠폰 중복 질문과 겹쳐 넣지 않는다
STORE_KW = ("매장", "지점", "오프라인", "어디서사", "어디서살", "어디에서", "판매처", "취급")

_STRIP = re.compile(r"[\s·•ㆍ()\[\]{}/,.!?~\-_'\"“”‘’]+")


def normalize(text: str) -> str:
    return _STRIP.sub("", unicodedata.normalize("NFKC", text or "").lower())


@dataclass(frozen=True)
class Entity:
    name: str
    label: str  # Product | Category | Brand
    id: str

    def as_dict(self) -> dict:
        return {"name": self.name, "label": self.label, "id": self.id}


@dataclass(frozen=True)
class _Alias:
    norm: str
    entities: tuple[Entity, ...]


class EntityDictionary:
    def __init__(self, products: list[dict], categories: list[dict], brands: list[dict], min_len: int = 2):
        table: dict[str, list[Entity]] = {}

        def add(alias: str, ent: Entity) -> None:
            n = normalize(alias)
            if len(n) < min_len:
                return
            lst = table.setdefault(n, [])
            if ent not in lst:
                lst.append(ent)

        for p in products:
            e = Entity(p["name"], "Product", p["id"])
            add(p["name"], e)
            add(re.sub(r"\([^)]*\)", "", p["name"]), e)
            add(p["id"], e)  # 질문에 상품 ID(P-1023)를 그대로 쓴 경우
        groups: dict[str, list[dict]] = {}
        for c in categories:
            e = Entity(c["name"], "Category", c["id"])
            add(c["name"], e)
            for part in re.split(r"[·•ㆍ/]", c["name"]):
                add(part, e)
            if c.get("group_name"):
                groups.setdefault(c["group_name"], []).append(c)
        for g, cs in groups.items():
            for c in cs:
                add(g, Entity(c["name"], "Category", c["id"]))
        for b in brands:
            add(b["name"], Entity(b["name"], "Brand", b["id"]))
        self._aliases = [_Alias(k, tuple(v)) for k, v in table.items()]

    @classmethod
    def from_seed(cls, seed_dir) -> "EntityDictionary":
        import json
        from pathlib import Path

        d = Path(seed_dir)
        j = lambda n: json.loads((d / n).read_text(encoding="utf-8"))  # noqa: E731
        return cls(j("products.json"), j("categories.json"), j("brands.json"))

    def find(self, query: str) -> list[Entity]:
        q = normalize(query)
        cands: list[tuple[int, int, _Alias]] = []
        for a in self._aliases:
            start = q.find(a.norm)
            while start != -1:
                cands.append((start, start + len(a.norm), a))
                start = q.find(a.norm, start + 1)
        cands.sort(key=lambda t: (-(t[1] - t[0]), t[0]))
        taken: list[tuple[int, int, _Alias]] = []
        for s, e, a in cands:
            if all(e <= ts or s >= te for ts, te, _ in taken):
                taken.append((s, e, a))
        taken.sort(key=lambda t: t[0])
        out: list[Entity] = []
        for _, _, a in taken:
            for ent in a.entities:
                if ent not in out:
                    out.append(ent)
        return out


def detect_intent(query: str) -> str | None:
    """우선순위: 함께 구매(명시 표현) > 프로모션 > 매장. 없으면 None."""
    q = normalize(query)
    if any(k in q for k in CO_PURCHASE_KW):
        return "co_purchase"
    if any(k in q for k in PROMOTION_KW):
        return "promotion"
    if any(k in q for k in STORE_KW):
        return "store"
    return None


def select_template(query: str, entities: list[Entity], max_targets: int = 3) -> tuple[str, list[Entity]]:
    """(템플릿 이름, 템플릿을 실행할 엔티티들). 고를 수 없으면 ("none", [])."""
    intent = detect_intent(query)
    by = lambda label: [e for e in entities if e.label == label][:max_targets]  # noqa: E731
    if intent == "promotion":
        if by("Product"):
            return "product_promotions", by("Product")
        if by("Category"):
            return "category_promotions", by("Category")
    elif intent == "co_purchase":
        if by("Product"):
            return "product_co_purchase", by("Product")
    elif intent == "store":
        if by("Brand"):
            return "brand_stores", by("Brand")
    return "none", []
