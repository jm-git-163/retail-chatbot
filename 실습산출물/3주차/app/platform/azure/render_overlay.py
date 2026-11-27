"""W3-P7-01 Bicep 출력 → AKS 오버레이 렌더러.

사용: python render_overlay.py --outputs outputs.json --tag <이미지 태그> [--out <폴더>]
  outputs.json = az deployment group show -g <RG> -n main --query properties.outputs -o json
templates/ 의 ${대문자_변수} 만 채워 generated/ 에 쓴다(모르는 변수가 있으면 실패). `$patch` 같은 kustomize 지시어는 건드리지 않는다.
비밀 값은 다루지 않는다(출력에 비밀 없음 — 키는 Key Vault, 인증은 워크로드 ID).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OVERLAY = HERE.parent / "k8s" / "overlays" / "azure"
_VAR = re.compile(r"\$\{([A-Z][A-Z0-9_]*)\}")
_TAG = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")


def values(outputs: dict, tag: str) -> dict[str, str]:
    def v(k):
        x = outputs[k]
        return x["value"] if isinstance(x, dict) and "value" in x else x

    if not _TAG.match(tag):
        raise ValueError(f"invalid image tag: {tag!r}")
    ids = v("identities")
    out = {
        "ACR": v("acrLoginServer"), "TAG": tag, "SEARCH_ENDPOINT": v("searchEndpoint"), "PG_HOST": v("pgHost"),
        "AOAI_ENDPOINT": v("aoaiEndpoint").rstrip("/"), "KEYVAULT": v("keyVaultName"), "TENANT_ID": v("tenantId"),
    }
    for key in ("retrieval", "ingest", "chat", "catalog", "gateway"):
        out[f"{key.upper()}_CLIENT_ID"] = ids[key]["clientId"]
        out[f"{key.upper()}_NAME"] = ids[key]["name"]
    for k, val in out.items():
        if not isinstance(val, str) or not val or any(c in val for c in "\n\"'`$"):
            raise ValueError(f"bad value for {k}")
    return out


def render(outputs: dict, tag: str, out_dir: Path, templates: Path = OVERLAY / "templates") -> list[Path]:
    vals = values(outputs, tag)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for src in sorted(templates.glob("*.yaml")):
        text = _VAR.sub(lambda m: vals[m.group(1)], src.read_text(encoding="utf-8"))  # 빠진 변수 → KeyError
        dst = out_dir / src.name
        dst.write_text(text, encoding="utf-8")
        written.append(dst)
    return written


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--outputs", required=True, type=Path)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--out", type=Path, default=OVERLAY / "generated")
    a = ap.parse_args(argv)
    files = render(json.loads(a.outputs.read_text(encoding="utf-8-sig")), a.tag, a.out)
    print(json.dumps({"rendered": [f.name for f in files], "out": str(a.out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
