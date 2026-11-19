"""evidence_tools.py 양성·음성 시험(네트워크·클러스터 불필요). 실행: python app/eval/test_evidence_tools.py"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evidence_tools as et  # noqa: E402

HERE = Path(__file__).resolve().parent


def _tree(root: Path, files: dict[str, str]) -> None:
    for k, v in files.items():
        (root / k).parent.mkdir(parents=True, exist_ok=True)
        (root / k).write_text(v, encoding="utf-8")


def test_copycheck():
    with tempfile.TemporaryDirectory() as td:
        src, dst = Path(td) / "a", Path(td) / "b"
        base = {"x.txt": "1", "scripts/apply-schemas.ps1": "old", "svc/build/out.bin": "junk"}
        _tree(src, base)
        _tree(dst, {"x.txt": "1", "scripts/apply-schemas.ps1": "new", "eval/quick_eval.py": "n"})
        ok, lines = et.copycheck(src, dst)
        assert ok, lines                                                   # 허용 목록 안의 수정 + 신규 + build 제외 → PASS
        _tree(dst, {"x.txt": "변조"})
        ok, lines = et.copycheck(src, dst)
        assert not ok and any("x.txt" in l for l in lines)                 # 음성: 허용 목록 밖 변조
        _tree(dst, {"x.txt": "1"}); (dst / "x.txt").unlink()
        assert not et.copycheck(src, dst)[0]                               # 음성: 파일 누락
        _tree(dst, {"x.txt": "1", "extra.txt": "e"})
        assert not et.copycheck(src, dst)[0]                               # 음성: 원본에 없는 파일


def test_setcheck():
    real = HERE / "quick_set.jsonl"
    ok, lines = et.setcheck(real)
    assert ok, lines
    rows = [json.loads(l) for l in real.read_text(encoding="utf-8").splitlines()]
    with tempfile.TemporaryDirectory() as td:
        def bad(mut):
            rs = json.loads(json.dumps(rows)); mut(rs)
            p = Path(td) / "s.jsonl"; p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rs), encoding="utf-8")
            return et.setcheck(p)[0]
        assert not bad(lambda rs: rs[0]["expected_refs"].append("P-9999"))          # 시드에 없는 근거
        assert not bad(lambda rs: rs.pop())                                         # 19문항
        assert not bad(lambda rs: rs[1].update(id=rs[0]["id"]))                     # ID 중복
        assert not bad(lambda rs: rs[2].update(expected_agent="faq_agent"))         # 에이전트 불일치
        assert not bad(lambda rs: rs[3].pop("expected_answer"))                     # 필드 누락
        assert not bad(lambda rs: rs[0].update(scenario="S2", expected_agent="promo_agent", expected_intent="S2"))  # 균형만 깨짐(S1 4·S2 6)


def test_secretscan():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _tree(root, {"a.txt": "nothing here", "sub/b.jsonl": '{"x": 1}', "node_modules/c.txt": "Zx9SECRETVALUEabcdef"})
        vals = {"LITELLM_MASTER_KEY": "Zx9SECRETVALUEabcdef", "NEO4J_PASSWORD": "short"}
        ok, lines = et.secretscan([root], vals)
        assert ok, lines                                                   # node_modules 는 제외, 짧은 값은 검사 제외
        assert not any("Zx9SECRETVALUEabcdef" in l for l in lines)         # 값 비출력
        _tree(root, {"sub/leak.txt": "token=Zx9SECRETVALUEabcdef;"})
        ok, lines = et.secretscan([root], vals)
        assert not ok and any("'LITELLM_MASTER_KEY': 1" in l for l in lines)   # 음성: 심은 값 탐지
        assert not any("Zx9SECRETVALUEabcdef" in l for l in lines)


def test_gitcheck():
    import subprocess
    with tempfile.TemporaryDirectory() as td:
        repo = Path(td)
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        (repo / ".gitignore").write_text("*.log\n", encoding="utf-8")
        root = repo / "w2"
        _tree(root, {f"{st}/.gitkeep": "" for st in et.STAGES})
        _tree(root, {"P1_기획/run.txt": "x", "P1_기획/run.log": "x"})
        ok, lines = et.gitcheck(root, ["P1_기획/run.txt"])
        assert ok, lines
        ok, lines = et.gitcheck(root, ["P1_기획/run.txt", "P1_기획/run.log"])
        assert not ok and any("run.log" in l for l in lines)              # 음성: 무시되는 증적
        (root / "P8_검증" / ".gitkeep").unlink()
        ok, lines = et.gitcheck(root, [])
        assert not ok and any("P8_검증" in l for l in lines)              # 음성: 빈 단계 폴더(커밋에서 사라짐)


def test_ollamactx():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "server.log"
        p.write_text("time=2026-11-15T14:00:00 msg=x n_ctx_slot = 4096\nslot release: n_tokens = 40, truncated = 0\n"
                     "slot release: n_tokens = 2644, truncated = 0\ntime=2026-11-15T14:10:00\n", encoding="utf-8")
        ok, lines = et.ollamactx(p)
        assert ok and any("최대: 2644" in l for l in lines) and any("4096" in l for l in lines), lines
        p.write_text(p.read_text(encoding="utf-8") + "slot release: n_tokens = 4096, truncated = 1\n", encoding="utf-8")
        ok, lines = et.ollamactx(p)
        assert not ok and any("truncated > 0: 1" in l for l in lines)        # 음성: 잘림 1건


if __name__ == "__main__":
    test_copycheck(); test_setcheck(); test_secretscan(); test_gitcheck(); test_ollamactx(); print("OK")
