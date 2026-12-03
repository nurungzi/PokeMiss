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


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print(f"통과: {t.__name__}")
    print(f"전체 {len(tests)}개 테스트 통과")
