"""턴 기록 자동 처리 규칙 테스트 (manual/field.py). 실행: python tests/test_field.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "src" / "env")]

from env.champions_calc import default_data  # noqa: E402
from manual.field import Ctx, answer_expiry, empty_field, empty_vol, initial_state, process_turn  # noqa: E402

DATA = default_data()


def mk_sets(**mons):
    """{이름: (도구, 특성)} → 세트."""
    return {n: {"species": n, "item": it, "ability": ab, "moves": [], "nature": "Hardy", "sp": {}}
            for n, (it, ab) in mons.items()}


def run(turn, sets, my="Tyranitar", opp="Garchomp", field=None, vol=None, items=None, my_hp=100, my_max=100):
    items = items or {"my": {n: s["item"] for n, s in sets.items()}, "opp": {}}
    ctx = Ctx(DATA, sets, items)
    before = {"my_active": my, "opp_active": opp, "my_hp": {my: my_hp}, "my_max": {my: my_max}}
    return process_turn(ctx, field or empty_field(), vol or empty_vol(), items, turn, before)


def mv(m, **k):
    return {"kind": "move", "move": m, **k}


SETS = mk_sets(Tyranitar=("Smooth Rock", "Sand Stream"), Heatran=("Air Balloon", "Flash Fire"),
               Excadrill=("Focus Sash", "Sand Rush"), Metagross=("Weakness Policy", "Clear Body"),
               Corviknight=("Light Clay", "Mirror Armor"), Kingambit=("Black Glasses", "Defiant"),
               Gengar=("Flame Orb", "Cursed Body"))


def test_weather_from_my_ability_with_rock_is_8_turns():
    res = initial_state({"picks": ["Tyranitar"], "opp_lead": "Garchomp"}, Ctx(DATA, SETS, {"my": {"Tyranitar": "Smooth Rock"}, "opp": {}}))
    assert res.field["weather"]["kind"] == "sand" and res.field["weather"]["left"] == 8


def test_opponent_weather_asks_after_5_turns_then_extends():
    f = empty_field()
    r = run({"turn": 1, "my": mv("Ice Beam"), "opp": mv("Rain Dance"), "first": "opp"}, SETS)
    f = r.field
    assert f["weather"]["kind"] == "rain" and f["weather"]["left"] == 4 and f["weather"]["side"] == "opp"
    for n in range(4):
        f = run({"turn": n + 2, "my": mv("Ice Beam"), "opp": mv("Earthquake"), "first": "me"}, SETS, field=f).field
    assert f["weather"]["ask"] is True                    # 5턴이 지나면 물어본다
    kept = answer_expiry(f, "weather", None, kept=True)
    assert kept["weather"]["left"] == 3 and not kept["weather"]["ask"]
    assert answer_expiry(f, "weather", None, kept=False)["weather"] is None


def test_hazards_set_spin_defog_and_toxic_spikes_absorb():
    f = run({"my": mv("Ice Beam"), "opp": mv("Spikes"), "first": "me"}, SETS).field
    f = run({"my": mv("Ice Beam"), "opp": mv("Spikes"), "first": "me"}, SETS, field=f).field
    assert f["my"]["spikes"] == 2
    f = run({"my": mv("Ice Beam"), "opp": mv("Stealth Rock"), "first": "me"}, SETS, field=f).field
    f["my"]["toxicspikes"] = 1
    f2 = run({"my": mv("Rapid Spin"), "opp": mv("Earthquake"), "first": "me"}, SETS, field=f).field
    assert f2["my"]["spikes"] == 0 and not f2["my"]["stealthrock"]
    # 고스트에게는 고속스핀이 안 맞아서 제거 안 됨
    f3 = run({"my": mv("Rapid Spin"), "opp": mv("Shadow Ball"), "first": "me"}, SETS, opp="Gengar", field=f).field
    assert f3["my"]["spikes"] == 2
    f["opp"]["reflect"] = {"left": 3, "side": "opp"}
    f4 = run({"my": mv("Defog"), "opp": mv("Earthquake"), "first": "me"}, SETS, field=f).field
    assert f4["my"]["spikes"] == 0 and f4["opp"]["reflect"] is None
    # 독 타입(땅에 있음)이 나오면 독압정 흡수
    g = empty_field()
    g["opp"]["toxicspikes"] = 2
    g = run({"my": mv("Ice Beam"), "opp": {"kind": "switch", "target": "Toxapex"}, "first": "opp"}, SETS, field=g).field
    assert g["opp"]["toxicspikes"] == 0


def test_screens_light_clay_brick_break_and_aurora_needs_snow():
    f = run({"my": {"kind": "switch", "target": "Corviknight"}, "opp": mv("Earthquake"), "first": "me"}, SETS).field
    f = run({"my": mv("Reflect"), "opp": mv("Earthquake"), "first": "me"}, SETS, my="Corviknight", field=f).field
    assert f["my"]["reflect"]["left"] == 7                 # 빛의점토 8턴 (이번 턴 끝에 1 감소)
    f = run({"my": mv("Ice Beam"), "opp": mv("Brick Break"), "first": "me"}, SETS, field=f).field
    assert f["my"]["reflect"] is None
    g = run({"my": mv("Aurora Veil"), "opp": mv("Earthquake"), "first": "me"}, SETS).field
    assert g["my"]["auroraveil"] is None                   # 설경이 아니면 실패


def test_trick_room_toggle_and_tailwind_4_turns():
    f = run({"my": mv("Trick Room"), "opp": mv("Tailwind"), "first": "me"}, SETS).field
    assert f["trickroom"]["left"] == 4 and f["opp"]["tailwind"]["left"] == 3
    f = run({"my": mv("Trick Room"), "opp": mv("Earthquake"), "first": "me"}, SETS, field=f).field
    assert f["trickroom"] is None


def test_taunt_encore_recharge_charge_lock():
    r = run({"my": mv("Taunt"), "opp": mv("Swords Dance"), "first": "me"}, SETS)
    assert r.vol["opp"]["taunt"] == 2
    r = run({"my": mv("Encore"), "opp": mv("Swords Dance"), "first": "opp"}, SETS)
    assert r.vol["opp"]["encore"] == {"move": "Swords Dance", "left": 2}
    r = run({"my": mv("Hyper Beam"), "opp": mv("Earthquake"), "first": "me"}, SETS)
    assert r.vol["my"]["recharge"] is True
    r2 = run({"my": {"kind": "none"}, "opp": mv("Earthquake"), "first": "opp"}, SETS, vol=r.vol)
    assert not r2.vol["my"].get("recharge")
    r = run({"my": mv("Solar Beam"), "opp": mv("Earthquake"), "first": "me"}, SETS)
    assert r.vol["my"]["charge"] == "Solar Beam"
    r = run({"my": mv("Solar Beam"), "opp": mv("Earthquake"), "first": "me"}, SETS, vol=r.vol)
    assert not r.vol["my"].get("charge")
    r = run({"my": mv("Ice Beam"), "opp": mv("Outrage"), "first": "me"}, SETS)
    assert r.vol["opp"]["lock"] == "Outrage"


def test_substitute_and_leech_seed_lifecycle():
    r = run({"my": mv("Substitute"), "opp": mv("Leech Seed"), "first": "me"}, SETS)
    assert r.vol["my"]["sub"] and not r.vol["my"].get("seed")        # 대타출동이 씨뿌리기를 막음
    r = run({"my": mv("Ice Beam"), "opp": mv("Leech Seed"), "first": "me"}, SETS)
    assert r.vol["my"]["seed"]
    r2 = run({"my": mv("Rapid Spin"), "opp": mv("Earthquake"), "first": "me"}, SETS, vol=r.vol)
    assert not r2.vol["my"].get("seed")
    r3 = run({"my": {"kind": "switch", "target": "Heatran"}, "opp": mv("Earthquake"), "first": "me"}, SETS, vol=r.vol)
    assert not r3.vol["my"].get("seed")
    r4 = run({"my": mv("Ice Beam"), "opp": mv("Leech Seed"), "first": "me"}, SETS, my="Tyranitar", opp="Venusaur")
    r4 = run({"my": mv("Leech Seed"), "opp": mv("Earthquake"), "first": "me"}, SETS, opp="Venusaur")
    assert not r4.vol["opp"].get("seed")                               # 풀 타입은 씨뿌리기 무효


def test_yawn_then_sleep_and_flame_orb():
    r = run({"my": mv("Yawn"), "opp": mv("Earthquake"), "first": "me"}, SETS)
    assert r.vol["opp"]["yawn"] == 1 and not r.status["opp"]
    r = run({"my": mv("Ice Beam"), "opp": mv("Earthquake"), "first": "me"}, SETS, vol=r.vol)
    assert r.status["opp"].get("Garchomp") == "slp"
    r = run({"my": mv("Shadow Ball"), "opp": mv("Earthquake"), "first": "me"}, SETS, my="Gengar")
    assert r.status["my"].get("Gengar") == "brn"


def test_status_moves_and_immunity():
    assert run({"my": mv("Will-O-Wisp"), "opp": mv("Earthquake"), "first": "me"}, SETS).status["opp"]["Garchomp"] == "brn"
    assert not run({"my": mv("Thunder Wave"), "opp": mv("Earthquake"), "first": "me"}, SETS).status["opp"]  # 땅 타입
    assert not run({"my": mv("Toxic"), "opp": mv("Earthquake"), "first": "me"}, SETS, opp="Gholdengo").status["opp"]
    assert not run({"my": mv("Ice Beam"), "opp": mv("Will-O-Wisp"), "first": "me"}, SETS, my="Heatran").status["my"]


def test_boosts_from_moves_and_my_abilities():
    r = run({"my": mv("Draco Meteor"), "opp": mv("Swords Dance"), "first": "me"}, SETS)
    assert r.boosts["my"]["Tyranitar"] == {"spa": -2} and r.boosts["opp"]["Garchomp"] == {"atk": 2}
    r = run({"my": mv("Ice Beam"), "opp": mv("Snarl"), "first": "me"}, SETS, my="Metagross")
    assert r.boosts["my"]["Metagross"] == {"atk": 2, "spa": 2}          # 클리어바디로 특공 하락 무효 (+약점보험 발동)
    r = run({"my": mv("Ice Beam"), "opp": mv("Snarl"), "first": "me"}, SETS, my="Corviknight")
    assert r.boosts["opp"]["Garchomp"] == {"spa": -1}                   # 미러아머 반사
    r = run({"my": mv("Ice Beam"), "opp": mv("Snarl"), "first": "me"}, SETS, my="Kingambit")
    assert r.boosts["my"]["Kingambit"] == {"spa": -1, "atk": 2}         # 오기
    r = run({"my": {"kind": "switch", "target": "Gyarados"}, "opp": mv("Earthquake"), "first": "me"},
            {**SETS, **mk_sets(Gyarados=("Leftovers", "Intimidate"))})
    assert r.boosts["opp"]["Garchomp"] == {"atk": -1}                   # 위협


def test_item_consumption_sash_balloon_weakness_policy():
    r = run({"my": mv("Earthquake"), "opp": mv("Earthquake"), "first": "opp", "my_hp": 1}, SETS,
            my="Excadrill", my_hp=100, my_max=100)
    assert r.items["my"]["Excadrill"] is None                           # 기합의띠
    r = run({"my": mv("Magma Storm"), "opp": mv("Earthquake"), "first": "opp", "my_hp": 100}, SETS, my="Heatran")
    assert r.items["my"]["Heatran"] == "Air Balloon"                    # 지면 기술은 풍선에 안 맞음
    r = run({"my": mv("Magma Storm"), "opp": mv("Dragon Claw"), "first": "opp", "my_hp": 100}, SETS, my="Heatran")
    assert r.items["my"]["Heatran"] is None                             # 풍선 터짐
    r = run({"my": mv("Meteor Mash"), "opp": mv("Earthquake"), "first": "opp", "my_hp": 60}, SETS, my="Metagross")
    assert r.items["my"]["Metagross"] is None and r.boosts["my"]["Metagross"] == {"atk": 2, "spa": 2}


def test_miss_skips_effects():
    r = run({"my": mv("Will-O-Wisp"), "opp": mv("Earthquake"), "first": "me", "luck": ["my_miss"]}, SETS)
    assert not r.status["opp"]


def test_hazard_damage_on_entry():
    f = empty_field()
    f["my"]["stealthrock"] = True
    f["my"]["spikes"] = 1
    f["opp"]["stealthrock"] = True
    sets = mk_sets(Tyranitar=("Smooth Rock", "Sand Stream"), Corviknight=("Leftovers", "Pressure"),
                   Excadrill=("Heavy-Duty Boots", "Sand Rush"))
    # 내 교체: 아머까오(비행·강철) → 스텔스록 1/8(약점×반감), 압정 무시 / 상대 교체: 리자몽(불꽃·비행) → 1/2
    r = run({"turn": 1, "my": {"kind": "switch", "target": "Corviknight"},
             "opp": {"kind": "switch", "target": "Charizard"}}, sets, field=f)
    got = {(e["side"], e["mon"]): e["frac"] for e in r.entry}
    assert abs(got[("my", "Corviknight")] - 1 / 8) < 1e-9 and abs(got[("opp", "Charizard")] - 0.5) < 1e-9
    # 통굽부츠는 피해 없음, 부유 확정(로토무)은 압정 무시
    r = run({"turn": 1, "my": {"kind": "switch", "target": "Excadrill"}, "opp": {"kind": "switch", "target": "Rotom-Wash"}},
            sets, field=f)
    got = {(e["side"], e["mon"]): e["frac"] for e in r.entry}
    assert ("my", "Excadrill") not in got and abs(got[("opp", "Rotom-Wash")] - 1 / 8) < 1e-9
    # 기절 뒤 나온 포켓몬도 기록 (phase=faint)
    r = run({"turn": 1, "my": mv("Earthquake"), "opp": mv("Close Combat"), "first": "opp", "my_faint": True,
             "my_next": "Corviknight"}, sets, field=f)
    assert [(e["mon"], e["phase"]) for e in r.entry] == [("Corviknight", "faint")]


def test_hazard_ko_on_entry_skips_abilities():
    f = empty_field()
    f["my"]["stealthrock"] = True
    sets = mk_sets(Tyranitar=("Smooth Rock", "Sand Stream"), Incineroar=("Sitrus Berry", "Intimidate"))
    items = {"my": {n: x["item"] for n, x in sets.items()}, "opp": {}}
    ctx = Ctx(DATA, sets, items)
    before = {"my_active": "Tyranitar", "opp_active": "Garchomp", "my_hp": {"Tyranitar": 50, "Incineroar": 10},
              "my_max": {"Tyranitar": 177, "Incineroar": 202}}
    # 불꽃 타입 어흥염(HP 10, 스텔스록 1/4 = 50) → 나오자마자 기절, 위협 발동 안 함
    r = process_turn(ctx, f, empty_vol(), items, {"turn": 1, "my": {"kind": "switch", "target": "Incineroar"},
                                                  "opp": mv("Earthquake"), "my_faint": True}, before)
    assert r.entry[0]["ko"] is True and "Garchomp" not in r.boosts["opp"]
    # 기절 뒤 나왔다가 바로 기절(사용자 입력) → 그다음 포켓몬은 정상 등장
    r = process_turn(ctx, f, empty_vol(), items, {"turn": 1, "my": mv("Crunch"), "opp": mv("Earthquake"),
                                                  "first": "opp", "my_faint": True, "my_hazard_ko": ["Incineroar"],
                                                  "my_next": "Tyranitar"}, {**before, "my_active": "Excadrill"})
    assert [(e["mon"], e["ko"]) for e in r.entry] == [("Incineroar", True), ("Tyranitar", False)]
    assert "Garchomp" not in r.boosts["opp"]


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print(f"통과: {t.__name__}")
    print(f"전체 {len(tests)}개 테스트 통과")
