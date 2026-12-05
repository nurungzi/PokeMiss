"""새 레귤레이션에서 풀린 포켓몬의 랜덤 배틀 세트를 만든다 (팀 풀 생성용).

Showdown 챔피언스 랜덤 배틀 세트(data/random-battles/champions/sets.json)에는 새 레귤레이션에서 풀린
포켓몬이 바로 추가되지 않는다. 그래서 9세대 랜덤 배틀 세트(data/random-battles/gen9/sets.json)를 가져와
챔피언스 규칙에 맞게 고친다.
  - 기술: 챔피언스에서 배울 수 있는 기술만 남김 (data/processed/champions/learnsets.json)
  - 특성: 그 포켓몬이 가질 수 있는 특성만
  - 테라스탈 관련(teraTypes, Tera Blast 역할)은 제거, 역할 이름은 챔피언스 생성기가 아는 이름으로 바꿈
  - 메가진화(예: Heatran-Mega)는 원래 포켓몬 세트를 바탕으로 메가 특성을 붙여 따로 만듦
  - 9세대 세트가 없는 포켓몬은 MANUAL_SETS에 직접 적음

사용:
    python tools/make_reg_sets.py <showdown 폴더>
    → data/teams/reg<코드>/extra_sets.json   (예: data/teams/regmd/extra_sets.json)
그다음 팀 풀 생성:
    node tools/make_team_pool.js 2000 <showdown 폴더>
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed" / "champions"
sys.path.insert(0, str(ROOT / "src" / "env"))
from regulation import REG_CODE  # noqa: E402

ROLE_MAP = {"Fast Bulky Setup": "Setup Sweeper", "Bulky Protect": "Bulky Support", "Fast Attacker": "Fast Attacker",
            "Bulky Attacker": "Bulky Attacker", "Setup Sweeper": "Setup Sweeper", "Bulky Setup": "Bulky Setup",
            "Wallbreaker": "Wallbreaker", "Bulky Support": "Bulky Support", "AV Pivot": "AV Pivot",
            "Fast Support": "Fast Support"}

# 9세대 랜덤 배틀에 없는 포켓몬
MANUAL_SETS = {
    "kecleon": {"level": 50, "sets": [
        {"role": "Bulky Support", "movepool": ["Knock Off", "Recover", "Shadow Sneak", "Thunder Wave", "U-turn",
                                               "Drain Punch"], "abilities": ["Protean"]},
    ]},
}


def to_id(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def main(ps_dir: Path):
    champ = json.loads((ps_dir / "data/random-battles/champions/sets.json").read_text(encoding="utf-8"))
    gen9 = json.loads((ps_dir / "data/random-battles/gen9/sets.json").read_text(encoding="utf-8"))
    species = json.loads((DATA / "species.json").read_text(encoding="utf-8"))
    learnsets = json.loads((DATA / "learnsets.json").read_text(encoding="utf-8"))
    moves = json.loads((DATA / "moves.json").read_text(encoding="utf-8"))

    def learnable(sid):
        ids = learnsets.get(sid) or []
        if not ids:
            base = species[sid].get("baseSpecies")
            ids = learnsets.get(to_id(base), []) if base else []
        return set(ids)

    out, report = {}, []
    for sid, sp in species.items():
        if not sp.get("legal") or sid in champ:
            continue
        if sp.get("forme") and not sp.get("isMega"):
            continue        # 모양만 다른 폼(싸리용 늘어진 모습 등)은 기본 폼으로 충분
        base_id = to_id(sp["baseSpecies"])
        src = MANUAL_SETS.get(sid) or gen9.get(sid) or (gen9.get(base_id) if sp.get("isMega") else None)
        if not src:
            report.append(f"  세트 없음: {sp['name']}")
            continue
        can = learnable(sid)
        sets = []
        for s in src["sets"]:
            role = ROLE_MAP.get(s["role"])
            if not role or "Tera Blast" in s["movepool"]:
                continue
            pool = [m for m in s["movepool"] if to_id(m) in can and to_id(m) in moves]
            abil = sp["abilities"] if sp.get("isMega") else [a for a in s.get("abilities", []) if a in sp["abilities"]]
            if len(pool) < 4 or not abil:
                continue
            sets.append({"role": role, "movepool": pool, "abilities": abil or sp["abilities"][:1]})
        if sets:
            out[sid] = {"level": 50, "sets": sets}
            report.append(f"  {sp['name']}: 세트 {len(sets)}개")
        else:
            report.append(f"  쓸 수 있는 세트 없음: {sp['name']}")

    dest = ROOT / "data" / "teams" / f"reg{REG_CODE}"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "extra_sets.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"새로 만든 세트: 포켓몬 {len(out)}마리 → {dest / 'extra_sets.json'}")
    print("\n".join(report))


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "showdown/pokemon-showdown"))
