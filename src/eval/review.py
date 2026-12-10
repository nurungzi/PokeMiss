"""복기 평가: 배틀 로그 한 판 → 턴별 평가, 실수 Top 3, 템플릿 해설.

평가 방식 (리플레이 검증 결과로 정한 '합의 방식')
------------------------------------------------
- 추천 수: 휴리스틱 봇의 선택 (상위 플레이어와 1순위 일치율이 가장 높았음: 57.8%)
- 두 번째 의견: DQN의 선택 (둘이 같은 수를 고르면 고수와 일치율 65.3%로 더 정확했음)
- 실수 판정: 휴리스틱과 DQN이 '둘 다' 내 선택이 아닌 같은 수를 고르고,
            DQN 기준 Q(추천) - Q(내 선택)이 기준값보다 클 때.
            기준값은 상위 플레이어 선택의 10%만 걸리도록 리플레이로 정한 값.
- 교체 관련 판정은 검증 정확도가 낮아(20%) 기준값의 1.5배를 넘을 때만 실수로 표시하고 '신뢰도 낮음'을 붙인다.
- 둘 중 한쪽만 다른 수를 추천하면 '검토해 볼 만한 턴'으로만 표시한다.

사용법:
    python src/eval/review.py <로그 파일·리플레이 JSON> --player <내 닉네임>   (또는 --side p1)
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "src" / "parser"), str(ROOT / "src" / "eval")]

from agents.adapter import field_for, opponent_mon, own_mon  # noqa: E402
from agents.dqn import QNetwork  # noqa: E402
from agents.heuristic import HAZARDS, MODELED_STATUS_EXTRA, HeuristicPlayer  # noqa: E402
from env.champions_calc import to_id  # noqa: E402
from env.state import StateEncoder, bench_slots, move_slots, order_to_action  # noqa: E402
from replay_view import ReplayViewBuilder, chosen_action  # noqa: E402
from showdown_log import parse_log  # noqa: E402

DEFAULT_MODEL = ROOT / "models" / "dqn_v3.npz"
DEFAULT_THRESHOLD = 0.931


@dataclass
class TurnReview:
    turn: int
    my_active: str
    my_hp: float
    opp_active: str
    opp_hp: float
    chosen: str
    recommended: str
    dqn_pick: str
    verdict: str                  # 좋음 / 무난 / 검토 / 실수
    severity: float               # Q(추천) - Q(내 선택), DQN 기준
    confidence: str               # 보통 / 낮음
    reasons: list = field(default_factory=list)
    luck: list = field(default_factory=list)
    severity_label: str = ""      # 결정적인 실수 / 아쉬운 선택 / ""
    mistake_type: str = ""        # 실수 유형 (불리한 상성에서 교체하지 않음 등)
    evidence: dict = field(default_factory=dict)   # 해설 근거 (상황·후보 행동별 예상 결과) — LLM 해설용


@dataclass
class BattleReview:
    player: str
    side: str
    opponent: str
    result: str
    format: str
    turns: list
    top_mistakes: list
    summary: str
    stats: dict

    def to_dict(self):
        return asdict(self)


def _item_name(item) -> Optional[str]:
    if not item:
        return None
    it = _data().items.get(to_id(item))
    return it["name"] if it else str(item)


def _ability_name(ab) -> Optional[str]:
    if not ab:
        return None
    a = _data().abilities.get(to_id(ab))
    return a["name"] if a else str(ab)


def _action_label(view, a: int) -> str:
    if a is None:
        return "-"
    if a >= 8:
        p = bench_slots(view)[a - 8]
        return f"교체 → {_name(view, p.species)}" if p is not None else "교체"
    m = move_slots(view)[a % 4]
    name = _move_name(view, m.id) if m is not None else "?"
    return ("메가진화 + " if a >= 4 else "") + name


_DATA = None


def _data():
    global _DATA
    if _DATA is None:
        from env.champions_calc import default_data
        _DATA = default_data()
    return _DATA


def _name(view, sid: str) -> str:
    sd = _data().species.get(to_id(sid))
    return sd["name"] if sd else sid


def _move_name(view, mid: str) -> str:
    mv = _data().moves.get(to_id(mid))
    return mv["name"] if mv else mid


class Reviewer:
    def __init__(self, model_path: Path | str = DEFAULT_MODEL, threshold: Optional[float] = None):
        self.net = QNetwork.load(model_path)
        self.model_name = Path(model_path).stem
        self.threshold = threshold if threshold is not None else self._load_threshold()
        self.encoder = StateEncoder()
        self.heur = HeuristicPlayer(start_listening=False)
        self.brain = self.heur.brain

    def _load_threshold(self) -> float:
        """리플레이 일치율 결과(replay_agreement*.json, 최신 파일부터)에서 이 모델의 실수 기준값을 찾는다.
        (상위 플레이어 선택의 Q 차이 90번째 백분위수 — 상위 플레이어도 10%만 실수로 찍히는 값)"""
        files = sorted((ROOT / "data" / "results").glob("replay_agreement*.json"),
                       key=lambda f: f.stat().st_mtime, reverse=True)
        for p in files:
            try:
                return float(json.loads(p.read_text(encoding="utf-8"))["mistake_threshold"][self.model_name])
            except Exception:
                continue
        return DEFAULT_THRESHOLD

    def _unmodeled_status(self, view, a: int) -> Optional[str]:
        """내가 고른 기술이 휴리스틱 규칙에 없는 변화기면 그 이름."""
        if a >= 8:
            return None
        m = move_slots(view)[a % 4]
        mv = _data().moves.get(to_id(m.id)) if m is not None else None
        if not mv or mv["category"] != "Status":
            return None
        mid = to_id(m.id)
        modeled = (mv.get("boosts") and mv.get("target") == "self") or mv.get("selfBoost") or mv.get("heal") \
            or mv.get("status") or mid in HAZARDS or mid in MODELED_STATUS_EXTRA \
            or mid in {"roost", "recover", "slackoff", "softboiled", "moonlight", "synthesis", "morningsun",
                       "shoreup", "milkdrink"}
        return None if modeled else mv["name"]

    # ---------------- 해설 근거 (LLM 해설용 구조화 데이터) ----------------
    def _evidence(self, view, chosen: int, best: int, dqn: int, q, mask, threat) -> dict:
        """판정에 쓴 계산을 해설 근거로 정리한다. 숫자는 모두 이 계산에서 나온 것만 쓴다."""
        data = _data()
        me_p, opp_p = view.active_pokemon, view.opponent_active_pokemon
        me = own_mon(me_p, data)
        opp = opponent_mon(opp_p, data)
        f_opp, f_me = field_for(view, True), field_for(view, False)
        known = [to_id(m) for m in (opp_p.moves or {})]
        t_dmg, t_ko, t_move = threat

        def boosts(p):
            return {k: int(v) for k, v in (p.boosts or {}).items() if v}

        def eff_word(e):
            return None if e is None else ("효과 없음" if e == 0 else "효과가 별로" if e < 1 else
                                           "효과가 굉장함" if e > 1 else "보통")

        legal = [i for i in range(len(mask)) if mask[i] > 0]
        best_q = max(float(q[i]) for i in legal)
        top = sorted(legal, key=lambda i: -float(q[i]))[:3]
        cand = []
        for a in [chosen, best] + top:
            if a not in cand:
                cand.append(a)
        options = []
        for a in cand[:4]:
            o = {"행동": _action_label(view, a), "평가값_최선대비": round(float(q[a]) - best_q, 2),
                 "역할": ("내 선택" if a == chosen else "") + (" 추천" if a == best else "")
                 + (" DQN 1순위" if a == dqn else "")}
            try:
                if a < 8:
                    m = move_slots(view)[a % 4]
                    mid = to_id(m.id)
                    mv = data.moves.get(mid, {})
                    att = own_mon(me_p, data, as_mega=a >= 4)
                    o["분류"] = {"Physical": "물리", "Special": "특수", "Status": "변화"}.get(mv.get("category"), "")
                    o["우선도"] = int(mv.get("priority", 0))
                    if mv.get("category") != "Status":
                        dmg, ko = self.brain.expected_damage(att, opp, mid, f_opp)
                        o["예상_데미지_퍼센트"] = round(100 * dmg / max(1, opp.max_hp))
                        o["이번_턴_쓰러뜨릴_확률_퍼센트"] = round(100 * ko)
                        o["상성"] = eff_word(data.effectiveness(mv["type"], opp.types))
                    if a >= 4:
                        o["메가진화"] = True
                else:
                    p = bench_slots(view)[a - 8]
                    inc = own_mon(p, data)
                    dmg2, ko2, mv2 = self.brain.best_threat(opp, inc, known, f_me)
                    o["교체_대상_HP_퍼센트"] = round(100 * p.current_hp_fraction)
                    o["교체해서_받을_예상_데미지_퍼센트"] = round(100 * dmg2 / max(1, inc.max_hp))
                    o["교체해서_쓰러질_확률_퍼센트"] = round(100 * ko2)
                    if mv2:
                        o["교체해서_받을_상대_기술"] = _move_name(view, mv2)
            except Exception:
                pass
            options.append(o)
        bench = [{"포켓몬": _name(view, p.species), "HP_퍼센트": round(100 * p.current_hp_fraction)}
                 for p in bench_slots(view) if p is not None]
        return {
            "내_포켓몬": {"이름": _name(view, me_p.species), "HP_퍼센트": round(100 * me_p.current_hp_fraction),
                       "도구": _item_name(me_p.item), "특성": _ability_name(me_p.ability),
                       "상태이상": str(me_p.status.name).lower() if me_p.status else None, "랭크": boosts(me_p)},
            "상대_포켓몬": {"이름": _name(view, opp_p.species), "HP_퍼센트": round(100 * opp_p.current_hp_fraction),
                        "상태이상": str(opp_p.status.name).lower() if opp_p.status else None, "랭크": boosts(opp_p),
                        "드러난_기술": [_move_name(view, m) for m in known], "드러난_도구": _item_name(opp_p.item)},
            "상대가_먼저_움직일_확률_퍼센트": round(100 * self.brain.p_opponent_first(me, opp, 0, 0, f_me)),
            "상대의_가장_위험한_공격": {"기술": _move_name(view, t_move) if t_move else None,
                                 "나에게_줄_예상_데미지_퍼센트": round(100 * t_dmg / max(1, me.max_hp)),
                                 "나를_쓰러뜨릴_확률_퍼센트": round(100 * t_ko)},
            "내_대기_포켓몬": bench,
            "후보_행동": options,
        }

    def _hindsight(self, view, view_next, chosen: int, best: int) -> Optional[dict]:
        """상대가 교체했을 때: 내 선택과 추천 수가 교체해 들어온 포켓몬에게 실제로 어땠을지."""
        data = _data()
        inc_p = view_next.opponent_active_pokemon
        if inc_p is None or to_id(inc_p.species) == to_id(view.opponent_active_pokemon.species):
            return None
        inc = opponent_mon(inc_p, data)
        inc.hp = inc.max_hp                      # 교체해 들어온 순간 기준
        f_opp = field_for(view, True)

        def effect(a):
            if a >= 8:
                return {"행동": _action_label(view, a), "종류": "교체"}
            m = move_slots(view)[a % 4]
            mid = to_id(m.id)
            mv = data.moves.get(mid, {})
            if mv.get("category") == "Status":
                return {"행동": _action_label(view, a), "종류": "변화",
                        "랭크업": bool(mv.get("boosts") and mv.get("target") == "self" or mv.get("selfBoost"))}
            me = own_mon(view.active_pokemon, data, as_mega=a >= 4)
            dmg, ko = self.brain.expected_damage(me, inc, mid, f_opp)
            e = data.effectiveness(mv["type"], inc.types)
            return {"행동": _action_label(view, a), "종류": "공격", "예상_데미지_퍼센트": round(100 * dmg / max(1, inc.max_hp)),
                    "상성": "효과 없음" if e == 0 or dmg == 0 else ("효과가 별로" if e < 1 else "효과가 굉장함" if e > 1 else "보통")}
        c, b = effect(chosen), effect(best)
        rec_fails = b["종류"] == "공격" and b["예상_데미지_퍼센트"] < 15
        mine_ok = c["종류"] in ("변화", "교체") or (c["종류"] == "공격" and c["예상_데미지_퍼센트"] >= b.get("예상_데미지_퍼센트", 0))
        name = _name(view_next, inc_p.species)
        if rec_fails:
            why = "효과가 없었을" if b["상성"] == "효과 없음" else f"예상 데미지 {b['예상_데미지_퍼센트']}%밖에 안 됐을"
            text = (f"다만 실제로는 상대가 {name}(으)로 교체해서, 추천 수 {b['행동']}은(는) {why} 거예요. "
                    f"판단 시점에는 {b['행동']}이(가) 더 좋아 보였지만, 상대의 교체를 생각하면 "
                    f"{c['행동']}도 충분히 이해되는 선택이었어요.")
        else:
            text = f"실제로는 상대가 {name}(으)로 교체했어요."
        return {"종류": "교체", "교체해_들어온_포켓몬": name, "내_선택의_실제_효과": c, "추천_행동의_실제_효과": b,
                "추천_행동이_통하지_않음": rec_fails, "내_선택이_나쁘지_않음": bool(rec_fails and mine_ok), "설명": text}

    # ---------------- 해설 근거 ----------------
    def _reasons(self, view, chosen: int, best: int, threat) -> list[str]:
        data = _data()
        me_p, opp_p = view.active_pokemon, view.opponent_active_pokemon
        me = own_mon(me_p, data, as_mega=chosen >= 4 or best >= 4)
        opp = opponent_mon(opp_p, data)
        f_opp, f_me = field_for(view, True), field_for(view, False)
        out = []
        t_dmg, t_ko, t_move = threat
        p_first = self.brain.p_opponent_first(me, opp, 0, 0, f_me)

        def move_info(a):
            m = move_slots(view)[a % 4]
            if m is None:
                return None
            mid = to_id(m.id)
            mv = data.moves.get(mid, {})
            dmg, ko = self.brain.expected_damage(me, opp, mid, f_opp)
            eff = data.effectiveness(mv["type"], opp.types) if mv and mv.get("category") != "Status" else None
            return mid, mv, 100 * dmg / max(1, opp.max_hp), ko, eff

        if chosen < 8:
            ci = move_info(chosen)
            if ci:
                mid, mv, pct, ko, eff = ci
                if mv.get("category") == "Status":
                    if mv.get("boosts") or mv.get("selfBoost"):
                        if t_ko >= 0.3:
                            out.append(f"상대 {_name(view, opp.species)}의 {_move_name(view, t_move)}에 "
                                       f"{t_ko:.0%} 확률로 쓰러질 수 있는 상황에서 랭크업을 했어요.")
                    elif mv.get("status") and opp.status:
                        out.append("상대가 이미 상태이상이라 효과가 없는 기술이었어요.")
                elif mv.get("ohko"):
                    out.append(f"{_move_name(view, mid)}은(는) 일격기라 명중률이 {mv.get('accuracy') or 30}%뿐이에요 "
                               f"(기절시킬 확률 {ko:.0%}).")
                elif eff == 0:
                    out.append(f"{_move_name(view, mid)}은(는) 상대에게 효과가 없어요.")
                elif eff is not None and eff < 1:
                    out.append(f"{_move_name(view, mid)}은(는) 효과가 별로인 기술이었어요 (예상 {pct:.0f}%).")
        if best < 8:
            bi = move_info(best)
            if bi:
                mid, mv, pct, ko, eff = bi
                if mv.get("category") != "Status":
                    txt = f"추천 수 {_move_name(view, mid)}은(는) 예상 데미지 {pct:.0f}%"
                    if ko >= 0.5:
                        txt += f", {ko:.0%} 확률로 쓰러뜨릴 수 있었어요"
                    out.append(txt + ".")
                    if mid in {"suckerpunch", "thunderclap"}:
                        out.append(f"단, 상대가 변화기를 쓰면 실패하는 기술이에요 (상대가 공격할 확률 추정 "
                                   f"{self.brain.p_opponent_attacks([to_id(x) for x in (opp_p.moves or {})]):.0%}).")
                    elif mv.get("priority", 0) > 0 and p_first >= 0.5 and ko >= 0.5:
                        out.append("상대가 더 빠를 가능성이 높아 선공기로 마무리하는 게 안전했어요.")
                elif mv.get("boosts") or mv.get("selfBoost"):
                    out.append(f"상대가 나에게 줄 수 있는 데미지가 작아(최대 예상 {100 * t_dmg / max(1, me.max_hp):.0f}%) "
                               f"랭크업하기 좋은 타이밍이었어요.")
        else:
            p = bench_slots(view)[best - 8]
            if p is not None:
                if t_ko >= 0.5 and p_first >= 0.5:
                    out.append(f"상대가 먼저 움직여 {t_ko:.0%} 확률로 {_name(view, me.species)}을(를) 쓰러뜨릴 수 있는 "
                               f"대면이었어요.")
                out.append(f"{_name(view, p.species)}(으)로 교체하는 쪽이 상성상 유리했어요.")
        if chosen >= 8 and best < 8:
            out.append("교체하는 대신 그대로 공격하는 편이 나았다고 평가했어요.")
        return out

    def _mistake_type(self, view, chosen: int, best: int, threat) -> str:
        """실수 유형 분류 (홈·이전 게임 화면의 '자주 나온 실수 유형' 통계에 쓰임)."""
        data = _data()
        t_dmg, t_ko, _ = threat
        if chosen < 8 and best >= 8:
            return "불리한 상성에서 교체하지 않음" if t_ko >= 0.3 else "교체 타이밍 놓침"
        if chosen >= 8 and best < 8:
            return "불필요한 교체"
        if chosen >= 8 and best >= 8:
            return "교체 대상 선택"
        cm, bm = move_slots(view)[chosen % 4], move_slots(view)[best % 4]
        if best >= 4 and chosen < 4 and cm is not None and bm is not None and cm.id == bm.id:
            return "메가진화 미사용"
        cmv = data.moves.get(to_id(cm.id), {}) if cm is not None else {}
        bmv = data.moves.get(to_id(bm.id), {}) if bm is not None else {}
        opp = view.opponent_active_pokemon
        try:
            from agents.adapter import opponent_mon as _om
            opp_mon = _om(opp, data)
        except Exception:
            opp_mon = None
        if cmv.get("category") == "Status" and (cmv.get("boosts") or cmv.get("selfBoost")) and t_ko >= 0.3:
            return "위험한 상황에서 랭크업"
        if bmv.get("category") == "Status" and (bmv.get("boosts") or bmv.get("selfBoost")):
            return "랭크업 기회 놓침"
        if opp_mon is not None and cmv and cmv.get("category") != "Status":
            eff = data.effectiveness(cmv["type"], opp_mon.types)
            if eff < 1 and not cmv.get("ohko"):
                return "효과가 낮은 기술 사용"
        if opp_mon is not None and bmv and bmv.get("category") != "Status":
            try:
                me = own_mon(view.active_pokemon, data, as_mega=best >= 4)
                _, ko = self.brain.expected_damage(me, opp_mon, to_id(bm.id), field_for(view, True))
                if ko >= 0.5:
                    return "마무리 기회 놓침"
            except Exception:
                pass
        return "더 나은 기술 선택 가능"

    @staticmethod
    def _luck(events, side: str) -> list[str]:
        foe = "p2" if side == "p1" else "p1"
        out = []
        for e in events:
            if e[0] == "crit" and e[1] == side:
                out.append("상대 공격이 급소에 맞았어요")
            elif e[0] == "crit" and e[1] == foe:
                out.append("내 공격이 급소에 맞았어요")
            elif e[0] == "miss" and e[1] == foe:
                out.append("내 공격이 빗나갔어요")
            elif e[0] == "miss" and e[1] == side:
                out.append("상대 공격이 빗나갔어요")
            elif e[0] == "cant" and e[1] == side and e[3] in ("par", "frz", "slp", "flinch"):
                out.append({"par": "마비로 움직이지 못했어요", "frz": "얼어서 움직이지 못했어요",
                            "slp": "잠들어 움직이지 못했어요", "flinch": "풀죽어 움직이지 못했어요"}[e[3]])
        return out

    # ---------------- 한 판 평가 ----------------
    def review(self, source, side: Optional[str] = None, player: Optional[str] = None,
               own_sets: Optional[dict] = None, extras: Optional[dict] = None) -> BattleReview:
        """own_sets: 수동 입력 경기처럼 내 파티를 정확히 알 때 (replay_view.ReplayViewBuilder 참고)
        extras: 수동 기록의 턴 시작 상태 {턴: {"field", "vol", "items"}} — 필드·설치기술·도발 등 반영"""
        battle = parse_log(source)
        if side is None:
            if player:
                side = next((s for s in ("p1", "p2") if to_id(battle.players.get(s)) == to_id(player)), None)
                if side is None:
                    raise ValueError(f"로그에서 플레이어 '{player}'를 찾을 수 없어요: {battle.players}")
            else:
                side = "p1"
        foe = "p2" if side == "p1" else "p1"
        builder = ReplayViewBuilder(battle, own_sets=own_sets, extras=extras)
        turns: list[TurnReview] = []
        for ti, t in enumerate(battle.turns):
            view = builder.build(t, side)
            if view is None:
                continue
            a = chosen_action(view, t, side)
            if a is None:
                continue
            state, mask = self.encoder.encode(view)
            if not mask[a]:
                continue
            q = self.net.forward(state[None])[0]
            qm = np.where(mask > 0, q, -np.inf)
            d_pick = int(np.argmax(qm))
            try:
                h_pick = order_to_action(view, self.heur._choose(view))
            except Exception:
                h_pick = None
            if h_pick is None or not mask[h_pick]:
                h_pick = d_pick
            gap = float(q[h_pick] - q[a])            # 추천 수(휴리스틱) 기준 Q 차이
            switch_related = a >= 8 or h_pick >= 8
            thr = self.threshold * (1.5 if switch_related else 1.0)
            if a == h_pick and a == d_pick:
                verdict = "좋음"
            elif a == h_pick or a == d_pick:
                verdict = "무난"
            elif h_pick == d_pick and gap > thr:
                verdict = "실수"
            elif gap > thr:
                verdict = "검토"
            else:
                verdict = "무난"
            unmodeled = self._unmodeled_status(view, a)
            if unmodeled and verdict == "실수":
                verdict = "검토"            # 평가 모델이 효과를 모르는 변화기는 실수로 단정하지 않는다
            me_m = view.active_pokemon
            op_m = view.opponent_active_pokemon
            data = _data()
            threat = (0.0, 0.0, "")
            try:
                me = own_mon(me_m, data)
                opp = opponent_mon(op_m, data)
                known = [to_id(m) for m in (op_m.moves or {})]
                threat = self.brain.best_threat(opp, me, known, field_for(view, False))
            except Exception:
                pass
            # 결과론 확인: 상대가 실제로 교체했다면, 추천 수가 교체해 들어온 포켓몬에게 통했는지 본다
            hindsight = None
            act_foe = t.actions.get(foe)
            if act_foe is not None and act_foe.kind == "switch" and ti + 1 < len(battle.turns) and a != h_pick:
                try:
                    view_next = builder.build(battle.turns[ti + 1], side)
                    hindsight = self._hindsight(view, view_next, a, h_pick) if view_next else None
                except Exception:
                    hindsight = None
            if hindsight and hindsight["추천_행동이_통하지_않음"] and verdict in ("실수", "검토"):
                verdict = "무난" if hindsight["내_선택이_나쁘지_않음"] else "검토"
            reasons = self._reasons(view, a, h_pick, threat) if verdict in ("실수", "검토") else []
            mtype = self._mistake_type(view, a, h_pick, threat) if verdict in ("실수", "검토") else ""
            sev_label = {"실수": "결정적인 실수", "검토": "아쉬운 선택"}.get(verdict, "")
            if unmodeled and verdict == "검토":
                reasons.append(f"{unmodeled}의 효과(상대 행동 유도·시간 벌기 등)는 평가 모델이 충분히 반영하지 못해서 "
                               f"실수로 단정하지 않았어요.")
            try:      # 모든 평가 턴에 근거를 남긴다 (LLM 종합 코멘트가 경기 흐름을 볼 수 있게)
                evidence = self._evidence(view, a, h_pick, d_pick, q, mask, threat)
            except Exception:
                evidence = {}
            if hindsight:
                evidence["상대_실제_행동"] = hindsight
                if hindsight["추천_행동이_통하지_않음"] and verdict == "검토":
                    reasons.append(hindsight["설명"])
                    mtype = "상대 교체로 결과가 달라짐"
            turns.append(TurnReview(
                turn=t.turn, my_active=_name(view, me_m.species), my_hp=round(me_m.current_hp_fraction, 2),
                opp_active=_name(view, op_m.species), opp_hp=round(op_m.current_hp_fraction, 2),
                chosen=_action_label(view, a), recommended=_action_label(view, h_pick),
                dqn_pick=_action_label(view, d_pick), verdict=verdict, severity=round(max(0.0, gap), 3),
                confidence="낮음" if (switch_related or unmodeled) else "보통", reasons=reasons, luck=self._luck(t.events, side),
                severity_label=sev_label, mistake_type=mtype, evidence=evidence,
            ))
        mistakes = sorted([x for x in turns if x.verdict == "실수"], key=lambda x: -x.severity)[:3]
        counts = Counter(x.verdict for x in turns)
        result = "승리" if battle.winner == side else ("패배" if battle.winner == foe else "무승부/미정")
        luck_against = sum(1 for x in turns for l in x.luck if l.startswith("상대 공격이 급소") or "빗나갔" in l and l.startswith("내")
                           or "움직이지 못했" in l)
        summary = self._summary(turns, mistakes, counts, result, luck_against)
        return BattleReview(
            player=battle.players.get(side, ""), side=side, opponent=battle.players.get(foe, ""), result=result,
            format=battle.format, turns=turns, top_mistakes=mistakes, summary=summary,
            stats={"평가한 턴": len(turns), **{k: counts.get(k, 0) for k in ("좋음", "무난", "검토", "실수")},
                   "실수 유형": dict(Counter(x.mistake_type for x in turns if x.verdict == "실수" and x.mistake_type)),
                   "불리한 운 요소": luck_against, "실수 기준값": round(self.threshold, 3), "모델": self.model_name},
        )

    @staticmethod
    def _summary(turns, mistakes, counts, result, luck_against) -> str:
        n = len(turns)
        if n == 0:
            return "평가할 수 있는 턴이 없었어요."
        good = counts.get("좋음", 0) + counts.get("무난", 0)
        parts = [f"{result}한 경기에서 평가한 {n}턴 중 {good}턴은 추천 수와 같거나 무난한 선택이었어요."]
        if mistakes:
            m = mistakes[0]
            parts.append(f"가장 큰 실수는 {m.turn}턴의 '{m.chosen}'로, '{m.recommended}'이(가) 더 나은 선택이었어요.")
            kinds = Counter("교체" if "교체" in x.chosen or "교체" in x.recommended else "기술 선택" for x in mistakes)
            parts.append(f"실수는 주로 {kinds.most_common(1)[0][0]}에서 나왔어요.")
        else:
            parts.append("눈에 띄는 큰 실수는 없었어요.")
        if luck_against >= 2 and result == "패배":
            parts.append(f"불리한 운 요소(급소·빗나감·행동 불가)가 {luck_against}번 있어서, 패배에 운의 영향도 컸어요.")
        return " ".join(parts)


def print_review(r: BattleReview):
    print(f"\n{r.format} | {r.player}({r.side}) vs {r.opponent} → {r.result}")
    print(f"{r.summary}\n")
    mark = {"좋음": "✔", "무난": "·", "검토": "?", "실수": "✗"}
    for t in r.turns:
        line = (f"{mark[t.verdict]} 턴 {t.turn:>2} {t.my_active}({t.my_hp:.0%}) vs {t.opp_active}({t.opp_hp:.0%}) | "
                f"내 선택: {t.chosen}")
        if t.verdict in ("실수", "검토"):
            line += f"  → 추천: {t.recommended} [{t.verdict}, 차이 {t.severity:.2f}{', 신뢰도 낮음' if t.confidence == '낮음' else ''}]"
        print(line)
        for reason in t.reasons:
            print(f"      - {reason}")
        for l in t.luck:
            print(f"      (운) {l}")
    print("\n실수 Top 3:")
    for i, m in enumerate(r.top_mistakes, 1):
        print(f"  {i}. 턴 {m.turn}: {m.chosen} → {m.recommended} (차이 {m.severity:.2f})")
    if not r.top_mistakes:
        print("  없음")
    print(f"\n통계: {r.stats}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("--side", choices=["p1", "p2"])
    ap.add_argument("--player")
    ap.add_argument("--model", default=str(DEFAULT_MODEL))
    ap.add_argument("--json", help="결과를 JSON으로 저장할 경로")
    args = ap.parse_args()
    rv = Reviewer(args.model)
    result = rv.review(args.log, side=args.side, player=args.player)
    print_review(result)
    if args.json:
        Path(args.json).write_text(json.dumps(result.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
