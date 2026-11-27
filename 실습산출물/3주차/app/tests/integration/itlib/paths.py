"""산출물 루트(실습산출물/1주차) 기준 경로."""
from __future__ import annotations

from pathlib import Path

IT_DIR = Path(__file__).resolve().parents[1]          # app/tests/integration
APP_DIR = IT_DIR.parents[1]                            # app
ROOT = APP_DIR.parent                                  # 실습산출물/1주차
API_DIR = ROOT / "P3_설계" / "api"
AGENT_TOOLS_DIR = ROOT / "P3_설계" / "agent" / "tools"
SEED_DIR = APP_DIR / "data" / "seed"
TOOLS_DIR = APP_DIR / "tools"
SCENARIO_DOC = ROOT / "P5_테스트" / "W1-P5-01_테스트시나리오.md"
LITELLM_CONFIG = APP_DIR / "platform" / "litellm" / "config.yaml"
GATEWAY_CONFIG = APP_DIR / "services" / "api-gateway" / "src" / "main" / "resources" / "application.yml"
GOLDEN_DEFAULT = IT_DIR / "golden" / "golden_questions.json"
