"""턴 기록의 자동 처리 규칙 — 필드(날씨·필드·트릭룸·벽·순풍·설치 기술), 지속 효과(도발·앵콜·반동·고정·모으기·
대타출동·씨뿌리기·하품), 도구 소모, 기술·특성에 따른 랭크 변화, 상태이상.

원칙
- 기술 데이터(data/processed/champions/moves.json)에 있는 정보와 내 파티(도구·특성을 알고 있음)만으로 판단한다.
- 상대 특성은 드러나기 전까지 모르므로 상대 특성 발동은 추측하지 않는다 (사용자가 직접 입력).
- HP는 언제나 사용자가 입력한 값을 쓴다 (설치 기술 피해 등은 자동으로 깎지 않음).
- 빗나감을 체크한 기술은 부가 효과를 적용하지 않는다.

상태 구조 (턴 시작/끝 스냅샷)
field = {
  "weather": {"kind": "sand", "left": 5, "src": "Tyranitar", "side": "my", "ext": False, "ask": False} | None,
  "terrain": {"kind": "electric", ...} | None,
  "trickroom": {"left": 5} | None,
  "my":  {"reflect": {...left}, "lightscreen": ..., "auroraveil": ..., "tailwind": ...,
          "stealthrock": bool, "spikes": 0~3, "toxicspikes": 0~2, "stickyweb": bool},
  "opp": {...같은 구조},
}
vol = {"my": {"taunt": 남은 턴, "encore": {"move", "left"}, "recharge": bool, "lock": 기술, "charge": 기술,
              "sub": bool, "seed": bool, "yawn": 남은 턴},
       "opp": {...}}
"""
from __future__ import annotations

import copy
from typing import Optional

from env.champions_calc import ChampionsData, _WEATHER_ALIASES, default_data, to_id

SIDES = ("my", "opp")
FOE = {"my": "opp", "opp": "my"}
DURATION = 5
EXTENDED = 8
WEATHER_ROCK = {"sun": "heatrock", "rain": "damprock", "sand": "smoothrock", "snow": "icyrock"}
WEATHER_ABILITY = {"drought": "sun", "drizzle": "rain", "sandstream": "sand", "snowwarning": "snow",
                   "orichalcumpulse": "sun"}
TERRAIN_ABILITY = {"electricsurge": "electric", "grassysurge": "grassy", "psychicsurge": "psychic",
                   "mistysurge": "misty", "hadronengine": "electric"}
SCREENS = ("reflect", "lightscreen", "auroraveil")
HAZARDS = ("stealthrock", "spikes", "toxicspikes", "stickyweb")
HAZARD_MAX = {"spikes": 3, "toxicspikes": 2}
HAZARD_ON_HIT = {"ceaselessedge": "spikes", "stoneaxe": "stealthrock"}
SCREEN_BREAKERS = {"brickbreak", "psychicfangs", "ragingbull"}
LOCK_MOVES = {"outrage", "petaldance", "thrash", "ragingfury"}
NO_DROP_ABILITIES = {"clearbody", "whitesmoke", "fullmetalbody"}
TAUNT_TURNS = 3
ENCORE_TURNS = 3

WEATHER_KO = {"sun": "쾌청", "rain": "비", "sand": "모래바람", "snow": "설경"}
TERRAIN_KO = {"electric": "일렉트릭필드", "grassy": "그래스필드", "psychic": "사이코필드", "misty": "미스트필드"}
COND_KO = {"reflect": "리플렉터", "lightscreen": "빛의장막", "auroraveil": "오로라베일", "tailwind": "순풍",
           "stealthrock": "스텔스록", "spikes": "압정", "toxicspikes": "독압정", "stickyweb": "끈적끈적네트"}
STAT_KO = {"atk": "공격", "def": "방어", "spa": "특공", "spd": "특방", "spe": "스피드"}


def empty_side() -> dict:
    return {"reflect": None, "lightscreen": None, "auroraveil": None, "tailwind": None,
            "stealthrock": False, "spikes": 0, "toxicspikes": 0, "stickyweb": False}


def empty_field() -> dict:
    return {"weather": None, "terrain": None, "trickroom": None, "my": empty_side(), "opp": empty_side()}


def empty_vol() -> dict:
    return {"my": {}, "opp": {}}


# ---------------------------------------------------------------------------
# 데이터 도우미
# ---------------------------------------------------------------------------
class Ctx:
    """한 턴을 처리하는 데 필요한 정보 묶음."""

    def __init__(self, data: ChampionsData, my_sets: dict, items: dict):
        self.data = data
        self.my_sets = my_sets            # {이름: 세트} 내 파티
        self.items = items                # {"my": {이름: 도구|None}, "opp": {이름: 도구}} 현재 도구 (소모 반영)

    def move(self, name) -> dict:
        return self.data.moves.get(to_id(name), {}) if name else {}

    def species(self, name) -> dict:
        return self.data.species.get(to_id(name), {}) if name else {}

    def types(self, name) -> list:
        return self.species(name).get("types", [])

    def ability(self, side, name) -> str:
        if side == "my" and name in self.my_sets:
            return to_id(self.my_sets[name].get("ability"))
        abil = self.species(name).get("abilities") or []
        abil = list(abil.values()) if isinstance(abil, dict) else list(abil)
        if abil and all(to_id(a) == to_id(abil[0]) for a in abil):
            return to_id(abil[0])                 # 상대라도 특성이 하나뿐이면 확정 (예: 부유)
        return ""

    def item(self, side, name) -> str:
        return to_id(self.items.get(side, {}).get(name) or "")

    def grounded(self, side, name) -> bool:
        if "Flying" in self.types(name):
            return False
        if self.ability(side, name) == "levitate" or self.item(side, name) == "airballoon":
            return False
        return True

    def effectiveness(self, move_name, target, target_side: str) -> float:
        mv = self.move(move_name)
        if not mv or mv.get("category") == "Status":
            return 1.0
        if mv["type"] == "Ground" and not self.grounded(target_side, target):   # 비행·부유·풍선
            return 0.0
        return self.data.effectiveness(mv["type"], self.types(target))


def _weather_kind(move_weather) -> Optional[str]:
    return _WEATHER_ALIASES.get(to_id(move_weather)) if move_weather else None


def _terrain_kind(t) -> Optional[str]:
    t = to_id(t)
    for k in TERRAIN_KO:
        if t.startswith(k):
            return k
    return None


def status_immune(ctx: Ctx, status: str, target: str, side: str, field: dict, move_name: str = "") -> bool:
    types = set(ctx.types(target))
    if status == "brn" and "Fire" in types:
        return True
    if status == "par" and ("Electric" in types or (to_id(move_name) == "thunderwave" and "Ground" in types)):
        return True
    if status in ("psn", "tox") and types & {"Poison", "Steel"}:
        return True
    if status == "frz" and "Ice" in types:
        return True
    terr = (field.get("terrain") or {}).get("kind")
    if ctx.grounded(side, target):
        if terr == "misty":
            return True
        if terr == "electric" and status == "slp":
            return True
    return False


# ---------------------------------------------------------------------------
# 한 턴 처리
# ---------------------------------------------------------------------------
class TurnResult:
    """자동 처리 결과 — 화면 미리보기와 저장에 함께 쓴다."""

    def __init__(self, field, vol, items):
        self.field = field
        self.vol = vol
        self.items = items                 # {"my": {이름: 도구|None}, "opp": {...}}
        self.boosts = {"my": {}, "opp": {}}  # {side: {포켓몬: {스탯: 변화량}}}
        self.status = {"my": {}, "opp": {}}  # {side: {포켓몬: 상태이상}}
        self.reveals = {"opp_item": {}}      # 상대 도구 확정 {포켓몬: 도구}
        self.entry: list[dict] = []          # 등장하면서 설치기술로 잃은 HP [{side, mon, frac, phase}]
        self.notes: list[str] = []

    def add_boost(self, side, mon, stats: dict):
        cur = self.boosts[side].setdefault(mon, {})
        for k, v in stats.items():
            if k in STAT_KO:
                cur[k] = cur.get(k, 0) + int(v)


def _set_timed(slot: Optional[dict], kind, src, side, ext) -> dict:
    return {"kind": kind, "left": EXTENDED if ext else DURATION, "src": src, "side": side, "ext": bool(ext),
            "ask": False}


SPIKES_FRAC = {1: 1 / 8, 2: 1 / 6, 3: 1 / 4}


def hazard_loss(ctx: Ctx, field: dict, side: str, mon: str) -> tuple[float, list[str]]:
    """side 쪽에 깔린 스텔스록·압정뿌리기로 mon이 등장하면서 잃는 최대 HP 비율과 원인."""
    sd = field[side]
    if ctx.item(side, mon) == "heavydutyboots" or ctx.ability(side, mon) == "magicguard":
        return 0.0, []
    frac, why = 0.0, []
    if sd.get("stealthrock"):
        frac += ctx.data.effectiveness("Rock", ctx.types(mon)) / 8
        why.append("스텔스록")
    if sd.get("spikes") and ctx.grounded(side, mon):
        frac += SPIKES_FRAC.get(min(3, int(sd["spikes"])), 0)
        why.append(f"압정뿌리기 {int(sd['spikes'])}단")
    return frac, why


def hazard_hp(loss: float, side: str, max_hp: int) -> int:
    """설치기술 피해량: 내 쪽은 실수치(내림), 상대 쪽은 % (반올림)."""
    return int(max_hp * loss) if side == "my" else round(100 * loss)


def apply_entry(ctx: Ctx, res: TurnResult, side: str, mon: str, foe_active: Optional[str], end_of_turn=False,
                phase: str = "switch", cur_hp: Optional[tuple] = None, ko: bool = False) -> bool:
    """포켓몬이 등장할 때: 설치기술 피해, 내 특성(날씨·필드·위협), 독압정 흡수.
    cur_hp=(현재 HP, 최대 HP) — 내 쪽은 실수치, 상대 쪽은 (%, 100). 설치기술로 기절하면 True (특성은 발동 안 함).
    ko=True: 사용자가 '등장하자마자 기절'로 입력한 경우."""
    f = res.field
    if phase != "lead":
        loss, why = hazard_loss(ctx, f, side, mon)
        if loss > 0:
            if cur_hp is not None and not ko:
                ko = hazard_hp(loss, side, cur_hp[1]) >= cur_hp[0]
            res.entry.append({"side": side, "mon": mon, "frac": loss, "phase": phase, "ko": bool(ko)})
            res.notes.append(f"{'내' if side == 'my' else '상대'} {mon}: {'·'.join(why)} 피해 −{round(loss * 100)}%"
                             + (" → 기절" if ko else ""))
    if ko:
        return True
    if side == "my":
        ab = ctx.ability(side, mon)
        if ab in WEATHER_ABILITY:
            kind = WEATHER_ABILITY[ab]
            ext = ctx.item(side, mon) == WEATHER_ROCK[kind]
            f["weather"] = _set_timed(f["weather"], kind, mon, side, ext)
            res.notes.append(f"{WEATHER_KO[kind]} 시작 ({EXTENDED if ext else DURATION}턴, {mon} 특성)")
        if ab in TERRAIN_ABILITY:
            kind = TERRAIN_ABILITY[ab]
            ext = ctx.item(side, mon) == "terrainextender"
            f["terrain"] = _set_timed(f["terrain"], kind, mon, side, ext)
            res.notes.append(f"{TERRAIN_KO[kind]} 시작 ({EXTENDED if ext else DURATION}턴, {mon} 특성)")
        if ab == "intimidate" and foe_active:
            res.add_boost("opp", foe_active, {"atk": -1})
            res.notes.append(f"위협: 상대 {foe_active} 공격 −1")
    # 독압정: 땅에 있는 독 타입이 나오면 흡수
    if f[side]["toxicspikes"] and "Poison" in ctx.types(mon) and ctx.grounded(side, mon):
        f[side]["toxicspikes"] = 0
        res.notes.append(f"{mon}이(가) {'내' if side == 'my' else '상대'} 쪽 독압정을 흡수")
    return False


def apply_move(ctx: Ctx, res: TurnResult, side: str, user: str, move_name: str, target: str, missed: bool,
               target_switched_in_this_turn: bool = False):
    """기술 하나의 부가 효과 (필드·벽·설치 기술·랭크·상태이상·지속 효과)."""
    f, v = res.field, res.vol
    foe = FOE[side]
    mid = to_id(move_name)
    mv = ctx.move(move_name)
    if not mv:
        return
    cat = mv.get("category")
    # --- 기술을 쓰기만 하면 되는 것 (빗나감과 무관한 자기 대상 효과) ---
    if mv.get("weather"):
        kind = _weather_kind(mv["weather"])
        if kind:
            ext = side == "my" and ctx.item(side, user) == WEATHER_ROCK.get(kind)
            f["weather"] = _set_timed(f["weather"], kind, user, side, ext)
            res.notes.append(f"{WEATHER_KO[kind]} 시작 ({EXTENDED if ext else DURATION}턴)")
    if mv.get("terrain"):
        kind = _terrain_kind(mv["terrain"])
        if kind:
            ext = side == "my" and ctx.item(side, user) == "terrainextender"
            f["terrain"] = _set_timed(f["terrain"], kind, user, side, ext)
            res.notes.append(f"{TERRAIN_KO[kind]} 시작 ({EXTENDED if ext else DURATION}턴)")
    if mv.get("pseudoWeather") == "trickroom":
        if f["trickroom"]:
            f["trickroom"] = None
            res.notes.append("트릭룸 해제")
        else:
            f["trickroom"] = {"left": DURATION, "src": user, "side": side}
            res.notes.append("트릭룸 시작 (5턴)")
    sc = mv.get("sideCondition")
    if sc in SCREENS or sc == "tailwind":
        if sc == "auroraveil" and (f["weather"] or {}).get("kind") != "snow":
            res.notes.append("오로라베일 실패 (설경이 아님)")
        elif not f[side].get(sc):
            ext = sc in SCREENS and side == "my" and ctx.item(side, user) == "lightclay"
            left = 4 if sc == "tailwind" else (EXTENDED if ext else DURATION)
            f[side][sc] = {"left": left, "src": user, "side": side, "ext": bool(ext), "ask": False}
            res.notes.append(f"{'내' if side == 'my' else '상대'} 쪽 {COND_KO[sc]} ({left}턴)")
    if mv.get("boosts") and mv.get("target") in ("self", "adjacentAllyOrSelf", "allySide", "allies"):
        res.add_boost(side, user, mv["boosts"])
    if mid == "substitute":
        v[side]["sub"] = True
        res.notes.append(f"{user} 대타출동")
    if mid in LOCK_MOVES:
        v[side]["lock"] = move_name
    if "recharge" in (mv.get("flags") or []) and not missed:
        v[side]["recharge"] = True
        res.notes.append(f"{user}: 다음 턴 반동으로 행동 못 함")
    if "charge" in (mv.get("flags") or []):
        sun = (f["weather"] or {}).get("kind") == "sun"
        if not (mid in ("solarbeam", "solarblade") and sun):
            if v[side].get("charge") == move_name:
                v[side].pop("charge", None)          # 이번 턴이 두 번째 턴 (발사)
            else:
                v[side]["charge"] = move_name        # 이번 턴은 모으기 → 다음 턴 같은 기술
    if mv.get("status") and mv.get("target") == "self":   # 잠자기
        res.status[side][user] = mv["status"]
    # 설치 기술 (반사·실패는 사용자가 필드 바에서 고친다)
    if sc in HAZARDS:
        cur = f[foe][sc]
        if sc in HAZARD_MAX:
            if cur < HAZARD_MAX[sc]:
                f[foe][sc] = cur + 1
        else:
            f[foe][sc] = True
        res.notes.append(f"{'상대' if foe == 'opp' else '내'} 쪽 {COND_KO[sc]}"
                         + (f" {f[foe][sc]}층" if sc in HAZARD_MAX else ""))
    if mid == "courtchange":
        for k in SCREENS + HAZARDS + ("tailwind",):
            f["my"][k], f["opp"][k] = f["opp"][k], f["my"][k]
        res.notes.append("코트체인지: 양쪽 벽·설치 기술 교환")
    if mid == "tidyup":
        for s in SIDES:
            for h in HAZARDS:
                f[s][h] = 0 if h in HAZARD_MAX else False
            v[s].pop("sub", None)
        res.add_boost(side, user, {"atk": 1, "spe": 1})
        res.notes.append("정리정돈: 양쪽 설치 기술·대타출동 제거")

    if missed or not target:
        return
    # --- 상대에게 맞아야 하는 효과 ---
    eff = ctx.effectiveness(move_name, target, foe)
    if cat != "Status" and eff == 0:
        return
    sub = bool(v[foe].get("sub")) and "bypasssub" not in (mv.get("flags") or [])   # 대타출동이 막는 효과
    if mid in ("rapidspin", "mortalspin"):
        for h in HAZARDS:
            f[side][h] = 0 if h in HAZARD_MAX else False
        v[side].pop("seed", None)
        res.notes.append(f"{'내' if side == 'my' else '상대'} 쪽 설치 기술·씨뿌리기 제거")
    if mid == "defog":
        for s in SIDES:
            for h in HAZARDS:
                f[s][h] = 0 if h in HAZARD_MAX else False
        for k in SCREENS:
            f[foe][k] = None
        f["terrain"] = None
        res.notes.append("안개제거: 양쪽 설치 기술·상대 벽·필드 제거")
    if mid in SCREEN_BREAKERS and any(f[foe].get(k) for k in SCREENS):
        for k in SCREENS:
            f[foe][k] = None
        res.notes.append(f"{'상대' if foe == 'opp' else '내'} 쪽 벽 파괴")
    if mid in HAZARD_ON_HIT:
        h = HAZARD_ON_HIT[mid]
        if h in HAZARD_MAX:
            f[foe][h] = min(HAZARD_MAX[h], f[foe][h] + 1)
        else:
            f[foe][h] = True
        res.notes.append(f"{'상대' if foe == 'opp' else '내'} 쪽 {COND_KO[h]}")
    vs = mv.get("volatileStatus")
    if vs == "taunt" and not sub:
        v[foe]["taunt"] = TAUNT_TURNS
        res.notes.append(f"{target} 도발 ({TAUNT_TURNS}턴)")
    if vs == "encore":
        v[foe]["encore"] = {"move": None, "left": ENCORE_TURNS}   # 대상의 마지막 기술은 화면에서 채운다
        res.notes.append(f"{target} 앵콜 ({ENCORE_TURNS}턴)")
    if vs == "leechseed" and "Grass" not in ctx.types(target) and not v[foe].get("sub"):
        v[foe]["seed"] = True
        res.notes.append(f"{target} 씨뿌리기")
    if vs == "yawn" and not sub:
        v[foe]["yawn"] = 2
        res.notes.append(f"{target} 하품 (다음 턴 끝에 잠듦)")
    # 상태이상
    st = mv.get("status") if mv.get("target") != "self" else None
    if not st:
        for sec in mv.get("secondaries") or []:
            if sec.get("chance") == 100 and sec.get("status"):
                st = sec["status"]
    if st and not sub and not status_immune(ctx, st, target, foe, f, move_name):
        res.status[foe][target] = st
    # 상대 랭크를 내리는 효과
    drops = {}
    if mv.get("boosts") and mv.get("target") not in ("self", "adjacentAllyOrSelf", "allySide", "allies"):
        drops = dict(mv["boosts"])
    for sec in mv.get("secondaries") or []:
        if sec.get("chance") == 100 and sec.get("boosts"):
            for k, x in sec["boosts"].items():
                drops[k] = drops.get(k, 0) + x
    if drops and not sub:
        _apply_drop(ctx, res, foe, target, drops, by_side=side, by_mon=user)
    if mv.get("selfBoost"):
        res.add_boost(side, user, mv["selfBoost"])


def _apply_drop(ctx: Ctx, res: TurnResult, side: str, mon: str, drops: dict, by_side: str, by_mon: str):
    """상대가 일으킨 랭크 변화. 내 쪽은 특성을 알고 있으니 클리어바디·미러아머·오기·승기를 반영."""
    ab = ctx.ability(side, mon) if side == "my" else ""
    neg = {k: x for k, x in drops.items() if x < 0}
    pos = {k: x for k, x in drops.items() if x > 0}
    if pos:
        res.add_boost(side, mon, pos)
    if not neg:
        return
    if ab in NO_DROP_ABILITIES:
        res.notes.append(f"{mon}: 특성으로 능력 하락 무효")
        return
    if ab == "mirrorarmor":
        res.add_boost(by_side, by_mon, neg)
        res.notes.append(f"{mon}: 미러아머로 능력 하락 반사")
        return
    res.add_boost(side, mon, neg)
    if ab == "defiant":
        res.add_boost(side, mon, {"atk": 2})
    if ab == "competitive":
        res.add_boost(side, mon, {"spa": 2})


def apply_hit_reactions(ctx: Ctx, res: TurnResult, side: str, mon: str, move_name: str, hp_before_full: bool,
                        hp_after: Optional[float]):
    """내 포켓몬이 공격을 맞았을 때: 도구 소모(기합의띠·풍선·약점보험), 특성(지구력·깨어진갑옷)."""
    if side != "my":
        return
    mv = ctx.move(move_name)
    if not mv or mv.get("category") == "Status":
        return
    eff = ctx.effectiveness(move_name, mon, side)
    if eff == 0:
        return
    item = ctx.item(side, mon)
    if item == "airballoon":
        res.items[side][mon] = None
        res.notes.append(f"{mon}의 풍선이 터짐")
    if item == "focussash" and hp_before_full and hp_after == 1:
        res.items[side][mon] = None
        res.notes.append(f"{mon}의 기합의띠 발동 (소모)")
    if item == "weaknesspolicy" and eff > 1 and (hp_after is None or hp_after > 0):
        res.items[side][mon] = None
        res.add_boost(side, mon, {"atk": 2, "spa": 2})
        res.notes.append(f"{mon}의 약점보험 발동: 공격·특공 +2")
    ab = ctx.ability(side, mon)
    if ab == "stamina" and (hp_after is None or hp_after > 0):
        res.add_boost(side, mon, {"def": 1})
    if ab == "weakarmor" and mv.get("category") == "Physical" and (hp_after is None or hp_after > 0):
        res.add_boost(side, mon, {"def": -1, "spe": 2})


def end_of_turn(ctx: Ctx, res: TurnResult, active: dict, statuses: dict, stayed: dict, opp_knocked_out: bool):
    """턴 끝: 남은 턴 줄이기, 하품, 구슬, 가속·자기과신, 도발·앵콜 줄이기."""
    f, v = res.field, res.vol
    for key in ("weather", "terrain"):
        slot = f[key]
        if slot:
            slot["left"] -= 1
            if slot["left"] <= 0:
                if slot.get("side") == "opp" and not slot.get("ext") and not slot.get("asked"):
                    slot["left"], slot["ask"] = 0, True      # 상대가 깐 것: 끝났는지 다음 턴에 물어본다
                else:
                    f[key] = None
    if f["trickroom"]:
        f["trickroom"]["left"] -= 1
        if f["trickroom"]["left"] <= 0:
            f["trickroom"] = None
    for s in SIDES:
        for k in SCREENS + ("tailwind",):
            slot = f[s][k]
            if slot:
                slot["left"] -= 1
                if slot["left"] <= 0:
                    if k in SCREENS and slot.get("side") == "opp" and not slot.get("ext") and not slot.get("asked"):
                        slot["left"], slot["ask"] = 0, True
                    else:
                        f[s][k] = None
        vs = v[s]
        for k in ("taunt",):
            if vs.get(k):
                vs[k] -= 1
                if vs[k] <= 0:
                    vs.pop(k)
        if vs.get("encore"):
            vs["encore"]["left"] -= 1
            if vs["encore"]["left"] <= 0:
                vs.pop("encore")
        mon = active.get(s)
        if vs.get("yawn"):
            vs["yawn"] -= 1
            if vs["yawn"] <= 0:
                vs.pop("yawn")
                if mon and not statuses.get(s) and not status_immune(ctx, "slp", mon, s, f):
                    res.status[s][mon] = "slp"
                    res.notes.append(f"{mon} 하품으로 잠듦")
        if mon and not statuses.get(s) and not res.status[s].get(mon):
            item = ctx.item(s, mon)
            if item == "flameorb" and not status_immune(ctx, "brn", mon, s, f):
                res.status[s][mon] = "brn"
                res.notes.append(f"{mon} 화염구슬 발동")
            if item == "toxicorb" and not status_immune(ctx, "tox", mon, s, f):
                res.status[s][mon] = "tox"
                res.notes.append(f"{mon} 맹독구슬 발동")
        if s == "my" and mon:
            ab = ctx.ability(s, mon)
            if ab == "speedboost" and stayed.get(s):
                res.add_boost(s, mon, {"spe": 1})
            if ab == "moxie" and opp_knocked_out:
                res.add_boost(s, mon, {"atk": 1})


def clear_on_switch_out(res: TurnResult, side: str, baton_pass: bool = False, shed_tail: bool = False):
    """교체로 나가면 사라지는 지속 효과. 바톤터치는 대타출동을 넘겨준다(씨뿌리기는 해제)."""
    v = res.vol[side]
    keep_sub = v.get("sub") if baton_pass else None
    for k in ("taunt", "encore", "lock", "charge", "recharge", "seed", "yawn", "sub"):
        v.pop(k, None)
    if keep_sub or shed_tail:
        v["sub"] = True


# ---------------------------------------------------------------------------
# 한 턴 전체
# ---------------------------------------------------------------------------
def process_turn(ctx: Ctx, field_start: dict, vol_start: dict, items_start: dict, turn: dict, before: dict) -> TurnResult:
    """turn(행동·결과 입력)과 턴 시작 상태(before: current_state 결과)로 턴 끝 상태를 계산한다."""
    res = TurnResult(copy.deepcopy(field_start), copy.deepcopy(vol_start), copy.deepcopy(items_start))
    ctx.items = res.items                       # 턴 도중 소모된 도구(풍선 등)를 바로 반영
    acts = {"my": turn.get("my") or {}, "opp": turn.get("opp") or {}}
    active = {"my": before["my_active"], "opp": before["opp_active"]}
    luck = set(turn.get("luck") or [])
    v = res.vol
    # 이번 턴 행동으로 지속 효과 정리 (행동을 했으면 반동·모으기 상태는 소비)
    for s in SIDES:
        a = acts[s]
        v[s].pop("recharge", None)
        if a.get("kind") != "move" or (v[s].get("lock") and to_id(a.get("move")) != to_id(v[s]["lock"])):
            v[s].pop("lock", None)
        if v[s].get("charge") and (a.get("kind") != "move" or to_id(a.get("move")) != to_id(v[s]["charge"])):
            v[s].pop("charge", None)
    # 1) 일반 교체 (기술보다 먼저)
    switched_in = {"my": None, "opp": None}
    for s in SIDES:
        a = acts[s]
        if a.get("kind") == "switch" and a.get("target"):
            clear_on_switch_out(res, s)
            active[s] = a["target"]
            switched_in[s] = a["target"]
    def hp_of(s, mon):
        if s == "my":
            mx = (before.get("my_max") or {}).get(mon)
            return ((before.get("my_hp") or {}).get(mon, mx), mx) if mx else None
        return ((before.get("opp_hp") or {}).get(mon, 100), 100)

    for s in SIDES:
        if switched_in[s]:
            apply_entry(ctx, res, s, switched_in[s], active[FOE[s]], cur_hp=hp_of(s, switched_in[s]))
    # 2) 기술 (행동 순서대로)
    order = ["my", "opp"] if turn.get("first", "me") == "me" else ["opp", "my"]
    full_hp = {"my": before["my_hp"].get(active["my"], 0) >= before["my_max"].get(active["my"], 1)}
    for s in order:
        a = acts[s]
        if a.get("kind") != "move" or not a.get("move"):
            continue
        user, target = active[s], active[FOE[s]]
        missed = f"{s}_miss" in luck
        apply_move(ctx, res, s, user, a["move"], target, missed)
        if s == "opp" and not missed:
            # 내 포켓몬이 맞은 반응 (기술 교체 전 HP는 pivot_hp, 아니면 턴 후 HP)
            hp_after = None
            if (turn.get("my") or {}).get("pivot") and turn.get("first") != "me":
                hp_after = turn.get("my_pivot_hp")
            elif not (turn.get("my") or {}).get("pivot") and not turn.get("my_dragged"):
                hp_after = 0 if turn.get("my_faint") else turn.get("my_hp")
            apply_hit_reactions(ctx, res, "my", target, a["move"], full_hp["my"], hp_after)
        if a.get("pivot"):
            baton = to_id(a["move"]) == "batonpass"
            shed = to_id(a["move"]) == "shedtail"
            sub_before = res.vol[s].get("sub")
            clear_on_switch_out(res, s, baton_pass=baton and sub_before, shed_tail=shed)
            active[s] = a["pivot"]
            apply_entry(ctx, res, s, a["pivot"], active[FOE[s]], phase="pivot", cur_hp=hp_of(s, a["pivot"]))
    # 앵콜 대상 기술: 맞은 쪽의 이번 턴 기술
    for s in SIDES:
        enc = v[s].get("encore")
        if enc and not enc.get("move"):
            a = acts[s]
            if a.get("kind") == "move" and a.get("move"):
                enc["move"] = a["move"]
            else:
                v[s].pop("encore")
    # 3) 강제 교체
    for s in SIDES:
        if turn.get(f"{s}_dragged"):
            clear_on_switch_out(res, s)
            active[s] = turn[f"{s}_dragged"]
            apply_entry(ctx, res, s, active[s], active[FOE[s]], phase="drag", cur_hp=hp_of(s, active[s]))
    # 4) 턴 끝
    statuses = {"my": turn.get("my_status"), "opp": turn.get("opp_status")}
    stayed = {s: active[s] == before[f"{s}_active"] for s in SIDES}
    end_of_turn(ctx, res, active, statuses, stayed, bool(turn.get("opp_faint")))
    # 5) 기절 → 다음 포켓몬 (턴 끝 뒤에 나오므로 남은 턴은 줄이지 않는다)
    for s in SIDES:
        if turn.get(f"{s}_faint"):
            clear_on_switch_out(res, s)
            res.boosts[s].pop(active[s], None)
            # 기절 뒤 나왔다가 설치기술로 바로 기절한 포켓몬 (사용자 확인)
            for m in turn.get(f"{s}_hazard_ko") or []:
                clear_on_switch_out(res, s)
                active[s] = m
                apply_entry(ctx, res, s, m, active[FOE[s]], end_of_turn=True, phase="faint", ko=True)
                res.boosts[s].pop(m, None)
            nxt = turn.get(f"{s}_next")
            if nxt:
                active[s] = nxt
                apply_entry(ctx, res, s, nxt, active[FOE[s]], end_of_turn=True, phase="faint")
    return res


def initial_state(game: dict, ctx: Ctx) -> TurnResult:
    """1턴 시작 전: 선봉이 나오면서 생기는 효과 (내 특성)."""
    res = TurnResult(empty_field(), empty_vol(), copy.deepcopy(ctx.items))
    my_lead, opp_lead = game["picks"][0], game.get("opp_lead")
    apply_entry(ctx, res, "my", my_lead, opp_lead, phase="lead")
    return res


def answer_expiry(field: dict, key: str, side: Optional[str], kept: bool, extra: int = 3) -> dict:
    """상대가 깐 날씨·필드·벽이 5턴을 넘겼는지 사용자 답으로 정리. kept면 3턴 연장."""
    f = copy.deepcopy(field)
    slot = f[key] if side is None else f[side][key]
    if not slot:
        return f
    if kept:
        slot.update({"left": extra, "ask": False, "asked": True, "ext": True})
    else:
        if side is None:
            f[key] = None
        else:
            f[side][key] = None
    return f
