"""2-2. 게임 정보 입력 — 턴 기록 (필수: 양측 행동 · 턴 후 HP / 선택: 랭크·날씨·도구·특성·운 요소)."""
import streamlit as st

from common import (MUTED, NAVY, ORANGE, STAT_KO, STATUS_KO, STATUS_OPTIONS, WEATHER_KO, all_items, bar, card, has_mega,
                    ko, ko_sorted, ko_text, learnset_names, load_game, load_settings, move_info, nav, save_game,
                    species_info, to_id)
from manual.record import current_state, mega_form, suggest_order
from views.setup import stepper

NONE_ACT = "행동 못 함"
NO_PIVOT = "교체 안 됨"
# 기술을 쓴 뒤 스스로 교체하는 기술 (유턴, 퀵턴, 볼트체인지, 막말내뱉기 등)
PIVOT_EXCLUDE = {"revivalblessing"}


BOOST_STATS = ("atk", "def", "spa", "spd", "spe")


def boost_text(b: dict) -> str:
    return " · ".join(f"{STAT_KO[k]} {v:+d}" for k, v in (b or {}).items() if v)


def forces_switch(move) -> bool:
    """드래곤테일·배대뒤치기·울부짖기·날려버리기: 맞은 쪽을 강제로 교체시킨다."""
    return bool(move_info(move).get("forceSwitch")) if move else False


def is_pivot(move) -> bool:
    info = move_info(move) if move else {}
    return bool(info.get("selfSwitch")) and to_id(move) not in PIVOT_EXCLUDE


def _turn_text(t: dict) -> str:
    def act(a):
        if not a or a.get("kind") == "none":
            return NONE_ACT
        if a["kind"] == "switch":
            return f"교체 → {ko(a.get('target'))}"
        return (("메가 + " if a.get("mega") else "") + (ko(a.get("move"), "moves") or "?")
                + (f" → {ko(a['pivot'])}" if a.get("pivot") else ""))
    extra = []
    if t.get("my_dragged"):
        extra.append(f"내 포켓몬 강제 교체 → {ko(t['my_dragged'])}")
    if t.get("opp_dragged"):
        extra.append(f"상대 포켓몬 강제 교체 → {ko(t['opp_dragged'])}")
    if t.get("my_faint"):
        extra.append("내 포켓몬 기절")
    if t.get("opp_faint"):
        extra.append("상대 포켓몬 기절")
    return f"나: {act(t.get('my'))} / 상대: {act(t.get('opp'))}" + (f" · {', '.join(extra)}" if extra else "")


def _idx(options, value, default=0):
    """선택지에서 value의 위치 (없으면 default)."""
    try:
        return list(options).index(value)
    except ValueError:
        return default


def _same_turn(a: dict, b: dict) -> bool:
    import json
    return json.dumps(a, sort_keys=True, ensure_ascii=False) == json.dumps(b, sort_keys=True, ensure_ascii=False)


def _apply_edit(game: dict, n: int, new_turn: dict):
    """n턴을 new_turn으로 바꾼다. 뒤 턴이 있으면 지우고, 지우기 전 기록은 history에 한 벌 남긴다."""
    import time
    old = game["turns"]
    if len(old) > n:
        hist = game.setdefault("history", [])
        hist.append({"saved_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "reason": f"{n}턴 수정으로 {n + 1}턴 이후 삭제",
                     "turns": old, "end": game.get("end")})
        game["history"] = hist[-5:]
        game["end"] = None
        game.pop("review", None)
        game.pop("llm", None)
    game["turns"] = old[:n - 1] + [new_turn]
    game["status"] = "in_progress"


def finish(game: dict, winner, reason: str):
    from views.report import analyze
    game["end"] = {"winner": winner, "reason": reason}
    game["status"] = "done"
    analyze(game)
    save_game(game)
    nav("report", game_id=game["id"])


def render():
    game = load_game(st.session_state.get("game_id", ""))
    if not game:
        st.info("진행 중인 경기가 없어요.")
        st.button("새 경기 기록 시작", on_click=nav, args=("setup",), type="primary")
        return
    party = game["party_snapshot"]
    by_name = {s["species"]: s for s in party["sets"] if s.get("species")}
    settings = load_settings()
    # ---- 수정 모드: 원래 기록을 채운 채로 n턴을 다시 보여 준다 ----
    ekey = f"edit_{game['id']}"
    edit_n = st.session_state.get(ekey)
    if edit_n and not (1 <= edit_n <= len(game["turns"])):
        edit_n = None
        st.session_state.pop(ekey, None)
    if edit_n:
        n = edit_n
        P = game["turns"][n - 1]                       # 원래 기록 (입력칸 기본값)
        st_ = current_state({**game, "turns": game["turns"][:n - 1]}, party)
    else:
        n = len(game["turns"]) + 1
        P = {}
        st_ = current_state(game, party)
    st.markdown("<div class='pm-h1'>새 경기 기록</div>", unsafe_allow_html=True)
    stepper(2)

    main, side = st.columns([2.2, 1], gap="large")
    with main:
        # ---- 현재 상황 카드 ----
        me, op = st_["my_active"], st_["opp_active"]
        my_max = st_["my_max"].get(me, 1)
        my_hp = st_["my_hp"].get(me, my_max)
        opp_hp = st_["opp_hp"].get(op, 100)
        c1, c2 = st.columns(2)
        with c1:
            card(f"<div class='pm-sub'>내 포켓몬 · 남은 포켓몬 {st_['my_left']} / 3</div>"
                 f"<div style='font-size:1.2rem;font-weight:700'>{ko((st_['my_mega'] == me and mega_form(by_name[me])) or me)}</div>"
                 f"<div class='pm-sub'>HP {my_hp} / {my_max} · {STATUS_KO[st_['my_status'].get(me)]}"
                 f"{' · 랭크 ' + boost_text(st_['my_boosts'].get(me)) if st_['my_boosts'].get(me) else ''}</div>"
                 f"{bar(my_hp, my_max, NAVY)}")
        with c2:
            card(f"<div class='pm-sub'>상대 포켓몬 · 남은 포켓몬 {st_['opp_left']} / 3</div>"
                 f"<div style='font-size:1.2rem;font-weight:700'>{ko(op)}{' (메가)' if st_['opp_mega'] == op else ''}</div>"
                 f"<div class='pm-sub'>HP {opp_hp}% · {STATUS_KO[st_['opp_status'].get(op)]} · 날씨: {WEATHER_KO[st_['weather']]}"
                 f"{' · 랭크 ' + boost_text(st_['opp_boosts'].get(op)) if st_['opp_boosts'].get(op) else ''}</div>"
                 f"{bar(opp_hp, 100, ORANGE)}")

        if edit_n:
            later = len(game["turns"]) - n
            card(f"<div style='font-weight:700'>✏️ {n}턴 수정 중</div>"
                 f"<div class='pm-sub'>원래 기록이 채워져 있어요. 바꾸지 않고 저장하면 그대로 유지돼요."
                 + (f" 내용을 바꾸면 이후 {later}개 턴({n + 1}~{n + later}턴)은 다시 기록해야 해요." if later else "")
                 + "</div>")
            if st.button("수정 취소", key=f"cancel_edit_{n}"):
                st.session_state.pop(ekey, None)
                st.session_state.pop(f"pending_{game['id']}", None)
                st.rerun()
        elif game.get("end") and game.get("status") == "in_progress":
            end = game["end"]
            card(f"<div style='font-weight:700'>이 경기는 '{end.get('reason')}'(으)로 끝난 기록이에요</div>"
                 "<div class='pm-sub'>턴을 고치지 않았다면 바로 다시 분석할 수 있어요.</div>")
            if st.button("이대로 다시 분석", type="primary", key="reanalyze_end"):
                with st.spinner("턴별로 평가하는 중..."):
                    finish(game, end.get("winner"), end.get("reason") or "")
                st.rerun()

        over = (st_["my_left"] == 0 or st_["opp_left"] == 0) and not edit_n
        if over:
            winner = "me" if st_["opp_left"] == 0 else "opp"
            card(f"<div class='pm-h2'>경기 종료 — {'승리' if winner == 'me' else '패배'}</div>"
                 "<div class='pm-sub'>한쪽 포켓몬 3마리가 모두 기절해서 경기가 끝났어요.</div>")
            b1, b2 = st.columns(2)
            if b1.button("마지막 턴 되돌리기", use_container_width=True):
                game["turns"].pop()
                save_game(game)
                st.rerun()
            if b2.button("분석하기", type="primary", use_container_width=True):
                with st.spinner("턴별로 평가하는 중..."):
                    finish(game, winner, "3마리 기절")
                st.rerun()
            return

        st.markdown(f"<div class='pm-h2' style='margin-top:6px'>{n}턴 기록 <span class='pm-sub' style='font-weight:400'>"
                    f"· 필수: 양측 행동 · 턴 후 HP</span></div>", unsafe_allow_html=True)
        k = f"g{game['id']}_t{n}" if not edit_n else f"g{game['id']}_e{n}_{st.session_state.get(ekey + '_nonce', 0)}"
        PM, PO = P.get("my") or {}, P.get("opp") or {}
        p_my_choice = (NONE_ACT if PM.get("kind") == "none" else f"교체 → {PM.get('target')}" if PM.get("kind") == "switch"
                       else PM.get("move")) if P else None

        # ---- 내 행동 ----
        my_set = by_name[me]
        bench = [p for p in game["picks"] if p != me and p not in st_["my_fainted"]]
        my_opts = [m for m in my_set["moves"] if m] + [f"교체 → {p}" for p in bench] + [NONE_ACT]
        my_choice = st.radio("내 행동", my_opts, index=_idx(my_opts, p_my_choice), horizontal=True, key=f"{k}_my",
                             format_func=ko_text)
        can_mega = bool(mega_form(my_set)) and st_["my_mega"] is None and my_choice in my_set["moves"]
        my_mega = st.checkbox("메가진화 + 기술", value=bool(PM.get("mega")), key=f"{k}_mymega", disabled=not can_mega)
        if not mega_form(my_set):
            st.caption(f"메가진화 + 기술: {ko(me)}은(는) 메가스톤이 없어 선택할 수 없어요.")
        my_pivot, my_pivot_hp = None, None
        if my_choice in my_set["moves"] and is_pivot(my_choice) and bench:
            p1, p2 = st.columns(2)
            pv = p1.selectbox(f"{ko(my_choice, 'moves')}(으)로 교체해 낸 포켓몬", bench + [NO_PIVOT], key=f"{k}_mypivot",
                              index=_idx(bench + [NO_PIVOT], PM.get("pivot"), 0 if not P else len(bench)),
                              format_func=lambda x: x if x == NO_PIVOT else ko(x))
            if pv != NO_PIVOT:
                my_pivot = pv
                m_max = st_["my_max"].get(me, 1)
                my_pivot_hp = p2.number_input(f"들어간 {ko(me)}의 HP (울퉁불퉁멧·까칠한피부 피해 반영, 최대 {m_max})", 0, m_max,
                                              int(P.get("my_pivot_hp", st_["my_hp"].get(me, m_max))), key=f"{k}_mypivothp")

        # ---- 상대 행동 ----
        known = st_["opp_moves"].get(op, [])
        opp_opts = known + ["처음 보는 기술", "교체", NONE_ACT]
        p_opp_choice = (None if not P else NONE_ACT if PO.get("kind") == "none" else "교체" if PO.get("kind") == "switch"
                        else PO.get("move") if PO.get("move") in known else "처음 보는 기술")
        opp_choice = st.radio("상대 행동", opp_opts, index=_idx(opp_opts, p_opp_choice), horizontal=True, key=f"{k}_opp",
                              format_func=ko_text)
        opp_move, opp_target = None, None
        if opp_choice == "처음 보는 기술":
            new_opts = [""] + learnset_names(op)
            opp_move = st.selectbox("처음 보는 기술이면 입력", new_opts, key=f"{k}_oppnew",
                                    index=_idx(new_opts, PO.get("move")),
                                    format_func=lambda x: ko(x, "moves") if x else "기술 선택")
        elif opp_choice == "교체":
            cands = [p for p in game["opp_preview"] if p != op and p not in st_["opp_fainted"]]
            opp_target = st.selectbox("상대 교체 입력", cands, key=f"{k}_oppsw", index=_idx(cands, PO.get("target")),
                                      format_func=ko)
        elif opp_choice != NONE_ACT:
            opp_move = opp_choice
        opp_mega = st.checkbox("상대 메가진화", value=bool(PO.get("mega")), key=f"{k}_oppmega",
                               disabled=not (has_mega(op) and st_["opp_mega"] is None and opp_move))
        opp_pivot, opp_pivot_hp = None, None
        opp_bench = [p for p in game["opp_preview"] if p != op and p not in st_["opp_fainted"]]
        if opp_move and is_pivot(opp_move) and st_["opp_left"] > 1:
            q1, q2 = st.columns(2)
            seen_now = set(st_["opp_seen"])
            pv = q1.selectbox(f"상대가 {ko(opp_move, 'moves')}(으)로 교체해 낸 포켓몬", opp_bench + [NO_PIVOT],
                              key=f"{k}_opppivot",
                              index=_idx(opp_bench + [NO_PIVOT], PO.get("pivot"), 0 if not P else len(opp_bench)),
                              format_func=lambda x: x if x == NO_PIVOT else ko(x) + ("" if x in seen_now else
                                                                                   f" (팀 프리뷰 {game['opp_preview'].index(x) + 1}번)"))
            if pv != NO_PIVOT:
                opp_pivot = pv
                opp_pivot_hp = q2.number_input(f"들어간 상대 {ko(op)}의 HP (%, 울퉁불퉁멧 등 반영)", 0, 100,
                                               int(P.get("opp_pivot_hp", st_["opp_hp"].get(op, 100))), key=f"{k}_opppivothp")

        my_act = ({"kind": "none"} if my_choice == NONE_ACT else
                  {"kind": "switch", "target": my_choice.split("→ ")[1]} if my_choice.startswith("교체") else
                  {"kind": "move", "move": my_choice, "mega": bool(my_mega and can_mega)})
        if my_pivot:
            my_act["pivot"] = my_pivot
        opp_act = ({"kind": "none"} if opp_choice == NONE_ACT else
                   {"kind": "switch", "target": opp_target} if opp_choice == "교체" else
                   {"kind": "move", "move": opp_move, "mega": bool(opp_mega)})
        if opp_pivot:
            opp_act["pivot"] = opp_pivot

        # ---- 행동 순서 ----
        st.markdown("**행동 순서**")
        auto = suggest_order(my_act, opp_act) if settings.get("auto_order", True) else None
        if auto is None and my_act["kind"] == "move" and opp_act["kind"] == "move" and opp_act.get("move"):
            pm = move_info(my_act["move"]).get("priority", 0)
            first = st.radio(f"자동 제안: {ko(my_act['move'])}와(과) {ko(opp_act['move'])}은(는) 둘 다 우선도 {pm}이에요. "
                             "누가 먼저 움직였나요?", ["내가 먼저", "상대가 먼저"], horizontal=True, key=f"{k}_first",
                             index=1 if P.get("first") == "opp" else 0)
            first = "me" if first == "내가 먼저" else "opp"
        else:
            first = auto or "me"
            st.caption(f"자동 결정: {'내가' if first == 'me' else '상대가'} 먼저 · 교체는 항상 먼저, 우선도가 다른 기술은 "
                       "자동으로 결정돼요.")

        # ---- 턴 결과 ----
        st.markdown("**턴 결과**")
        after_me = my_act["target"] if my_act["kind"] == "switch" else (my_pivot or me)
        after_op = opp_act["target"] if opp_act["kind"] == "switch" and opp_act.get("target") else (opp_pivot or op)

        # ---- 강제 교체 (드래곤테일·울부짖기·레드카드·탈출버튼 등) ----
        g1, g2 = st.columns(2)
        my_drag = my_drag_hp = opp_drag = opp_drag_hp = None
        my_bench_now = [p for p in game["picks"] if p != after_me and p not in st_["my_fainted"]
                        and not (p == me and my_pivot and my_pivot_hp == 0)]
        if my_bench_now and g1.checkbox(
                "내 포켓몬이 강제로 교체됨" + (" (상대 기술)" if forces_switch(opp_act.get("move")) else ""),
                value=bool(P.get("my_dragged")) if P else forces_switch(opp_act.get("move")), key=f"{k}_mydrag_on",
                help="드래곤테일·배대뒤치기·울부짖기·날려버리기, 상대 레드카드, 내 탈출버튼 등"):
            my_drag = g1.selectbox("강제로 나온 내 포켓몬", my_bench_now, key=f"{k}_mydrag", format_func=ko,
                                   index=_idx(my_bench_now, P.get("my_dragged")))
            d_max = st_["my_max"].get(after_me, 1)
            my_drag_hp = g1.number_input(f"밀려난 {ko(after_me)}의 HP (공격 피해 반영, 최대 {d_max})", 0, d_max,
                                         int(P.get("my_dragged_hp", st_["my_hp"].get(after_me, d_max))), key=f"{k}_mydraghp")
        opp_bench_now = [p for p in game["opp_preview"] if p != after_op and p not in st_["opp_fainted"]
                         and not (p == op and opp_pivot and opp_pivot_hp == 0)]
        if st_["opp_left"] > 1 and g2.checkbox(
                "상대 포켓몬이 강제로 교체됨" + (" (내 기술)" if forces_switch(my_act.get("move")) else ""),
                value=bool(P.get("opp_dragged")) if P else forces_switch(my_act.get("move")), key=f"{k}_oppdrag_on",
                help="드래곤테일·배대뒤치기·울부짖기·날려버리기, 내 레드카드, 상대 탈출버튼 등"):
            seen_d = set(st_["opp_seen"])
            opp_drag = g2.selectbox("강제로 나온 상대 포켓몬", opp_bench_now, key=f"{k}_oppdrag",
                                    index=_idx(opp_bench_now, P.get("opp_dragged")),
                                    format_func=lambda x: ko(x) + ("" if x in seen_d else
                                                                   f" (팀 프리뷰 {game['opp_preview'].index(x) + 1}번)"))
            opp_drag_hp = g2.number_input(f"밀려난 상대 {ko(after_op)}의 HP (%, 공격 피해 반영)", 0, 100,
                                          int(P.get("opp_dragged_hp", st_["opp_hp"].get(after_op, 100))), key=f"{k}_oppdraghp")
        drag_out_me, drag_out_op = after_me, after_op
        after_me = my_drag or after_me
        after_op = opp_drag or after_op
        if my_pivot or opp_pivot or my_drag or opp_drag:
            st.caption("교체되어 새로 나온 포켓몬의 턴 후 HP를 아래에 적어 주세요.")
        r1, r2 = st.columns(2)
        a_max = st_["my_max"].get(after_me, 1)
        p_my_hp = (0 if P.get("my_faint") else P.get("my_hp")) if P else None
        p_opp_hp = (0 if P.get("opp_faint") else P.get("opp_hp")) if P else None
        my_hp_new = r1.number_input(f"내 HP (수치, {ko(after_me)} 최대 {a_max})", 0, a_max,
                                    int(min(a_max, p_my_hp if p_my_hp is not None else st_["my_hp"].get(after_me, a_max))),
                                    key=f"{k}_myhp")
        opp_hp_new = r2.number_input(f"상대 HP (%, {ko(after_op)})", 0, 100,
                                     int(p_opp_hp if p_opp_hp is not None else st_["opp_hp"].get(after_op, 100)),
                                     key=f"{k}_opphp")
        s1, s2 = st.columns(2)
        cur_ms = P.get("my_status") if P else st_["my_status"].get(after_me)
        cur_os = P.get("opp_status") if P else st_["opp_status"].get(after_op)
        cur_ms = cur_ms if cur_ms in STATUS_OPTIONS else None
        cur_os = cur_os if cur_os in STATUS_OPTIONS else None
        my_status = s1.selectbox("내 상태이상", STATUS_OPTIONS, index=STATUS_OPTIONS.index(cur_ms),
                                 format_func=lambda x: STATUS_KO[x].replace("상태이상 ", ""), key=f"{k}_myst")
        opp_status = s2.selectbox("상대 상태이상", STATUS_OPTIONS, index=STATUS_OPTIONS.index(cur_os),
                                  format_func=lambda x: STATUS_KO[x].replace("상태이상 ", ""), key=f"{k}_oppst")
        f1, f2 = st.columns(2)
        # HP를 0으로 입력하면 자동으로 기절 처리
        if int(my_hp_new) == 0:
            f1.checkbox("내 포켓몬 기절 (HP 0 → 자동)", value=True, disabled=True, key=f"{k}_myf_auto")
            my_faint = True
        else:
            my_faint = f1.checkbox("내 포켓몬 기절", value=bool(P.get("my_faint")), key=f"{k}_myf")
        if int(opp_hp_new) == 0:
            f2.checkbox("상대 포켓몬 기절 (HP 0 → 자동)", value=True, disabled=True, key=f"{k}_oppf_auto")
            opp_faint = True
        else:
            opp_faint = f2.checkbox("상대 포켓몬 기절", value=bool(P.get("opp_faint")), key=f"{k}_oppf")
        my_next = opp_next = None
        alive_after = [p for p in game["picks"] if p != after_me and p not in st_["my_fainted"]
                       and not (p == me and my_pivot and my_pivot_hp == 0)
                       and not (p == drag_out_me and my_drag and my_drag_hp == 0)]
        if my_faint and alive_after:
            my_next = f1.selectbox("내가 다음에 낸 포켓몬", alive_after, key=f"{k}_mynext", format_func=ko,
                                   index=_idx(alive_after, P.get("my_next")))
        opp_cands = [p for p in game["opp_preview"] if p != after_op and p not in st_["opp_fainted"]
                     and not (p == op and opp_pivot and opp_pivot_hp == 0)
                     and not (p == drag_out_op and opp_drag and opp_drag_hp == 0)]
        if opp_faint and st_["opp_left"] > 1:
            seen = set(st_["opp_seen"])
            opp_next = f2.selectbox("상대가 다음에 낸 포켓몬", opp_cands, key=f"{k}_oppnext",
                                    index=_idx(opp_cands, P.get("opp_next")),
                                    format_func=lambda p: ko(p) + ("" if p in seen else
                                                               f" (팀 프리뷰 {game['opp_preview'].index(p) + 1}번)"))

        # ---- 랭크 변화: 교체·기절 전까지 그대로 이어지고, 바톤터치는 넘겨받는다 ----
        def carried(who, before, after, pivot_move):
            cur = st_[f"{who}_boosts"]
            if after == before:
                return dict(cur.get(before, {}))
            if pivot_move and to_id(pivot_move) == "batonpass":
                return dict(cur.get(before, {}))
            return {}
        carry_me = carried("my", me, after_me, my_act.get("move") if my_pivot else None)
        carry_op = carried("opp", op, after_op, opp_act.get("move") if opp_pivot else None)
        my_boosts, opp_boosts = dict(carry_me), dict(carry_op)
        show_me = {**carry_me, **{x: v for x, v in (P.get("my_boosts") or {}).items()}} if P.get("my_boosts") else carry_me
        show_op = {**carry_op, **{x: v for x, v in (P.get("opp_boosts") or {}).items()}} if P.get("opp_boosts") else carry_op
        if not settings.get("quick_mode"):
            label = "랭크 변화 — 턴이 끝난 뒤 현재 랭크 (교체·기절 전까지 자동으로 유지돼요)"
            with st.expander(label + (f" · 지금: 나 {boost_text(carry_me) or '없음'} / 상대 {boost_text(carry_op) or '없음'}"
                                      if carry_me or carry_op else ""), expanded=bool(carry_me or carry_op)):
                for who, store, carry, mon in (("내", my_boosts, show_me, after_me), ("상대", opp_boosts, show_op, after_op)):
                    st.caption(f"{who} {ko(mon)}")
                    bc = st.columns(5)
                    for j, stat in enumerate(BOOST_STATS):
                        store[stat] = int(bc[j].number_input(f"{who} {STAT_KO[stat]}", -6, 6, int(carry.get(stat, 0)),
                                                             key=f"{k}_{who}_{stat}_{mon}"))

        weather, opp_item, opp_ability, luck = None, "", "", []
        if not settings.get("quick_mode"):
            with st.expander("선택 입력 — 날씨 · 드러난 도구·특성 · 급소·빗나감"):
                wkeys = list(WEATHER_KO)
                p_w = (P.get("weather") or None) if "weather" in P else st_["weather"]
                w = st.selectbox("날씨", wkeys, index=_idx(wkeys, p_w), format_func=lambda x: WEATHER_KO[x],
                                 key=f"{k}_w")
                weather = w if w != st_["weather"] else None
                if weather is None and w is None and st_["weather"] is not None:
                    weather = ""
                d1, d2 = st.columns(2)
                item_opts = [""] + all_items()
                opp_item = d1.selectbox("상대 도구 (드러났으면)", item_opts, key=f"{k}_oitem",
                                        index=_idx(item_opts, P.get("opp_item", "")),
                                        format_func=lambda x: ko(x, "items") if x else "모름")
                opp_abils = ko_sorted((species_info(after_op) or {}).get("abilities", []), "abilities")
                opp_ability = d2.selectbox("상대 특성 (드러났으면)", [""] + opp_abils, key=f"{k}_oabil",
                                           index=_idx([""] + opp_abils, P.get("opp_ability", "")),
                                           format_func=lambda x: ko(x, "abilities") if x else "모름")
                lc = st.columns(4)
                for j, (key, label) in enumerate((("my_crit", "내 공격 급소"), ("opp_crit", "상대 공격 급소"),
                                                  ("my_miss", "내 공격 빗나감"), ("opp_miss", "상대 공격 빗나감"))):
                    if lc[j].checkbox(label, value=key in (P.get("luck") or []), key=f"{k}_{key}"):
                        luck.append(key)

        problems = []
        if opp_choice == "처음 보는 기술" and not opp_move:
            problems.append("상대가 쓴 기술을 골라 주세요.")
        if opp_faint and st_["opp_left"] > 1 and not opp_next:
            problems.append("상대가 다음에 낸 포켓몬을 골라 주세요.")
        for p in problems:
            st.caption("⚠ " + p)

        b1, b2 = st.columns([1, 2])
        if not edit_n and b1.button(f"{n - 1}턴으로 되돌리기" if n > 1 else "되돌릴 턴 없음", disabled=n == 1,
                                    use_container_width=True):
            game["turns"].pop()
            save_game(game)
            st.rerun()
        save_label = f"{n}턴 수정 저장" if edit_n else f"{n}턴 저장 · {n + 1}턴으로"
        pkey = f"pending_{game['id']}"
        if b2.button(save_label, type="primary", disabled=bool(problems), use_container_width=True):
            turn = {"turn": n, "my": my_act, "opp": opp_act, "first": first,
                    "my_hp": None if my_faint else int(my_hp_new), "opp_hp": None if opp_faint else int(opp_hp_new),
                    "my_status": my_status, "opp_status": opp_status, "my_faint": my_faint, "opp_faint": opp_faint,
                    "my_next": my_next, "opp_next": opp_next, "luck": luck}
            if my_pivot:
                turn["my_pivot_hp"] = int(my_pivot_hp)
            if opp_pivot:
                turn["opp_pivot_hp"] = int(opp_pivot_hp)
            if my_drag:
                turn["my_dragged"], turn["my_dragged_hp"] = my_drag, int(my_drag_hp)
            if opp_drag:
                turn["opp_dragged"], turn["opp_dragged_hp"] = opp_drag, int(opp_drag_hp)
            if weather is not None:
                turn["weather"] = weather
            # 이어받은 랭크와 다를 때만 저장 (저장할 때는 0을 포함한 전체 값 → 랭크 초기화도 기록됨)
            norm = lambda b: {k2: int(v) for k2, v in b.items() if int(v)}  # noqa: E731
            if norm(my_boosts) != norm(carry_me):
                turn["my_boosts"] = {s2: int(my_boosts.get(s2, 0)) for s2 in BOOST_STATS}
            if norm(opp_boosts) != norm(carry_op):
                turn["opp_boosts"] = {s2: int(opp_boosts.get(s2, 0)) for s2 in BOOST_STATS}
            if opp_item:
                turn["opp_item"] = opp_item
            if opp_ability:
                turn["opp_ability"] = opp_ability
            if not edit_n:
                game["turns"].append(turn)
                save_game(game)
                st.rerun()
            elif _same_turn(turn, P):                       # 바뀐 게 없으면 그대로 두고 나간다
                st.session_state.pop(ekey, None)
                st.rerun()
            elif n == len(game["turns"]):                   # 마지막 턴이면 바로 바꾼다
                _apply_edit(game, n, turn)
                save_game(game)
                st.session_state.pop(ekey, None)
                st.rerun()
            else:                                           # 뒤 턴이 있으면 확인을 받는다
                st.session_state[pkey] = turn
        if edit_n and st.session_state.get(pkey):
            later = len(game["turns"]) - n
            st.warning(f"{n}턴을 바꾸면 {n + 1}~{n + later}턴({later}개)이 삭제되고 그 턴부터 다시 기록해야 해요. "
                       "삭제 전 기록은 경기 파일 안에 백업으로 남겨 둬요.")
            w1, w2 = st.columns(2)
            if w1.button("삭제하고 저장", type="primary", use_container_width=True, key="confirm_edit"):
                _apply_edit(game, n, st.session_state.pop(pkey))
                save_game(game)
                st.session_state.pop(ekey, None)
                st.rerun()
            if w2.button("취소", use_container_width=True, key="cancel_pending"):
                st.session_state.pop(pkey, None)
                st.rerun()
        if not edit_n:
            st.markdown("**경기 종료**")
            st.caption("한쪽 포켓몬 3마리가 모두 기절하면 자동으로 종료돼요. 그 밖의 종료는 사유를 선택하세요. "
                       "항복한 경기는 항복 직전 턴까지만 평가해요.")
            e1, e2, e3 = st.columns(3)
            if e1.button("내가 항복", use_container_width=True, disabled=n == 1):
                finish(game, "opp", "내가 항복")
                st.rerun()
            if e2.button("상대가 항복", use_container_width=True, disabled=n == 1):
                finish(game, "me", "상대가 항복")
                st.rerun()
            with e3.popover("시간 초과", use_container_width=True, disabled=n == 1):
                w = st.radio("결과", ["승리", "패배"], key=f"{k}_timeout")
                if st.button("시간 초과로 종료"):
                    finish(game, "me" if w == "승리" else "opp", "시간 초과")
                    st.rerun()

    with side:
        st.markdown("<div class='pm-h2'>턴 로그</div>", unsafe_allow_html=True)
        if not game["turns"]:
            st.caption("아직 기록한 턴이 없어요.")
        for t in reversed(game["turns"]):
            c1, c2 = st.columns([4, 1])
            c1.markdown(f"<div class='pm-sub'><b>{t['turn']}턴</b> · {_turn_text(t)}</div>", unsafe_allow_html=True)
            if c2.button("수정", key=f"edit_turn_{t['turn']}", help="원래 기록을 불러와서 고쳐요"):
                st.session_state[ekey] = t["turn"]
                st.session_state[ekey + "_nonce"] = st.session_state.get(ekey + "_nonce", 0) + 1
                st.session_state.pop(f"pending_{game['id']}", None)
                st.rerun()
        st.markdown("<div class='pm-h2' style='margin-top:16px'>상대 팀 프리뷰</div>", unsafe_allow_html=True)
        for p in game["opp_preview"]:
            state = "기절" if p in st_["opp_fainted"] else ("등장" if p in st_["opp_seen"] else "미등장")
            moves = ", ".join(ko(m, "moves") for m in st_["opp_moves"].get(p, [])) or "-"
            color = MUTED if state == "미등장" else (ORANGE if state == "기절" else NAVY)
            st.markdown(f"<div class='pm-row'><div><b>{ko(p)}</b><div class='pm-sub'>{moves}</div></div>"
                        f"<span class='pm-badge' style='color:{color}'>{state}</span></div>", unsafe_allow_html=True)
