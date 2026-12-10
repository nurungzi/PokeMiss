"""포켓몬 챔피언스 수동 기록 → 복기 평가.

포켓몬 챔피언스는 배틀 로그를 내보내지 않으므로, 사용자가 턴마다 직접 입력한 기록을 받는다.
이 모듈은 그 기록을 Showdown 프로토콜 형식의 로그로 바꿔서, 이미 검증한 로그 파서·복기 평가를
그대로 쓰게 한다. (입력은 챔피언스용, 평가 엔진은 Showdown 리플레이로 검증한 것 그대로)

데이터 구조
-----------
파티 세트 (party["sets"]의 원소)
    {"species": "Garchomp", "item": "Garchompite", "ability": "Rough Skin",
     "moves": ["Earthquake", ...], "nature": "Jolly", "sp": {"atk": 32, "spe": 32, "hp": 2}}

경기 기록 (game)
    {"party_id", "picks": [선출 3마리 이름, 첫 번째가 선봉], "opp_preview": [상대 6마리],
     "opp_lead": 상대 선봉, "turns": [턴 기록...], "end": {"reason", "winner": "me"|"opp"|None}}

턴 기록 (game["turns"]의 원소) — 필수: 양측 행동, 턴 후 HP
    {"turn": 1,
     "my":  {"kind": "move"|"switch"|"none", "move": 기술, "target": 교체 대상, "mega": bool},
     "opp": {"kind": ..., "move": ..., "target": ..., "mega": bool},
     "first": "me"|"opp",               # 둘 다 기술이고 우선도가 같을 때 누가 먼저였는지
     "my_hp": 실수치, "opp_hp": %,      # 턴이 끝난 뒤 HP
     "my_status", "opp_status",          # None / brn / par / psn / tox / slp / frz
     "my_faint", "opp_faint": bool,
     "my_next", "opp_next": 기절·교체 뒤 새로 나온 포켓몬 (없으면 None)
     # 선택 입력
     "my_boosts", "opp_boosts": {능력: 랭크},  "weather": None/SunnyDay/RainDance/Sandstorm/Snowscape,
     "opp_item", "opp_ability": 드러난 도구·특성,
     "luck": ["my_crit", "opp_crit", "my_miss", "opp_miss"]}
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "src", ROOT / "src" / "env", ROOT / "src" / "parser"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from env.champions_calc import ChampionsData, calc_stats, default_data, to_id  # noqa: E402

STAT_KEYS = {"hp": "hp", "atk": "atk", "def": "def", "spa": "spa", "spd": "spd", "spe": "spe"}
EXPORT_STAT = {"HP": "hp", "Atk": "atk", "Def": "def", "SpA": "spa", "SpD": "spd", "Spe": "spe"}
from env.regulation import FORMAT_NAME, REG_LABEL  # noqa: E402
STATUS_NAMES = {None: "없음", "brn": "화상", "par": "마비", "psn": "독", "tox": "맹독", "slp": "잠듦", "frz": "얼음"}
WEATHERS = {None: "없음", "SunnyDay": "쾌청", "RainDance": "비", "Sandstorm": "모래바람", "Snowscape": "설경"}


# ---------------------------------------------------------------------------
# 파티
# ---------------------------------------------------------------------------
def empty_set() -> dict:
    return {"species": "", "item": "", "ability": "", "moves": ["", "", "", ""], "nature": "Serious", "sp": {}}


def parse_showdown_team(text: str) -> list[dict]:
    """Showdown 내보내기 텍스트 → 세트 목록. ('EVs:' 줄은 챔피언스 능력 포인트로 읽는다)"""
    sets = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [l.strip() for l in block.strip().splitlines() if l.strip()]
        if not lines:
            continue
        head = lines[0]
        item = ""
        if " @ " in head:
            head, item = head.split(" @ ", 1)
        head = re.sub(r"\s*\((M|F)\)\s*$", "", head).strip()
        m = re.match(r"^.*\((.+)\)$", head)      # 별명 (종)
        species = m.group(1).strip() if m else head
        s = empty_set()
        s.update(species=species, item=item.strip(), moves=[])
        for l in lines[1:]:
            if l.startswith("Ability:"):
                s["ability"] = l.split(":", 1)[1].strip()
            elif l.startswith("EVs:"):
                for part in l.split(":", 1)[1].split("/"):
                    part = part.strip()
                    if not part:
                        continue
                    num, stat = part.split()
                    if stat in EXPORT_STAT:
                        s["sp"][EXPORT_STAT[stat]] = int(num)
            elif l.endswith("Nature"):
                s["nature"] = l.replace("Nature", "").strip()
            elif l.startswith("- "):
                s["moves"].append(l[2:].strip())
        s["moves"] = (s["moves"] + ["", "", "", ""])[:4]
        sets.append(s)
    return sets


def export_showdown_team(sets: list[dict]) -> str:
    out = []
    for s in sets:
        if not s.get("species"):
            continue
        lines = [f"{s['species']}{' @ ' + s['item'] if s.get('item') else ''}"]
        if s.get("ability"):
            lines.append(f"Ability: {s['ability']}")
        sp = " / ".join(f"{v} {k}" for k, v in (("HP", s['sp'].get('hp', 0)), ("Atk", s['sp'].get('atk', 0)),
                                                ("Def", s['sp'].get('def', 0)), ("SpA", s['sp'].get('spa', 0)),
                                                ("SpD", s['sp'].get('spd', 0)), ("Spe", s['sp'].get('spe', 0))) if v)
        if sp:
            lines.append(f"EVs: {sp}")
        lines.append(f"{s.get('nature') or 'Serious'} Nature")
        lines += [f"- {m}" for m in s.get("moves", []) if m]
        out.append("\n".join(lines))
    return "\n\n".join(out)


def set_stats(s: dict, data: Optional[ChampionsData] = None) -> dict:
    data = data or default_data()
    return calc_stats(s["species"], s.get("sp") or {}, s.get("nature") or "serious", data)


def mega_form(s: dict, data: Optional[ChampionsData] = None) -> Optional[str]:
    """세트의 메가스톤으로 될 수 있는 메가 폼 이름."""
    data = data or default_data()
    stone = data.items.get(to_id(s.get("item")), {}).get("megaStone")
    sp = data.species.get(to_id(s.get("species")))
    if not stone or not sp:
        return None
    return stone.get(sp["name"]) if isinstance(stone, dict) else None


def validate_party(sets: list[dict], data: Optional[ChampionsData] = None) -> list[str]:
    """현재 레귤레이션 규칙 검사. 문제가 없으면 빈 목록."""
    data = data or default_data()
    issues, items, nums = [], {}, {}
    filled = [s for s in sets if s.get("species")]
    if len(filled) != 6:
        issues.append(f"포켓몬이 {len(filled)}마리예요 (6마리 필요).")
    for s in filled:
        sid = to_id(s["species"])
        sd = data.species.get(sid)
        name = s["species"]
        if not sd:
            issues.append(f"{name}: 챔피언스 데이터에 없는 포켓몬이에요.")
            continue
        if not sd.get("legal"):
            issues.append(f"{name}: {REG_LABEL}에서 쓸 수 없는 포켓몬이에요.")
        if sd["num"] in nums:
            issues.append(f"{name}: {nums[sd['num']]}와(과) 같은 도감 번호예요 (종 조항).")
        nums[sd["num"]] = name
        if s.get("item"):
            iid = to_id(s["item"])
            if iid not in data.items:
                issues.append(f"{name}: '{s['item']}'은(는) 챔피언스에서 쓸 수 없는 도구예요.")
            elif iid in items:
                issues.append(f"{name}: 도구 '{s['item']}'이(가) {items[iid]}와(과) 겹쳐요 (도구 조항).")
            items[iid] = name
        if s.get("ability") and s["ability"] not in sd["abilities"]:
            issues.append(f"{name}: 특성 '{s['ability']}'을(를) 가질 수 없어요.")
        legal_moves = set(data.learnsets.get(sid, []))
        moves = [m for m in s.get("moves", []) if m]
        if not moves:
            issues.append(f"{name}: 기술이 없어요.")
        for m in moves:
            if legal_moves and to_id(m) not in legal_moves:
                issues.append(f"{name}: '{m}'을(를) 배울 수 없어요.")
        sp = s.get("sp") or {}
        if any(v > 32 for v in sp.values()):
            issues.append(f"{name}: 능력 포인트는 능력치당 최대 32예요.")
        if sum(sp.values()) > 66:
            issues.append(f"{name}: 능력 포인트 합계가 {sum(sp.values())}예요 (최대 66).")
    return issues


# ---------------------------------------------------------------------------
# 경기 기록 → 로그
# ---------------------------------------------------------------------------
def own_sets_for(game: dict, party: dict, data: Optional[ChampionsData] = None) -> dict:
    data = data or default_data()
    sets = {}
    for s in party["sets"]:
        if s.get("species"):
            sets[to_id(s["species"])] = {"moves": [m for m in s["moves"] if m], "item": s.get("item") or "",
                                         "ability": s.get("ability") or None, "sp": s.get("sp") or {},
                                         "nature": s.get("nature") or "serious"}
    return {"p1": {"picks": list(game["picks"]), "sets": sets}}


def build_log(game: dict, party: dict, my_name: str = "나", opp_name: str = "상대",
              data: Optional[ChampionsData] = None) -> str:
    """경기 기록 → Showdown 프로토콜 로그 텍스트."""
    data = data or default_data()
    by_name = {s["species"]: s for s in party["sets"] if s.get("species")}
    max_hp = {n: set_stats(s, data)["hp"] for n, s in by_name.items()}
    my_hp = {n: max_hp[n] for n in game["picks"]}
    opp_hp: dict = {}
    cur = {"p1": game["picks"][0], "p2": game["opp_lead"]}
    form = {"p1": {}, "p2": {}}                 # 메가진화 후 이름
    status = {"p1": {}, "p2": {}}
    boosts = {"p1": {}, "p2": {}}               # 활성 포켓몬의 현재 랭크 (바톤터치로 넘겨줄 때 사용)

    def disp(side, name):
        return form[side].get(name, name)

    def hp_text(side, name):
        if side == "p1":
            return f"{my_hp.get(name, max_hp.get(name, 100))}/{max_hp.get(name, 100)}"
        return f"{opp_hp.get(name, 100)}/100"

    def switch_line(side, name):
        return f"|switch|{side}a: {name}|{disp(side, name)}, L50|{hp_text(side, name)}" + \
            (f" {status[side][name]}" if status[side].get(name) else "")

    L = [f"|player|p1|{my_name}||", f"|player|p2|{opp_name}||", "|teamsize|p1|3", "|teamsize|p2|3",
         "|gametype|singles", "|gen|9", f"|tier|{FORMAT_NAME}"]
    L += [f"|poke|p1|{n}, L50|" for n in by_name]
    L += [f"|poke|p2|{n}, L50|" for n in game["opp_preview"]]
    L += ["|teampreview|3", "|start|", switch_line("p1", cur["p1"]), switch_line("p2", cur["p2"])]

    sides = {"me": "p1", "opp": "p2"}
    entry_hp = current_state(game, party, data).get("entry_hp", {})   # 기절 뒤 나온 포켓몬의 설치기술 피해 후 HP
    for t in game.get("turns", []):
        L.append(f"|turn|{t['turn']}")
        acts = {"p1": t.get("my") or {}, "p2": t.get("opp") or {}}
        # 1) 교체 (항상 먼저)
        for side in ("p1", "p2"):
            a = acts[side]
            if a.get("kind") == "switch" and a.get("target"):
                cur[side] = a["target"]
                L.append(switch_line(side, cur[side]))
        # 2) 메가진화
        for side in ("p1", "p2"):
            a = acts[side]
            if a.get("kind") == "move" and a.get("mega"):
                name = cur[side]
                base_name = data.species.get(to_id(name), {}).get("name", name)
                s = by_name.get(name) if side == "p1" else None
                if side == "p1":
                    mega = mega_form(s, data) if s else None
                else:   # 상대는 메가스톤을 모르므로 첫 번째 메가 폼으로 본다
                    mega = next((f["name"] for f in data.species.values()
                                 if f["isMega"] and f["baseSpecies"] == base_name), None)
                if mega:
                    form[side][name] = mega
                    L.append(f"|detailschange|{side}a: {name}|{mega}, L50")
                    L.append(f"|-mega|{side}a: {name}|{base_name}|{(s or {}).get('item', '')}")
        # 3) 기술 (행동 순서대로)
        order = ["p1", "p2"] if t.get("first", "me") == "me" else ["p2", "p1"]
        luck = set(t.get("luck") or [])
        for side in order:
            a = acts[side]
            if a.get("kind") != "move" or not a.get("move"):
                continue
            foe = "p2" if side == "p1" else "p1"
            who = "my" if side == "p1" else "opp"
            L.append(f"|move|{side}a: {cur[side]}|{a['move']}|{foe}a: {cur[foe]}")
            if f"{who}_miss" in luck:
                L.append(f"|-miss|{side}a: {cur[side]}|{foe}a: {cur[foe]}")
            if f"{who}_crit" in luck:
                L.append(f"|-crit|{foe}a: {cur[foe]}")
            # 유턴·퀵턴·볼트체인지 등: 기술을 쓴 뒤 바로 교체 (들어간 포켓몬의 HP는 울퉁불퉁멧 등 반영)
            if a.get("pivot"):
                out, php = cur[side], t.get(f"{who}_pivot_hp")
                if php is not None:
                    if side == "p1":
                        my_hp[out] = int(php)
                    else:
                        opp_hp[out] = int(php)
                    if int(php) == 0:
                        L += [f"|-damage|{side}a: {out}|0 fnt", f"|faint|{side}a: {out}"]
                    else:
                        L.append(f"|-damage|{side}a: {out}|{hp_text(side, out)}")
                passed = boosts[side].pop(out, {}) if to_id(a["move"]) == "batonpass" else {}
                boosts[side].pop(out, None)
                cur[side] = a["pivot"]
                L.append(switch_line(side, cur[side]))
                for stat, v in passed.items():        # 바톤터치: 랭크를 그대로 넘겨받음
                    L.append(f"|-setboost|{side}a: {cur[side]}|{stat}|{int(v)}")
                if passed:
                    boosts[side][cur[side]] = dict(passed)
        # 3-2) 강제 교체 (드래곤테일·울부짖기·레드카드 등): 밀려난 포켓몬 HP → 끌려 나온 포켓몬
        for side, who in (("p1", "my"), ("p2", "opp")):
            if t.get(f"{who}_dragged"):
                out, dhp = cur[side], t.get(f"{who}_dragged_hp")
                if dhp is not None:
                    if side == "p1":
                        my_hp[out] = int(dhp)
                    else:
                        opp_hp[out] = int(dhp)
                    if int(dhp) == 0:
                        L += [f"|-damage|{side}a: {out}|0 fnt", f"|faint|{side}a: {out}"]
                    else:
                        L.append(f"|-damage|{side}a: {out}|{hp_text(side, out)}")
                cur[side] = t[f"{who}_dragged"]
                L.append(switch_line(side, cur[side]).replace("|switch|", "|drag|", 1))
        # 4) 턴 결과
        if t.get("weather") is not None:
            L.append(f"|-weather|{t['weather'] or 'none'}")
        for side, hp_key, st_key, faint_key, boosts_key in (("p1", "my_hp", "my_status", "my_faint", "my_boosts"),
                                                              ("p2", "opp_hp", "opp_status", "opp_faint", "opp_boosts")):
            name = cur[side]
            if t.get(faint_key):
                if side == "p1":
                    my_hp[name] = 0
                else:
                    opp_hp[name] = 0
                L.append(f"|-damage|{side}a: {name}|0 fnt")
                L.append(f"|faint|{side}a: {name}")
                continue
            if t.get(hp_key) is not None:
                if side == "p1":
                    my_hp[name] = int(t[hp_key])
                else:
                    opp_hp[name] = int(t[hp_key])
                L.append(f"|-damage|{side}a: {name}|{hp_text(side, name)}")
            new_st = t.get(st_key)
            if new_st and status[side].get(name) != new_st:
                status[side][name] = new_st
                L.append(f"|-status|{side}a: {name}|{new_st}")
            elif not new_st and status[side].get(name):
                status[side].pop(name, None)
                L.append(f"|-curestatus|{side}a: {name}|")
            for stat, v in (t.get(boosts_key) or {}).items():
                L.append(f"|-setboost|{side}a: {name}|{stat}|{int(v)}")
            if t.get(boosts_key) is not None:
                boosts[side][name] = {k: int(v) for k, v in t[boosts_key].items() if int(v)}
        if t.get("opp_item"):
            L.append(f"|-item|p2a: {cur['p2']}|{t['opp_item']}")
        if t.get("opp_ability"):
            L.append(f"|-ability|p2a: {cur['p2']}|{t['opp_ability']}")
        # 5) 기절·교체 뒤 새로 나온 포켓몬 (설치기술로 바로 기절한 포켓몬 포함)
        for side, who in (("p1", "my"), ("p2", "opp")):
            for m in t.get(f"{who}_hazard_ko") or []:
                cur[side] = m
                L.append(switch_line(side, m))
                (my_hp if side == "p1" else opp_hp)[m] = 0
                L.append(f"|-damage|{side}a: {m}|0 fnt|[from] Stealth Rock")
                L.append(f"|faint|{side}a: {m}")
            if t.get(f"{who}_next"):
                cur[side] = t[f"{who}_next"]
                L.append(switch_line(side, cur[side]))
                after = entry_hp.get(t["turn"], {}).get((who, cur[side]))
                if after is not None:
                    (my_hp if side == "p1" else opp_hp)[cur[side]] = after
                    L.append(f"|-damage|{side}a: {cur[side]}|{hp_text(side, cur[side])}|[from] Stealth Rock")
    end = game.get("end") or {}
    if end.get("winner") == "me":
        L.append(f"|win|{my_name}")
    elif end.get("winner") == "opp":
        L.append(f"|win|{opp_name}")
    return "\n".join(L)


# ---------------------------------------------------------------------------
# 입력 도우미
# ---------------------------------------------------------------------------
def suggest_order(my_act: dict, opp_act: dict, data: Optional[ChampionsData] = None) -> Optional[str]:
    """교체·우선도로 행동 순서를 정할 수 있으면 'me' / 'opp', 같은 우선도라 확인이 필요하면 None."""
    data = data or default_data()
    if my_act.get("kind") != "move" or opp_act.get("kind") != "move":
        # 교체는 기술보다 항상 먼저 처리된다
        return "me" if my_act.get("kind") != "move" else "opp"
    pm = data.moves.get(to_id(my_act.get("move")), {}).get("priority", 0)
    po = data.moves.get(to_id(opp_act.get("move")), {}).get("priority", 0)
    if pm == po:
        return None
    return "me" if pm > po else "opp"


def preview_turn(game: dict, party: dict, turn: dict, state: dict, data: Optional[ChampionsData] = None,
                 field_start: Optional[dict] = None, vol_start: Optional[dict] = None, items_start: Optional[dict] = None):
    """입력 중인 턴의 자동 처리 결과 (화면 미리보기·기본값용). state는 턴 시작 시점 current_state."""
    from manual.field import Ctx, process_turn
    data = data or default_data()
    by_name = {s["species"]: s for s in party["sets"] if s.get("species")}
    items = items_start or state["items"]
    ctx = Ctx(data, by_name, items)
    before = {"my_active": state["my_active"], "opp_active": state["opp_active"], "my_hp": state["my_hp"],
              "my_max": state["my_max"], "opp_hp": state["opp_hp"]}
    return process_turn(ctx, field_start or state["field"], vol_start or state["vol"], items, turn, before)


def entry_loss(party: dict, items: dict, field: dict, side: str, mon: str, max_hp: int = 100,
               data: Optional[ChampionsData] = None) -> int:
    """mon이 지금 field 상태에서 나오면 설치기술로 잃는 HP (내 쪽: 실수치, 상대 쪽: %)."""
    from manual.field import Ctx, hazard_hp, hazard_loss
    data = data or default_data()
    by_name = {s["species"]: s for s in party["sets"] if s.get("species")}
    loss, _ = hazard_loss(Ctx(data, by_name, items), field, side, mon)
    return hazard_hp(loss, side, max_hp) if loss else 0


def current_state(game: dict, party: dict, data: Optional[ChampionsData] = None) -> dict:
    """지금까지의 기록으로 현재 활성 포켓몬·HP·상태를 계산한다 (턴 기록 화면 상단 카드용)."""
    data = data or default_data()
    by_name = {s["species"]: s for s in party["sets"] if s.get("species")}
    max_hp = {n: set_stats(s, data)["hp"] for n, s in by_name.items()}
    st = {"my_active": game["picks"][0], "opp_active": game.get("opp_lead"),
          "my_hp": {n: max_hp[n] for n in game["picks"]}, "my_max": max_hp, "opp_hp": {},
          "my_status": {}, "opp_status": {}, "my_fainted": set(), "opp_fainted": set(),
          "opp_seen": [game.get("opp_lead")] if game.get("opp_lead") else [], "opp_moves": {},
          "my_mega": None, "opp_mega": None, "weather": None,
          "my_boosts": {}, "opp_boosts": {}}   # 포켓몬별 현재 랭크 (교체·기절하면 초기화, 바톤터치는 넘겨줌)
    # 필드·지속 효과·도구 (자동 처리 규칙: manual/field.py)
    from manual.field import Ctx, initial_state, process_turn
    items0 = {"my": {n: (by_name[n].get("item") or None) for n in game["picks"] if n in by_name}, "opp": {}}
    ctx = Ctx(data, by_name, items0)
    res0 = initial_state(game, ctx)
    field, vol, items = res0.field, res0.vol, res0.items
    st["turn_start"] = {}                     # {턴: (필드, 지속 효과, 도구)} 턴 시작 시점 — 평가에 쓴다
    st["sleep"] = {"my": {}, "opp": {}}       # 잠든 턴 수
    st["my_last_move"] = {}
    for t in game.get("turns", []):
        fs = t.get("field_start") or field     # 사용자가 필드 바에서 고친 턴 시작 상태가 있으면 그것
        vs = t.get("vol_start") or vol
        its = {"my": {**items["my"], **((t.get("items_start") or {}).get("my") or {})},
               "opp": {**items["opp"], **((t.get("items_start") or {}).get("opp") or {})}}
        st["turn_start"][t["turn"]] = (fs, vs, its)
        before = {"my_active": st["my_active"], "opp_active": st["opp_active"], "my_hp": dict(st["my_hp"]),
                  "my_max": max_hp, "opp_hp": dict(st["opp_hp"])}
        res = process_turn(ctx, fs, vs, its, t, before)
        field, vol, items = res.field, res.vol, res.items
        ma = t.get("my") or {}
        if ma.get("kind") == "move" and ma.get("move"):
            st["my_last_move"][st["my_active"]] = ma["move"]      # 구애 계열 고정 기술 (교체하면 초기화)
        for who, side_act in (("my", t.get("my") or {}), ("opp", t.get("opp") or {})):
            if side_act.get("kind") == "switch" and side_act.get("target"):
                if who == "my":
                    st["my_last_move"].pop(st["my_active"], None)
                st[f"{who}_boosts"].pop(st[f"{who}_active"], None)
                st[f"{who}_active"] = side_act["target"]
                if who == "opp" and side_act["target"] not in st["opp_seen"]:
                    st["opp_seen"].append(side_act["target"])
            if side_act.get("kind") == "move" and side_act.get("mega"):
                st[f"{who}_mega"] = st[f"{who}_active"]
            if who == "opp" and side_act.get("kind") == "move" and side_act.get("move"):
                st["opp_moves"].setdefault(st["opp_active"], [])
                if side_act["move"] not in st["opp_moves"][st["opp_active"]]:
                    st["opp_moves"][st["opp_active"]].append(side_act["move"])
        for who in ("my", "opp"):
            side_act = t.get(who) or {}
            if side_act.get("kind") == "move" and side_act.get("pivot"):
                out = st[f"{who}_active"]
                passed = st[f"{who}_boosts"].pop(out, {})
                if to_id(side_act.get("move")) == "batonpass" and passed:
                    st[f"{who}_boosts"][side_act["pivot"]] = dict(passed)
                php = t.get(f"{who}_pivot_hp")
                if php is not None:
                    st[f"{who}_hp"][out] = int(php)
                    if int(php) == 0:
                        st[f"{who}_fainted"].add(out)
                st["my_last_move"].pop(out, None) if who == "my" else None
                st[f"{who}_active"] = side_act["pivot"]
                if who == "opp" and side_act["pivot"] not in st["opp_seen"]:
                    st["opp_seen"].append(side_act["pivot"])
        for who in ("my", "opp"):
            if t.get(f"{who}_dragged"):
                out = st[f"{who}_active"]
                st[f"{who}_boosts"].pop(out, None)
                dhp = t.get(f"{who}_dragged_hp")
                if dhp is not None:
                    st[f"{who}_hp"][out] = int(dhp)
                    if int(dhp) == 0:
                        st[f"{who}_fainted"].add(out)
                st["my_last_move"].pop(out, None) if who == "my" else None
                st[f"{who}_active"] = t[f"{who}_dragged"]
                if who == "opp" and t["opp_dragged"] not in st["opp_seen"]:
                    st["opp_seen"].append(t["opp_dragged"])
        if t.get("weather") is not None:
            st["weather"] = t["weather"] or None
        a, o = st["my_active"], st["opp_active"]
        for who, mon in (("my", a), ("opp", o)):
            if t.get(f"{who}_boosts") is not None:
                st[f"{who}_boosts"][mon] = {k: int(v) for k, v in t[f"{who}_boosts"].items() if int(v)}
            if t.get(f"{who}_faint"):
                st[f"{who}_boosts"].pop(mon, None)
        if t.get("my_faint"):
            st["my_hp"][a] = 0
            st["my_fainted"].add(a)
        elif t.get("my_hp") is not None:
            st["my_hp"][a] = int(t["my_hp"])
        if t.get("opp_faint"):
            st["opp_hp"][o] = 0
            st["opp_fainted"].add(o)
        elif t.get("opp_hp") is not None:
            st["opp_hp"][o] = int(t["opp_hp"])
        st["my_status"][a] = t.get("my_status")
        st["opp_status"][o] = t.get("opp_status")
        # 상대 도구 확정: 드러난 도구, 메가스톤
        if t.get("opp_item"):
            items["opp"][o] = t["opp_item"]
        oa = t.get("opp") or {}
        if oa.get("mega"):
            form = oa.get("mega_form") or next((k for k, v in data.species.items() if v.get("isMega")
                                                 and to_id(v.get("baseSpecies")) == to_id(o)), None)
            req = (data.species.get(to_id(form)) or {}).get("requiredItem") if form else None
            if req:
                items["opp"][st["opp_active"]] = req
        for who, mon in (("my", a), ("opp", o)):
            if st[f"{who}_status"].get(mon) == "slp":
                st["sleep"][who][mon] = st["sleep"][who].get(mon, 0) + 1
            else:
                st["sleep"][who].pop(mon, None)
        # 기절 뒤 나왔다가 설치기술로 바로 기절한 포켓몬
        for who in ("my", "opp"):
            for m in t.get(f"{who}_hazard_ko") or []:
                st[f"{who}_hp"][m] = 0
                st[f"{who}_fainted"].add(m)
                st[f"{who}_boosts"].pop(m, None)
                if who == "opp" and m not in st["opp_seen"]:
                    st["opp_seen"].append(m)
        # 기절 뒤 나온 포켓몬: 설치기술 피해를 자동으로 뺀다 (턴 중 등장은 사용자가 턴 후 HP를 입력)
        st.setdefault("entry_hp", {})
        for e in res.entry:
            if e["phase"] != "faint" or e["mon"] != t.get(f"{e['side']}_next"):
                continue
            if e["side"] == "my":
                mx = max_hp.get(e["mon"], 1)
                st["my_hp"][e["mon"]] = max(1, st["my_hp"].get(e["mon"], mx) - int(mx * e["frac"]))
            else:
                st["opp_hp"][e["mon"]] = max(1, st["opp_hp"].get(e["mon"], 100) - round(100 * e["frac"]))
            st["entry_hp"].setdefault(t["turn"], {})[(e["side"], e["mon"])] = st[f"{e['side']}_hp"][e["mon"]]
        if t.get("my_next"):
            st["my_active"] = t["my_next"]
        if t.get("opp_next"):
            st["opp_active"] = t["opp_next"]
            if t["opp_next"] not in st["opp_seen"]:
                st["opp_seen"].append(t["opp_next"])
    st["field"], st["vol"], st["items"] = field, vol, items
    st["my_left"] = sum(1 for n in game["picks"] if n not in st["my_fainted"])
    st["opp_left"] = 3 - len(st["opp_fainted"])
    return st
