"""DQN용 상태 벡터, 행동 마스크, 행동 ↔ 주문 변환.

행동 10개
---------
    0~3 : 기술 1~4
    4~7 : 메가진화 + 기술 1~4
    8~9 : 대기 중인 포켓몬 1·2로 교체 (선출 3마리 중 활성이 아닌 2마리, 팀 순서대로)
불가능한 행동은 mask = 0 으로 막는다. (PP 없음, 메가 불가, 기절, 묶임 등)

상태 벡터 (STATE_SIZE 차원, 모두 대략 0~1 범위)
------------------------------------------------
1. 기술 슬롯 4개 x 12: 존재·사용 가능, 분류(물리/특수/변화), 상대 남은 HP 대비 기대 데미지,
   1타 확률, 명중률, 선공 여부, 상성 배율, 메가진화 시 기대 데미지·1타 확률
2. 위협 4: 상대가 내게 줄 최대 기대 데미지, 그때의 1타 확률, 상대 선공 확률, 내 스피드 우위
3. 교체 후보 2 x 6: 존재, 살아 있음, HP, 들어가면 줄 데미지, 받을 데미지, 그때 1타 당할 확률
4. 포켓몬 6마리 x 35: (내 활성, 내 대기 2, 상대 활성, 상대 다른 2) HP, 기절, 공개 여부,
   상태이상 7, 타입 18, 종족값 6, 메가 여부
5. 랭크 2 x 5: 양측 활성 포켓몬 공격~스피드 랭크
6. 필드 17: 날씨 4, 양측 벽 3+3, 양측 스텔스록, 메가 가능, 상대 메가 사용, 턴, 양측 남은 수

계산값(1~3)은 챔피언스 데미지 공식으로 만든 것이라, 처음부터 "무엇이 아픈지"를 알고 학습을 시작한다.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

import numpy as np

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agents.adapter import field_for, opponent_mon, own_mon, species_id  # noqa: E402
from agents.heuristic import HeuristicBrain  # noqa: E402
from env.champions_calc import ChampionsData, Mon, default_data, effective_speed, to_id  # noqa: E402

N_ACTIONS = 10
TYPES = ["Normal", "Fire", "Water", "Grass", "Electric", "Ice", "Fighting", "Poison", "Ground", "Flying",
         "Psychic", "Bug", "Rock", "Ghost", "Dragon", "Dark", "Steel", "Fairy"]
STATUSES = [None, "brn", "par", "psn", "tox", "slp", "frz"]
BOOST_STATS = ["atk", "def", "spa", "spd", "spe"]
WEATHERS = ["sun", "rain", "sand", "snow"]
_WEATHER_MAP = {"sunnyday": "sun", "desolateland": "sun", "raindance": "rain", "primordialsea": "rain",
                "sandstorm": "sand", "snowscape": "snow", "hail": "snow", "snow": "snow"}
_STATUS_MAP = {"BRN": "brn", "PAR": "par", "PSN": "psn", "TOX": "tox", "SLP": "slp", "FRZ": "frz"}

MOVE_FEATS = 12
THREAT_FEATS = 4
BENCH_FEATS = 6
MON_FEATS = 3 + len(STATUSES) + len(TYPES) + 6 + 1
FIELD_FEATS = 4 + 3 + 3 + 2 + 2 + 1 + 2
STATE_SIZE = 4 * MOVE_FEATS + THREAT_FEATS + 2 * BENCH_FEATS + 6 * MON_FEATS + 2 * len(BOOST_STATS) + FIELD_FEATS


# ---------------------------------------------------------------------------
# 행동 ↔ 주문
# ---------------------------------------------------------------------------
def brought_team(battle) -> list:
    """선출된 3마리 (팀 프리뷰에서 고른 것). 정보가 없으면 지금까지 나온 포켓몬."""
    team = list(battle.team.values())
    picked = [p for p in team if getattr(p, "_selected_in_teampreview", False)]
    if not picked:
        picked = [p for p in team if p.active or p.revealed or p.fainted]
    return picked[:3] if len(picked) >= 3 else (picked + [p for p in team if p not in picked])[:3]


def bench_slots(battle) -> list:
    """교체 슬롯 2개에 대응하는 포켓몬 (없으면 None)."""
    bench = [p for p in brought_team(battle) if not p.active]
    return (bench + [None, None])[:2]


def move_slots(battle) -> list:
    """기술 슬롯 4개 (사용할 수 없으면 None). 고정 기술(반동·모으기 등)은 슬롯 0에 넣는다."""
    me = battle.active_pokemon
    if me is None:
        return [None] * 4
    known = list(me.moves.values())[:4]
    avail = {m.id: m for m in battle.available_moves}
    if len(avail) == 1 and next(iter(avail)) not in {m.id for m in known}:
        return [next(iter(avail.values())), None, None, None]
    return [(m if m.id in avail else None) for m in known] + [None] * (4 - len(known))


def action_mask(battle) -> np.ndarray:
    mask = np.zeros(N_ACTIONS, dtype=np.int8)
    if not battle.force_switch:
        for i, m in enumerate(move_slots(battle)):
            if m is not None:
                mask[i] = 1
                if battle.can_mega_evolve:
                    mask[4 + i] = 1
    avail = {to_id(p.species) for p in battle.available_switches} | \
            {to_id(p.base_species) for p in battle.available_switches}
    if not battle.trapped or battle.force_switch:
        for j, p in enumerate(bench_slots(battle)):
            if p is not None and not p.fainted and (to_id(p.species) in avail or to_id(p.base_species) in avail):
                mask[8 + j] = 1
    return mask


def action_to_order(player, battle, action: int):
    """행동 번호 → poke-env 주문. 불가능한 행동이면 None."""
    if action < 8:
        m = move_slots(battle)[action % 4]
        if m is None:
            return None
        return player.create_order(m, mega=action >= 4 and bool(battle.can_mega_evolve))
    p = bench_slots(battle)[action - 8]
    if p is None:
        return None
    for s in battle.available_switches:
        if to_id(s.base_species) == to_id(p.base_species):
            return player.create_order(s)
    return None


def order_to_action(battle, order) -> Optional[int]:
    """poke-env 주문 → 행동 번호 (휴리스틱 봇의 선택을 같은 번호로 비교할 때 사용)."""
    target = getattr(order, "order", None)
    if target is None:
        return None
    if hasattr(target, "base_species"):  # 교체
        for j, p in enumerate(bench_slots(battle)):
            if p is not None and to_id(p.base_species) == to_id(target.base_species):
                return 8 + j
        return None
    for i, m in enumerate(move_slots(battle)):
        if m is not None and m.id == target.id:
            return i + (4 if getattr(order, "mega", False) else 0)
    return None


# ---------------------------------------------------------------------------
# 상태 벡터
# ---------------------------------------------------------------------------
class StateEncoder:
    def __init__(self, data: Optional[ChampionsData] = None, brain: Optional[HeuristicBrain] = None):
        self.data = data or default_data()
        self.brain = brain or HeuristicBrain(self.data)

    # ---- 포켓몬 한 마리 ----
    def _mon_vec(self, pokemon, known: bool = True) -> list[float]:
        if pokemon is None:
            return [0.0] * MON_FEATS
        try:
            sid = species_id(pokemon, self.data)
            sd = self.data.species[sid]
        except KeyError:
            return [0.0] * MON_FEATS
        st = getattr(pokemon, "status", None)
        status = _STATUS_MAP.get(st.name) if st is not None else None
        v = [pokemon.current_hp_fraction if not pokemon.fainted else 0.0, float(pokemon.fainted), float(known)]
        v += [float(status == s) for s in STATUSES]
        v += [float(t in sd["types"]) for t in TYPES]
        v += [sd["baseStats"][s] / 200 for s in ("hp", "atk", "def", "spa", "spd", "spe")]
        v.append(float(sd["isMega"]))
        return v

    @staticmethod
    def _boosts(pokemon) -> list[float]:
        b = (pokemon.boosts if pokemon is not None else {}) or {}
        return [b.get(s, 0) / 6 for s in BOOST_STATS]

    def encode(self, battle) -> tuple[np.ndarray, np.ndarray]:
        """(상태 벡터, 행동 마스크)"""
        mask = action_mask(battle)
        vec: list[float] = []
        me_p, opp_p = battle.active_pokemon, battle.opponent_active_pokemon
        try:
            me = own_mon(me_p, self.data) if me_p is not None else None
            me_mega = own_mon(me_p, self.data, as_mega=True) if (me_p is not None and battle.can_mega_evolve) else me
            opp = opponent_mon(opp_p, self.data) if opp_p is not None else None
        except KeyError:
            me = me_mega = opp = None
        fld_opp, fld_me = field_for(battle, True), field_for(battle, False)
        opp_known = [to_id(m) for m in (opp_p.moves if opp_p is not None else {})]

        # 1. 기술 슬롯
        for i, m in enumerate(move_slots(battle)):
            mv = self.data.moves.get(to_id(m.id)) if m is not None else None
            if mv is None or me is None or opp is None:
                vec += [0.0] * MOVE_FEATS
                continue
            mid = to_id(m.id)
            dmg, ko = self.brain.expected_damage(me, opp, mid, fld_opp)
            dmg_m, ko_m = self.brain.expected_damage(me_mega, opp, mid, fld_opp)
            hp = max(1, opp.hp)
            eff = self.data.effectiveness(mv["type"], opp.types) if mv["category"] != "Status" else 1.0
            vec += [1.0, float(mask[i]),
                    float(mv["category"] == "Physical"), float(mv["category"] == "Special"),
                    float(mv["category"] == "Status"),
                    min(dmg / hp, 1.5), ko, (mv.get("accuracy") or 100) / 100, float(mv["priority"] > 0),
                    np.log2(eff + 1e-9) / 2 if eff > 0 else -1.5,
                    min(dmg_m / hp, 1.5), ko_m]

        # 2. 위협
        if me is not None and opp is not None:
            t_dmg, t_ko, _ = self.brain.best_threat(opp, me, opp_known, fld_me)
            p_first = self.brain.p_opponent_first(me, opp, 0, 0, fld_me)
            vec += [min(t_dmg / max(1, me.hp), 1.5), t_ko, p_first, 1.0 - p_first]
        else:
            vec += [0.0] * THREAT_FEATS

        # 3. 교체 후보
        bench = bench_slots(battle)
        for p in bench:
            if p is None or p.fainted or opp is None:
                vec += [float(p is not None), 0.0, 0.0, 0.0, 0.0, 0.0]
                continue
            try:
                mine = own_mon(p, self.data)
            except KeyError:
                vec += [1.0, 1.0, p.current_hp_fraction, 0.0, 0.0, 0.0]
                continue
            off = 0.0
            for mid in [to_id(x) for x in p.moves]:
                d, _ = self.brain.expected_damage(mine, opp, mid, fld_opp)
                off = max(off, d / max(1, opp.hp))
            inc, in_ko, _ = self.brain.best_threat(opp, mine, opp_known, fld_me)
            vec += [1.0, 1.0, p.current_hp_fraction, min(off, 1.5), min(inc / max(1, mine.hp), 1.5), in_ko]

        # 4. 포켓몬 6마리
        vec += self._mon_vec(me_p)
        for p in bench:
            vec += self._mon_vec(p)
        vec += self._mon_vec(opp_p)
        others = [p for p in battle.opponent_team.values() if not p.active][:2]
        for k in range(2):
            vec += self._mon_vec(others[k]) if k < len(others) else [0.0] * MON_FEATS

        # 5. 랭크
        vec += self._boosts(me_p) + self._boosts(opp_p)

        # 6. 필드
        weather = None
        for w in (battle.weather or {}):
            weather = _WEATHER_MAP.get(w.name.lower())
        vec += [float(weather == w) for w in WEATHERS]
        mine_sc = {sc.name for sc in (battle.side_conditions or {})}
        opp_sc = {sc.name for sc in (battle.opponent_side_conditions or {})}
        for names in (mine_sc, opp_sc):
            vec += [float("REFLECT" in names), float("LIGHT_SCREEN" in names), float("AURORA_VEIL" in names)]
        vec += [float("STEALTH_ROCK" in mine_sc), float("STEALTH_ROCK" in opp_sc)]
        vec += [float(bool(battle.can_mega_evolve)), float(bool(getattr(battle, "_opponent_used_mega_evolve", False)))]
        vec.append(min(battle.turn, 30) / 30)
        my_alive = sum(1 for p in brought_team(battle) if not p.fainted)
        opp_fainted = sum(1 for p in battle.opponent_team.values() if p.fainted)
        vec += [my_alive / 3, (3 - opp_fainted) / 3]

        arr = np.asarray(vec, dtype=np.float32)
        assert arr.shape[0] == STATE_SIZE, f"상태 크기 불일치: {arr.shape[0]} != {STATE_SIZE}"
        return np.nan_to_num(arr, nan=0.0, posinf=1.5, neginf=-1.5), mask


FEATURE_NAMES = (
    [f"move{i}_{n}" for i in range(4) for n in ("exists", "usable", "phys", "spec", "status", "dmg", "ko", "acc",
                                                 "priority", "eff", "mega_dmg", "mega_ko")]
    + ["threat_dmg", "threat_ko", "opp_first", "me_first"]
    + [f"bench{j}_{n}" for j in range(2) for n in ("exists", "alive", "hp", "offense", "incoming", "in_ko")]
    + [f"{who}_{n}" for who in ("me", "bench0", "bench1", "opp", "opp_other0", "opp_other1")
       for n in (["hp", "fainted", "known"] + [f"status_{s}" for s in STATUSES] + [f"type_{t}" for t in TYPES]
                 + [f"base_{s}" for s in ("hp", "atk", "def", "spa", "spd", "spe")] + ["is_mega"])]
    + [f"me_boost_{s}" for s in BOOST_STATS] + [f"opp_boost_{s}" for s in BOOST_STATS]
    + [f"weather_{w}" for w in WEATHERS]
    + [f"{side}_{s}" for side in ("my", "opp") for s in ("reflect", "lightscreen", "auroraveil")]
    + ["my_stealthrock", "opp_stealthrock", "can_mega", "opp_mega_used", "turn", "my_alive", "opp_alive"]
)
assert len(FEATURE_NAMES) == STATE_SIZE
