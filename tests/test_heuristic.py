"""휴리스틱 판단 로직 단위 테스트 (서버 없이 실행).

실행: python tests/test_heuristic.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "src" / "env")]

from agents.heuristic import HeuristicBrain  # noqa: E402
from env.champions_calc import Field, Mon  # noqa: E402

brain = HeuristicBrain()
F = Field()


def best(me, opp, moves, known=()):
    scores = brain.score_moves(me, opp, moves, F, F, list(known), turn=1, opp_alive=3)
    return max(scores, key=scores.get), scores


def test_avoids_immune_move():
    chomp = Mon("Garchomp", sp={"atk": 32, "spe": 32}, nature="Jolly")
    rotom = Mon("Rotom-Wash", sp={"hp": 32, "spa": 32})
    choice, scores = best(chomp, rotom, ["earthquake", "dragonclaw", "rockslide", "swordsdance"])
    assert scores["earthquake"] == 0 or choice != "earthquake", scores


def test_picks_super_effective():
    chomp = Mon("Garchomp", sp={"atk": 32, "spe": 32}, nature="Jolly")
    gambit = Mon("Kingambit", sp={"hp": 32, "atk": 32})
    choice, scores = best(chomp, gambit, ["earthquake", "dragonclaw", "rockslide"])
    assert choice == "earthquake", scores


def test_no_setup_when_threatened():
    gambit = Mon("Kingambit", sp={"hp": 32, "atk": 32}, nature="Adamant")
    chomp = Mon("Garchomp", sp={"atk": 32, "spe": 32}, nature="Jolly")
    choice, scores = best(gambit, chomp, ["kowtowcleave", "suckerpunch", "ironhead", "swordsdance"], ["earthquake"])
    assert choice != "swordsdance", scores


def test_finishes_with_priority():
    # 내가 먼저 맞으면 쓰러지는 상황 + 상대가 공격기만 보여 줌 → 기습으로 마무리
    gambit = Mon("Kingambit", sp={"hp": 32, "atk": 32}, nature="Adamant")
    gambit.hp = 25
    vol = Mon("Volcarona", sp={"spa": 32, "spe": 32}, nature="Timid")
    vol.hp = 20
    choice, scores = best(gambit, vol, ["kowtowcleave", "suckerpunch", "ironhead"], ["fierydance", "bugbuzz"])
    assert choice == "suckerpunch", scores


def test_sucker_punch_risky_vs_status_user():
    # 상대가 변화기 위주면 기습 점수가 크게 깎인다
    gambit = Mon("Kingambit", sp={"hp": 32, "atk": 32}, nature="Adamant")
    umbreon = Mon("Umbreon", sp={"hp": 32, "def": 32})
    s_att = brain.score_moves(gambit, umbreon, ["suckerpunch"], F, F, ["foulplay", "darkpulse"], 1, 3)["suckerpunch"]
    s_sta = brain.score_moves(gambit, umbreon, ["suckerpunch"], F, F, ["wish", "protect", "yawn", "foulplay"], 1, 3)["suckerpunch"]
    assert s_sta < s_att * 0.5, (s_att, s_sta)


def test_ohko_expected_value():
    gambit = Mon("Kingambit", sp={"hp": 32, "atk": 32}, nature="Adamant")
    corv = Mon("Corviknight", sp={"hp": 32, "def": 32})
    dmg, ko = brain.expected_damage(gambit, corv, "guillotine", F)
    assert abs(ko - 0.3) < 1e-9 and dmg > 0


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print(f"통과: {t.__name__}")
    print(f"전체 {len(tests)}개 테스트 통과")
