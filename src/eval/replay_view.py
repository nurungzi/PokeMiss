"""리플레이(관전자 시점)를 poke-env 전투 객체처럼 보이게 재구성한다.

목적: 상위 플레이어가 실제로 고른 행동을, 같은 상황에서 DQN·휴리스틱이 무엇을 골랐을지와 비교하려면
StateEncoder / HeuristicPlayer가 요구하는 poke-env 속성들(active_pokemon, available_moves ...)이 필요하다.
관전자 로그에는 서버 요청(request)이 없으므로, 파서 결과로 그 속성들을 흉내 낸다.

가정 (리플레이로는 알 수 없는 부분)
- 행동하는 쪽(나)의 기술: 경기 전체에서 드러난 기술 (플레이어 본인은 자기 기술을 다 알기 때문)
- 행동하는 쪽의 선출 3마리: 경기 중 등장한 포켓몬 (끝까지 안 나온 포켓몬은 알 수 없음)
- 능력치: 상대와 같은 기본 가정(HP 32 + 주 공격 능력 32 + 스피드 2)
- 도구·특성: 그 시점까지 드러난 것, 없으면 경기 전체에서 드러난 것
- 메가진화 가능: 아직 메가진화하지 않았고, 이 포켓몬이 경기 중 메가진화한 적이 있으면
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
sys.path.insert(0, str(SRC / "parser"))

from agents.adapter import assumed_sp  # noqa: E402
from showdown_log import MonState  # noqa: E402
from env.champions_calc import ChampionsData, calc_stats, default_data, to_id  # noqa: E402
from env.state import bench_slots, move_slots  # noqa: E402
from showdown_log import ParsedBattle, TurnRecord  # noqa: E402


@dataclass(frozen=True)
class _Named:
    """poke-env의 Enum(Status, Weather, SideCondition)처럼 .name만 쓰이는 값."""
    name: str


@dataclass(eq=False)
class ViewMove:
    id: str


@dataclass(eq=False)
class ViewMon:
    species: str
    base_species: str
    base_stats: dict
    stats: dict
    max_hp: int
    current_hp: int
    current_hp_fraction: float
    boosts: dict
    status: Optional[_Named]
    item: Optional[str]
    ability: Optional[str]
    moves: dict
    fainted: bool
    active: bool
    revealed: bool = True
    _selected_in_teampreview: bool = True


@dataclass(eq=False)
class ViewBattle:
    battle_tag: str
    turn: int
    active_pokemon: Optional[ViewMon]
    opponent_active_pokemon: Optional[ViewMon]
    team: dict
    opponent_team: dict
    available_moves: list
    available_switches: list
    can_mega_evolve: bool
    weather: dict
    side_conditions: dict
    opponent_side_conditions: dict
    _opponent_used_mega_evolve: bool
    force_switch: bool = False
    trapped: bool = False
    fields: dict = field(default_factory=dict)


_WEATHER_NAMES = {"sun": "SUNNYDAY", "rain": "RAINDANCE", "sand": "SANDSTORM", "snow": "SNOW"}


def _cond_name(text: str) -> str:
    return text.replace("move: ", "").upper().replace(" ", "_").replace("-", "_")


def _species_key(name: str, data: ChampionsData) -> Optional[str]:
    sid = to_id(name)
    if sid in data.species:
        return sid
    base = to_id(name.split("-")[0])
    return base if base in data.species else None


class ReplayViewBuilder:
    def __init__(self, battle: ParsedBattle, data: Optional[ChampionsData] = None, own_sets: Optional[dict] = None,
                 extras: Optional[dict] = None):
        """own_sets: 수동 입력처럼 내 파티를 정확히 알 때 {side: {"picks": [종 이름...], "sets": {기본 종 ID: 세트}}}
        세트 = {"moves": [기술 이름 4개], "item": 도구, "ability": 특성, "sp": 능력 포인트, "nature": 성격}"""
        self.b = battle
        # extras: 수동 기록에서 계산한 턴 시작 시점 상태 {턴: {"field", "vol", "items"}} (manual.field 형식)
        #   로그에 없는 필드·설치기술·순풍·도발·앵콜·도구 소모를 평가에 반영한다
        self.extras = extras or {}
        self.data = data or default_data()
        self.own_sets = own_sets or {}
        # 경기 전체에서 드러난 정보 (사후 정보)
        self.final = {}
        for side in ("p1", "p2"):
            last_state = None
            for t in battle.turns:
                last_state = t.state[side]
            self.final[side] = last_state
        self.mega_mons = {side: {m.base_species for m in (self.final[side].mons.values() if self.final[side] else [])
                                 if m.mega or m.species.endswith("-Mega")} for side in ("p1", "p2")}
        # 구애 계열 도구 고정: 턴 시작 시점에 활성 포켓몬이 나온 뒤 마지막으로 쓴 기술 {(side, turn): (포켓몬, 기술)}
        self.last_move = {}
        for side in ("p1", "p2"):
            cur = None                                    # (활성 포켓몬 키, 마지막 기술)
            for t in battle.turns:
                active = t.state[side].active
                if cur and cur[0] != active:
                    cur = None
                if cur:
                    self.last_move[(side, t.turn)] = cur
                act = t.actions.get(side)
                if act and act.kind == "move" and act.name and active and act.user in ("", active):
                    cur = (active, act.name)
                elif act and act.kind == "switch":
                    cur = None

    def _final_mon(self, side: str, key: str):
        st = self.final[side]
        return st.mons.get(key) if st else None

    def _known_set(self, side: str, base_sid: str) -> Optional[dict]:
        return (self.own_sets.get(side) or {}).get("sets", {}).get(base_sid)

    def _mon(self, side: str, key: str, ms, me_side: bool) -> Optional[ViewMon]:
        sid = _species_key(ms.species, self.data)
        if sid is None:
            return None
        sd = self.data.species[sid]
        base_sid = _species_key(ms.base_species, self.data) or sid
        known = self._known_set(side, base_sid) if me_side else None
        if known:
            stats = calc_stats(sid, known.get("sp") or {}, known.get("nature") or "serious", self.data)
        else:
            stats = calc_stats(sid, assumed_sp(sid, self.data), "serious", self.data)
        fin = self._final_mon(side, key)
        if known:
            move_names = list(known.get("moves") or [])[:4]
        elif me_side and fin is not None:
            move_names = list(fin.moves)[:4]
        else:
            move_names = list(ms.moves)[:4]
        item = ms.item
        if item is None and known:
            item = known.get("item") or ""
        if item is None and me_side and fin is not None and fin.item:
            item = fin.item
        if item is None and ms.mega and fin is not None:
            item = fin.item
        ability = ms.ability or (known.get("ability") if known else None) or \
            (fin.ability if (me_side and fin is not None) else None)
        hp_frac = 0.0 if ms.fainted else ms.hp
        return ViewMon(
            species=sid, base_species=base_sid, base_stats=dict(sd["baseStats"]),
            stats={k: v for k, v in stats.items() if k != "hp"}, max_hp=stats["hp"],
            current_hp=round(stats["hp"] * hp_frac), current_hp_fraction=hp_frac,
            boosts={k: v for k, v in ms.boosts.items() if v}, status=_Named(ms.status.upper()) if ms.status else None,
            item=item, ability=ability, moves={to_id(m): ViewMove(to_id(m)) for m in move_names},
            fainted=ms.fainted, active=False,
        )

    def build(self, t: TurnRecord, side: str) -> Optional[ViewBattle]:
        foe = "p2" if side == "p1" else "p1"
        me_state, op_state = t.state[side], t.state[foe]
        if me_state.active is None or op_state.active is None:
            return None
        # 내 팀: 경기 전체에서 등장한 포켓몬 (등장 순서)
        final_me = self.final[side]
        team = {}
        keys = list(final_me.mons.keys()) if final_me else []
        picks = (self.own_sets.get(side) or {}).get("picks") or []
        for name in picks:                      # 아직 등장하지 않은 선출 포켓몬도 교체 후보로
            if name not in keys and name not in me_state.mons:
                keys.append(name)
        for key in keys:
            ms = me_state.mons.get(key) or (final_me.mons.get(key) if final_me else None) or MonState(key, key)
            v = self._mon(side, key, ms, me_side=True)
            if v is None:
                return None
            v.active = key == me_state.active
            team[f"{side}: {key}"] = v
        opp_team = {}
        for key, ms in op_state.mons.items():
            v = self._mon(foe, key, ms, me_side=False)
            if v is None:
                return None
            v.active = key == op_state.active
            opp_team[f"{foe}: {key}"] = v
        me = next((v for v in team.values() if v.active), None)
        opp = next((v for v in opp_team.values() if v.active), None)
        if me is None or opp is None or me.fainted:
            return None
        my_active_state = me_state.mons[me_state.active]
        known_active = self._known_set(side, _species_key(my_active_state.base_species, self.data) or "")
        has_stone = bool(known_active and self.data.items.get(to_id(known_active.get("item")), {}).get("megaStone"))
        can_mega = (not me_state.mega_used and not my_active_state.mega
                    and (my_active_state.base_species in self.mega_mons[side] or has_stone))
        if can_mega and me.item is None:
            return None
        # 구애머리띠·구애안경·구애스카프: 나온 뒤 처음 쓴 기술만 계속 쓸 수 있다
        available = list(me.moves.values())
        locked = self.last_move.get((side, t.turn))
        if locked and locked[0] == me_state.active and to_id(me.item or "").startswith("choice"):
            only = [m for m in available if m.id == to_id(locked[1])]
            if only:
                available = only
        weather = {}
        if t.state.get("weather"):
            weather[_Named(t.state["weather"].upper().replace(" ", ""))] = 0
        my_sc = {_Named(_cond_name(c)): 0 for c in me_state.conditions}
        op_sc = {_Named(_cond_name(c)): 0 for c in op_state.conditions}
        fields = {}
        ex = self.extras.get(t.turn)
        if ex:
            weather, fields, my_sc, op_sc = self._apply_field(ex.get("field") or {}, side)
            available = self._apply_restrictions(available, (ex.get("vol") or {}).get("my") or {}, me)
            self._apply_items(ex.get("items") or {}, team, opp_team)
            if available is None:
                return None
        return ViewBattle(
            battle_tag=f"replay-{side}-{t.turn}", turn=t.turn, active_pokemon=me, opponent_active_pokemon=opp,
            team=team, opponent_team=opp_team, available_moves=available,
            available_switches=[v for v in team.values() if not v.active and not v.fainted],
            can_mega_evolve=can_mega, weather=weather,
            side_conditions=my_sc, opponent_side_conditions=op_sc, fields=fields,
            _opponent_used_mega_evolve=op_state.mega_used,
        )

    # ---------- 수동 기록에서 온 턴 시작 상태 반영 ----------
    @staticmethod
    def _apply_field(fld: dict, side: str):
        """manual.field 형식 → poke-env 이름 (weather, fields, 내 쪽 / 상대 쪽 side_conditions)."""
        weather = {}
        w = (fld.get("weather") or {}).get("kind") if isinstance(fld.get("weather"), dict) else fld.get("weather")
        if w:
            weather[_Named(_WEATHER_NAMES.get(w, w.upper()))] = 0
        fields = {}
        tr = (fld.get("terrain") or {}).get("kind") if isinstance(fld.get("terrain"), dict) else fld.get("terrain")
        if tr:
            fields[_Named(f"{tr.upper()}_TERRAIN")] = 0
        if fld.get("trickroom"):
            fields[_Named("TRICK_ROOM")] = 0

        def conds(sd: dict) -> dict:
            out = {}
            for key, name in (("reflect", "REFLECT"), ("lightscreen", "LIGHT_SCREEN"),
                              ("auroraveil", "AURORA_VEIL"), ("tailwind", "TAILWIND")):
                if sd.get(key):
                    out[_Named(name)] = 0
            if sd.get("stealthrock"):
                out[_Named("STEALTH_ROCK")] = 1
            if sd.get("stickyweb"):
                out[_Named("STICKY_WEB")] = 1
            for key, name in (("spikes", "SPIKES"), ("toxicspikes", "TOXIC_SPIKES")):
                if sd.get(key):
                    out[_Named(name)] = int(sd[key])
            return out
        return weather, fields, conds(fld.get("my") or {}), conds(fld.get("opp") or {})

    def _apply_restrictions(self, available: list, vol: dict, me) -> Optional[list]:
        """도발(변화기 금지), 앵콜·역린류·모으기(그 기술만) — 쓸 수 있는 기술이 없으면 None(평가 제외)."""
        if vol.get("recharge"):
            return None
        only = None
        if vol.get("charge"):
            only = vol["charge"]
        elif vol.get("lock"):
            only = vol["lock"]
        elif isinstance(vol.get("encore"), dict) and vol["encore"].get("move"):
            only = vol["encore"]["move"]
        if only:
            kept = [m for m in available if m.id == to_id(only)]
            return kept or available
        if vol.get("taunt"):
            kept = [m for m in available if self.data.moves.get(m.id, {}).get("category") != "Status"]
            return kept or None
        return available

    @staticmethod
    def _apply_items(items: dict, team: dict, opp_team: dict):
        """소모한 내 도구는 없음으로, 드러난 상대 도구는 채운다. items = {"my": {이름: 도구|None}, "opp": {...}}"""
        for who, tm in (("my", team), ("opp", opp_team)):
            cur = items.get(who) or {}
            for key, v in tm.items():
                name = key.split(": ", 1)[-1]
                if name not in cur:
                    continue
                if who == "my":
                    v.item = cur[name] or ""
                elif cur[name] and not v.item:
                    v.item = cur[name]


def chosen_action(view: ViewBattle, t: TurnRecord, side: str) -> Optional[int]:
    """그 턴에 플레이어가 실제로 고른 행동 번호 (비교할 수 없는 턴이면 None)."""
    act = t.actions[side]
    if act.forced or act.kind not in ("move", "switch"):
        return None
    if act.kind == "move":
        mid = to_id(act.name)
        for i, m in enumerate(move_slots(view)):
            if m is not None and m.id == mid:
                return i + (4 if act.mega and view.can_mega_evolve else 0)
        return None
    target = to_id(act.name)
    for j, p in enumerate(bench_slots(view)):
        if p is not None and (to_id(p.species) == target or to_id(p.base_species) == target.split("mega")[0]):
            return 8 + j
    return None
