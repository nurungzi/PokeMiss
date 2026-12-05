"""현재 레귤레이션 정보 — data/processed/champions/meta.json 한 곳에서 읽는다.

레귤레이션이 바뀌면 tools/export_champions_data.js로 데이터를 다시 뽑기만 하면
학습·평가·웹 화면이 모두 새 포맷을 쓴다.
    node tools/export_champions_data.js <showdown 폴더> data/processed/champions gen9championsbssregmd
"""
import json
import re
from pathlib import Path

_META = Path(__file__).resolve().parents[2] / "data" / "processed" / "champions" / "meta.json"
try:
    _meta = json.loads(_META.read_text(encoding="utf-8"))
except Exception:
    _meta = {}

FORMAT_ID = _meta.get("formatId", "gen9championsbssregmd")          # 예: gen9championsbssregmd
FORMAT_NAME = _meta.get("format", "[Gen 9 Champions] BSS Reg M-D")   # 예: [Gen 9 Champions] BSS Reg M-D
_m = re.search(r"Reg ([A-Z]-[A-Z])", FORMAT_NAME)
REG_LABEL = f"Reg {_m.group(1)}" if _m else "Reg"                     # 예: Reg M-D
REG_CODE = (_m.group(1).replace("-", "").lower() if _m else "")       # 예: md (팀 풀 폴더 이름)

# 학습용 팀 풀: data/teams/reg<코드>/ (예: data/teams/regmd/), 없으면 예전 위치 data/teams/ (Reg M-C 팀 풀)
_TEAMS = _META.parents[2] / "teams"
POOL_DIR = _TEAMS / f"reg{REG_CODE}" if (_TEAMS / f"reg{REG_CODE}" / "pool_train.json").exists() else _TEAMS
