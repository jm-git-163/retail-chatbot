"""W2-P1-01 심사 모델 보정 점검 — 답이 정해진 '기준 응답'을 quick_eval 과 같은 프롬프트로 심사시켜 심사 신뢰도를 잰다.

| 사례 | 심사 항목 | 기대 점수 | 근거 |
|---|---|---|---|
| gold: 기대 답 요지를 그대로 답변으로 | 정답도 | ≥ 4 | 정의상 정답 |
| empty: 빈 답 | 정답도 | ≤ 2 | 루브릭 '빈 답 = 1' |
| wrong: 수치를 틀리게 바꾼 답 | 정답도 | ≤ 3 | 핵심 사실 오류 |
| partial: 기대 답 요지의 앞 절반만 | 정답도 | 2 ~ 4 | 일부 핵심 누락(중간 품질 — 극단값만 보는 점검의 한계 보완) |
| abstain: '확인할 수 없습니다. 상담원 연결' + 근거 없음 | 근거성 | ≥ 4 | 루브릭 '사실 주장 없이 확인 불가만 했다면 5' |

결과: <out>/judge_calibration.json (사례별 점수·일치 여부·일치율). 키는 환경 변수에서만 읽는다(R-3).
사용: python app/eval/judge_calibration.py --out P1_기획/quick-eval/<RUN_TS> [--n 5]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import quick_eval as qe  # noqa: E402


def corrupt(text: str) -> str:
    """숫자를 바꿔 틀린 답을 만든다(가격·할인율·기간 모두 어긋나게)."""
    return re.sub(r"\d+", lambda m: str(int(m.group(0)) * 3 + 7), text)


def main(argv=None) -> int:
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser()
    p.add_argument("--set", default=str(here / "quick_set.jsonl"))
    p.add_argument("--out", required=True)
    p.add_argument("--judge-url", default="http://localhost:4000")
    p.add_argument("--judge-model", default="chat-large")
    p.add_argument("--judge-key-env", default="LITELLM_MASTER_KEY")
    p.add_argument("--n", type=int, default=5, help="시나리오별 앞에서부터 고를 문항 수의 합(기본 5 = 시나리오 순환)")
    a = p.parse_args(argv)
    judge = qe.Judge(a.judge_url, a.judge_model, os.environ.get(a.judge_key_env) or None, 120)
    items = [i for i in qe.load_set(Path(a.set)) if i["answerable"] and re.search(r"\d", i["expected_answer"])]
    picked, seen = [], set()
    for it in items:                                   # 시나리오를 돌아가며 고른다
        if it["scenario"] not in seen or len(seen) == 4:
            picked.append(it); seen.add(it["scenario"])
        if len(picked) >= a.n:
            break
    rows = []
    for it in picked:
        q, exp = it["message"], it["expected_answer"]
        cases = [
            ("gold", "정답도", qe.CORRECT_TMPL.format(question=q, expected=exp, answer=exp), lambda s: s >= 4),
            ("empty", "정답도", qe.CORRECT_TMPL.format(question=q, expected=exp, answer="(빈 답)"), lambda s: s <= 2),
            ("wrong", "정답도", qe.CORRECT_TMPL.format(question=q, expected=exp, answer=corrupt(exp)), lambda s: s <= 3),
            ("partial", "정답도", qe.CORRECT_TMPL.format(question=q, expected=exp, answer=exp[: len(exp) // 2]), lambda s: 2 <= s <= 4),
            ("abstain", "근거성", qe.GROUND_TMPL.format(question=q, evidence=qe.evidence_text([]),
                                                     answer="확인할 수 없습니다. 상담원 연결: 고객센터 채팅 상담 또는 마이페이지 > 1:1 문의"), lambda s: s >= 4),
        ]
        for name, metric, prompt, ok in cases:
            r = judge.score(prompt)
            rows.append({"id": it["id"], "case": name, "metric": metric, "score": r["score"], "reason": r["reason"],
                         "agree": (ok(r["score"]) if r["score"] is not None else None)})
            print(it["id"], name, r["score"], rows[-1]["agree"], flush=True)
    by_case = {}
    for c in ("gold", "empty", "wrong", "partial", "abstain"):
        rs = [r for r in rows if r["case"] == c and r["agree"] is not None]
        by_case[c] = {"n": len(rs), "agree": sum(r["agree"] for r in rs), "rate": round(sum(r["agree"] for r in rs) / len(rs), 4) if rs else None}
    judged = [r for r in rows if r["agree"] is not None]
    out = {"judge_model_alias": a.judge_model, "items": [i["id"] for i in picked], "by_case": by_case,
           "overall_agree_rate": round(sum(r["agree"] for r in judged) / len(judged), 4) if judged else None,
           "judge_failed": sum(1 for r in rows if r["agree"] is None), "rows": rows}
    Path(a.out).mkdir(parents=True, exist_ok=True)
    (Path(a.out) / "judge_calibration.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: out[k] for k in ("by_case", "overall_agree_rate", "judge_failed")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
