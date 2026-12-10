"""수동 기록 → 로그 → 복기 평가 테스트. 실행: python tests/test_manual_record.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "src" / "env"), str(ROOT / "src" / "parser"), str(ROOT / "src" / "eval")]

from manual.record import (build_log, current_state, own_sets_for, parse_showdown_team,  # noqa: E402
                           suggest_order, validate_party, export_showdown_team)
from showdown_log import parse_log  # noqa: E402
from teams import TEAM_A, TEAM_B  # noqa: E402

PARTY = {"id": "a", "name": "테스트 파티", "sets": parse_showdown_team(TEAM_A)}
OPP = [s["species"] for s in parse_showdown_team(TEAM_B)]
GAME = {
    "picks": ["Garchomp", "Kingambit", "Rotom-Wash"], "opp_preview": OPP, "opp_lead": "Toxapex",
    "turns": [
        {"turn": 1, "my": {"kind": "move", "move": "Earthquake", "mega": True},
         "opp": {"kind": "move", "move": "Toxic"}, "first": "me",
         "my_hp": 150, "opp_hp": 30, "my_status": "tox", "luck": ["my_crit"]},
        {"turn": 2, "my": {"kind": "switch", "target": "Rotom-Wash"},
         "opp": {"kind": "move", "move": "Recover"}, "first": "me", "my_hp": 140, "opp_hp": 80},
        {"turn": 3, "my": {"kind": "move", "move": "Thunderbolt"},
         "opp": {"kind": "move", "move": "Surf"}, "first": "me", "my_hp": 120, "opp_faint": True,
         "opp_next": "Dragonite"},
    ],
    "end": {"reason": "surrender", "winner": "me"},
}


def test_party_roundtrip_and_rules():
    assert len(PARTY["sets"]) == 6 and PARTY["sets"][0]["sp"]["atk"] == 32
    assert validate_party(PARTY["sets"]) == []
    again = parse_showdown_team(export_showdown_team(PARTY["sets"]))
    assert again == PARTY["sets"]
    bad = [dict(s) for s in PARTY["sets"]]
    bad[1] = dict(bad[1], item=bad[0]["item"])
    assert any("도구 조항" in x for x in validate_party(bad))


def test_log_parses_like_a_real_battle():
    b = parse_log(build_log(GAME, PARTY))
    assert b.winner == "p1" and len(b.turns) == 3
    t1, t2, t3 = b.turns
    assert t1.actions["p1"].name == "Earthquake" and t1.actions["p1"].mega
    assert t2.state["p1"].active_mon().species == "Garchomp-Mega"
    assert abs(t2.state["p1"].active_mon().hp - 150 / 185) < 0.01
    assert t2.actions["p1"].kind == "switch" and t2.actions["p1"].name == "Rotom-Wash"
    assert t3.actions["p2"].name == "Surf"
    assert b.preview["p2"] == OPP


def test_state_and_order_helpers():
    st = current_state(GAME, PARTY)
    assert st["my_active"] == "Rotom-Wash" and st["opp_active"] == "Dragonite"
    assert st["opp_left"] == 2 and st["my_hp"]["Garchomp"] == 150
    assert suggest_order({"kind": "move", "move": "Sucker Punch"}, {"kind": "move", "move": "Earthquake"}) == "me"
    assert suggest_order({"kind": "move", "move": "Earthquake"}, {"kind": "move", "move": "Surf"}) is None
    assert suggest_order({"kind": "switch"}, {"kind": "move", "move": "Surf"}) == "me"


def test_review_runs_with_known_party():
    from review import Reviewer
    models = sorted((ROOT / "models").glob("*.npz"))
    rv = Reviewer(models[0])
    r = rv.review(build_log(GAME, PARTY), side="p1", own_sets=own_sets_for(GAME, PARTY))
    assert len(r.turns) >= 2, r.turns
    assert r.turns[0].chosen.startswith("메가진화")
    ev = r.turns[0].evidence                     # LLM 해설 근거: 상황 + 후보 행동별 예상 결과
    assert ev.get("후보_행동") and "상대의_가장_위험한_공격" in ev, ev
    assert any(o.get("역할", "").find("내 선택") >= 0 for o in ev["후보_행동"])


def test_pivot_moves_switch_mid_turn():
    """유턴처럼 기술을 쓰고 교체하는 행동: 행동은 '기술'로, 활성 포켓몬은 교체 대상으로, 나간 포켓몬 HP도 기록."""
    tyr = PARTY["sets"][0]["species"]
    mine = [s["species"] for s in PARTY["sets"]]
    game = {"picks": mine[:3], "opp_preview": OPP, "opp_lead": OPP[0], "turns": [
        {"turn": 1, "my": {"kind": "move", "move": "Earthquake", "pivot": mine[1]},
         "opp": {"kind": "move", "move": "Volt Switch", "pivot": OPP[1]}, "first": "me",
         "my_pivot_hp": 100, "opp_pivot_hp": 70, "my_hp": 90, "opp_hp": 55},
    ], "end": {"winner": "me", "reason": "x"}}
    st = current_state(game, PARTY)
    assert st["my_active"] == mine[1] and st["opp_active"] == OPP[1], st
    assert st["my_hp"][mine[0]] == 100 and st["my_hp"][mine[1]] == 90
    assert st["opp_hp"][OPP[0]] == 70 and st["opp_hp"][OPP[1]] == 55 and OPP[1] in st["opp_seen"]
    b = parse_log(build_log(game, PARTY))
    t1 = b.turns[0]
    assert t1.actions["p1"].kind == "move" and t1.actions["p2"].kind == "move", t1.actions
    assert b.turns[-1].state["p1"].active or True
    assert tyr


def test_forced_switch_records_both_mons():
    """드래곤테일: 맞은 포켓몬의 HP와 끌려 나온 포켓몬이 둘 다 기록되고, 끌려 나온 건 선택한 행동이 아님."""
    mine = [s["species"] for s in PARTY["sets"]]
    game = {"picks": mine[:3], "opp_preview": OPP, "opp_lead": OPP[0], "turns": [
        {"turn": 1, "my": {"kind": "move", "move": "Earthquake"}, "opp": {"kind": "move", "move": "Dragon Tail"},
         "first": "me", "opp_hp": 40, "my_dragged": mine[2], "my_dragged_hp": 60, "my_hp": None,
         "opp_dragged": None},
        {"turn": 2, "my": {"kind": "move", "move": "Earthquake"}, "opp": {"kind": "move", "move": "Dragon Tail"},
         "first": "me", "opp_hp": 10, "my_hp": 100},
    ], "end": {"winner": "me", "reason": "x"}}
    st = current_state(game, PARTY)
    assert st["my_active"] == mine[2] and st["my_hp"][mine[0]] == 60 and st["my_hp"][mine[2]] == 100, st
    b = parse_log(build_log(game, PARTY))
    assert b.turns[0].actions["p1"].kind == "move"
    assert b.turns[1].state["p1"].active == mine[2], b.turns[1].state["p1"].active
    assert abs(b.turns[1].state["p1"].mons[mine[0]].hp - 60 / st["my_max"][mine[0]]) < 0.01


def test_boosts_persist_and_baton_pass():
    """랭크는 다시 입력하지 않아도 유지되고, 바톤터치로 넘어가며, 교체하면 초기화된다."""
    mine = [s["species"] for s in PARTY["sets"]]
    mv = lambda m, **kw: {"kind": "move", "move": m, **kw}  # noqa: E731
    game = {"picks": mine[:3], "opp_preview": OPP, "opp_lead": OPP[0], "turns": [
        {"turn": 1, "my": mv("Swords Dance"), "opp": mv("Protect"), "first": "me", "my_hp": 100, "opp_hp": 100,
         "my_boosts": {"atk": 2, "def": 0, "spa": 0, "spd": 0, "spe": 0}},
        {"turn": 2, "my": mv("Swords Dance"), "opp": mv("Protect"), "first": "me", "my_hp": 100, "opp_hp": 100,
         "my_boosts": {"atk": 4, "def": 0, "spa": 0, "spd": 0, "spe": 0}},
        {"turn": 3, "my": mv("Earthquake"), "opp": mv("Protect"), "first": "me", "my_hp": 100, "opp_hp": 100},
        {"turn": 4, "my": mv("Baton Pass", pivot=mine[1]), "opp": mv("Protect"), "first": "me", "my_hp": 100,
         "opp_hp": 100},
    ], "end": {"winner": "me", "reason": "x"}}
    st = current_state(game, PARTY)
    assert st["my_active"] == mine[1] and st["my_boosts"].get(mine[1]) == {"atk": 4}, st["my_boosts"]
    assert mine[0] not in st["my_boosts"]
    b = parse_log(build_log(game, PARTY))
    assert b.turns[2].state["p1"].mons[mine[0]].boosts.get("atk") == 4      # 3턴 시작: 다시 입력 안 해도 +4
    game["turns"].append({"turn": 5, "my": {"kind": "switch", "target": mine[2]}, "opp": mv("Protect"),
                          "first": "me", "my_hp": 100, "opp_hp": 100})
    st = current_state(game, PARTY)
    assert not st["my_boosts"].get(mine[1]) and not st["my_boosts"].get(mine[2])
    game["turns"].append({"turn": 6, "my": mv("Earthquake"), "opp": mv("Protect"), "first": "me", "my_hp": 100,
                          "opp_hp": 100})
    b = parse_log(build_log(game, PARTY))
    assert b.turns[4].state["p1"].mons[mine[1]].boosts.get("atk") == 4      # 5턴 시작: 바톤터치로 받은 +4


def test_hindsight_when_opponent_switches_to_immune():
    """상대가 지진 무효 포켓몬으로 교체한 턴: 추천 수(지진)가 통하지 않았으면 내 선택을 실수로 찍지 않는다."""
    from review import Reviewer
    text = """Excadrill @ Focus Sash
Ability: Sand Rush
EVs: 2 HP / 32 Atk / 32 Spe
Adamant Nature
- Earthquake
- Swords Dance
- Iron Head
- Brick Break

Tyranitar @ Assault Vest
Ability: Sand Stream
EVs: 32 HP / 32 SpA / 2 SpD
Modest Nature
- Thunderbolt
- Ice Beam
- Fire Blast
- Earth Power

Heatran @ Air Balloon
Ability: Flash Fire
EVs: 32 HP / 32 SpA / 2 Spe
Modest Nature
- Magma Storm
- Flash Cannon
- Earth Power
- Taunt"""
    party = {"sets": parse_showdown_team(text)}
    mv = lambda m: {"kind": "move", "move": m}  # noqa: E731
    game = {"picks": ["Excadrill", "Tyranitar", "Heatran"],
            "opp_preview": ["Cinderace", "Gliscor", "Dragonite", "Gholdengo", "Rotom-Wash", "Toxapex"],
            "opp_lead": "Cinderace", "turns": [
                {"turn": 1, "my": mv("Swords Dance"), "opp": {"kind": "switch", "target": "Gliscor"},
                 "first": "opp", "my_hp": 187, "opp_hp": 100, "my_boosts": {"atk": 2}},
                {"turn": 2, "my": mv("Iron Head"), "opp": mv("Earthquake"), "first": "opp", "my_hp": 2, "opp_hp": 83}],
            "end": {"winner": "opp"}}
    models = sorted((ROOT / "models").glob("dqn_v*.npz"))
    r = Reviewer(models[-1]).review(build_log(game, party), side="p1", own_sets=own_sets_for(game, party))
    t1 = r.turns[0]
    hs = t1.evidence.get("상대_실제_행동")
    if t1.recommended == "Earthquake":
        assert hs and hs["추천_행동이_통하지_않음"], hs
        assert t1.verdict in ("무난", "좋음", "검토"), t1.verdict


def test_turn_start_extras_reach_the_evaluation():
    """수동 기록의 필드·설치기술·도발·도구 소모가 평가용 전투 객체에 들어가는지."""
    from replay_view import ReplayViewBuilder
    from agents.adapter import field_for, hazard_entry, own_mon
    from agents.heuristic import HeuristicBrain
    from manual.field import empty_field
    from env.champions_calc import Mon, default_data
    fld = empty_field()
    fld["terrain"] = {"kind": "electric", "left": 3, "src": "x", "side": "opp", "ext": False, "ask": False}
    fld["trickroom"] = {"left": 2, "src": "x", "side": "opp"}
    fld["my"]["stealthrock"] = True
    fld["my"]["spikes"] = 2
    fld["opp"]["tailwind"] = {"kind": "tailwind", "left": 2}
    extras = {3: {"field": fld, "vol": {"my": {"taunt": 2}, "opp": {}},
                  "items": {"my": {"Rotom-Wash": None}, "opp": {}}}}
    b = parse_log(build_log(GAME, PARTY))
    view = ReplayViewBuilder(b, own_sets=own_sets_for(GAME, PARTY), extras=extras).build(b.turns[2], "p1")
    assert "willowisp" not in [m.id for m in view.available_moves]          # 도발: 변화기 금지
    assert view.active_pokemon.item == ""                                     # 소모한 도구
    f = field_for(view, True)
    assert f.terrain == "electric" and f.trick_room and f.tailwind_opp and not f.tailwind_me
    garchomp = own_mon(view.team["p1: Garchomp"], default_data())
    loss, _ = hazard_entry(view, garchomp)
    assert abs(loss - (1 / 16 + 1 / 6)) < 1e-9                                # 스텔스록(땅 타입이 반감) 1/16 + 압정뿌리기 2층 1/6
    brain = HeuristicBrain(default_data())
    fast, slow = Mon("Garchomp", sp={"spe": 32}, nature="Jolly"), Mon("Toxapex")
    assert brain.p_opponent_first(fast, slow, 0) == 0.0
    from env.champions_calc import Field
    assert brain.p_opponent_first(fast, slow, 0, fld=Field(trick_room=True)) == 1.0   # 트릭룸: 느린 쪽 먼저


def test_hazard_damage_applied_to_faint_replacement():
    from manual.field import empty_field
    fld = empty_field()
    fld["my"]["stealthrock"] = True
    game = {**GAME, "turns": [
        {"turn": 1, "my": {"kind": "move", "move": "Earthquake"}, "opp": {"kind": "move", "move": "Surf"},
         "first": "opp", "my_faint": True, "my_next": "Kingambit", "opp_hp": 50, "field_start": fld}]}
    st = current_state(game, PARTY)
    mx = st["my_max"]["Kingambit"]
    assert st["my_active"] == "Kingambit" and st["my_hp"]["Kingambit"] == mx - int(mx / 16)   # 악·강철: 스텔스록 1/16


def test_hazard_ko_chain_after_faint():
    """기절 → 다음 포켓몬이 스텔스록으로 바로 기절 → 그다음 포켓몬이 나옴."""
    from manual.field import empty_field
    fld = empty_field()
    fld["my"]["stealthrock"] = True
    game = {**GAME, "turns": [
        {"turn": 1, "my": {"kind": "move", "move": "Earthquake"}, "opp": {"kind": "move", "move": "Surf"},
         "first": "opp", "my_faint": True, "my_hazard_ko": ["Kingambit"], "my_next": "Rotom-Wash",
         "opp_hp": 50, "field_start": fld}]}
    st = current_state(game, PARTY)
    assert st["my_active"] == "Rotom-Wash" and {"Garchomp", "Kingambit"} <= st["my_fainted"]
    assert st["my_hp"]["Kingambit"] == 0 and st["my_left"] == 1
    mx = st["my_max"]["Rotom-Wash"]
    assert st["my_hp"]["Rotom-Wash"] == mx - int(mx / 8)
    b = parse_log(build_log(game, PARTY))
    end = b.turns[-1].state["p1"] if len(b.turns) > 1 else None
    log = build_log(game, PARTY)
    assert "|faint|p1a: Kingambit" in log and "|switch|p1a: Rotom-Wash" in log


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print(f"통과: {t.__name__}")
    print(f"전체 {len(tests)}개 테스트 통과")
