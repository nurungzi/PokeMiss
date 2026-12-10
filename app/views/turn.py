"""2-2. 게임 정보 입력 — 턴 기록.

화면 구성 (위에서부터)
1. 필드 바: 날씨·필드·트릭룸, 양쪽 벽·순풍·설치 기술 (남은 턴 표시, 고칠 수 있음)
2. 나 | 상대: 행동 선택 + 랭크(턴 후)·급소·빗나감·드러난 도구/특성
3. 행동 순서
4. 나 | 상대: 턴 후 HP·상태이상·기절·강제 교체
5. 자동 반영 미리보기 → 저장
자동 처리 규칙은 manual/field.py.
"""
import streamlit as st

from common import (MUTED, NAVY, ORANGE, STAT_KO, STATUS_KO, STATUS_OPTIONS, WEATHER_KO, all_items, bar, card, has_mega,
                    ko, ko_sorted, ko_text, learnset_names, load_game, load_settings, move_info, nav, save_game,
                    species_info, to_id)
from manual.field import (COND_KO, SCREENS, TERRAIN_KO, WEATHER_KO as WKO, WEATHER_ROCK, WEATHER_ABILITY,
                          answer_expiry, empty_field)
from manual.record import current_state, entry_loss, mega_form, preview_turn, suggest_order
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
    for who, lab in (("my", "내"), ("opp", "상대")):
        for m in t.get(f"{who}_hazard_ko") or []:
            extra.append(f"{lab} {ko(m)} 설치기술로 바로 기절")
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


STATUS_LABEL = {k: v.replace("상태이상 ", "") for k, v in STATUS_KO.items()}
WEATHER_OPTS = [None, "sun", "rain", "sand", "snow"]
TERRAIN_OPTS = [None, "electric", "grassy", "psychic", "misty"]
SIDE_TIMED = ("reflect", "lightscreen", "auroraveil", "tailwind")


def _side_label(side):
    return "내 쪽" if side == "my" else "상대 쪽"


def _vol_text(v: dict) -> str:
    out = []
    if v.get("sub"):
        out.append("대타출동")
    if v.get("seed"):
        out.append("씨뿌리기")
    if v.get("taunt"):
        out.append(f"도발 {v['taunt']}턴")
    if v.get("encore"):
        out.append(f"앵콜({ko(v['encore'].get('move'), 'moves')}) {v['encore']['left']}턴")
    if v.get("yawn"):
        out.append("하품")
    if v.get("recharge"):
        out.append("반동")
    if v.get("lock"):
        out.append(f"{ko(v['lock'], 'moves')} 고정")
    if v.get("charge"):
        out.append(f"{ko(v['charge'], 'moves')} 모으는 중")
    return " · ".join(out)


def field_bar(st_, k, P, my_active):
    """턴 시작 시점의 필드 (자동 계산값을 보여 주고, 사용자가 고칠 수 있다). 바뀌었으면 고친 값을 돌려준다."""
    import copy
    base = copy.deepcopy(P.get("field_start") or st_["field"] or empty_field())
    f = copy.deepcopy(base)
    with st.container(border=True):
        # 상대가 깐 날씨·필드·벽이 5턴을 넘긴 경우: 끝났는지 묻는다
        asks = [(key, None) for key in ("weather", "terrain") if (f.get(key) or {}).get("ask")]
        asks += [(c, "opp") for c in SCREENS if (f["opp"].get(c) or {}).get("ask")]
        for key, side in asks:
            slot = f[key] if side is None else f[side][key]
            name = (WKO.get(slot["kind"]) if key == "weather" else TERRAIN_KO.get(slot["kind"]) if key == "terrain"
                    else f"상대 {COND_KO[key]}")
            ans = st.radio(f"상대의 {name}이(가) 5턴이 지났어요. 이번 턴에도 남아 있나요?",
                           ["남아 있음 (3턴 연장 · 지속 도구 확정)", "끝났음"], horizontal=True, key=f"{k}_ask_{key}_{side}")
            f = answer_expiry(f, key, side, kept=ans.startswith("남아"))
        c1, c2, c3 = st.columns([1.2, 1.2, 1])
        w = (f.get("weather") or {}).get("kind")
        w_new = c1.selectbox("날씨", WEATHER_OPTS, index=_idx(WEATHER_OPTS, w), key=f"{k}_fw",
                             format_func=lambda x: WKO.get(x, "없음"))
        if w_new != w:
            if w_new is None:
                f["weather"] = None
            else:
                mine = WEATHER_ABILITY.get(to_id(by_name_global.get(my_active, {}).get("ability"))) == w_new
                f["weather"] = {"kind": w_new, "left": 5, "src": my_active if mine else None,
                                "side": "my" if mine else "opp", "ext": False, "ask": False}
        if f.get("weather"):
            f["weather"]["left"] = int(c1.number_input("날씨 남은 턴", 0, 8, int(f["weather"]["left"]), key=f"{k}_fwl"))
        t = (f.get("terrain") or {}).get("kind")
        t_new = c2.selectbox("필드", TERRAIN_OPTS, index=_idx(TERRAIN_OPTS, t), key=f"{k}_ft",
                             format_func=lambda x: TERRAIN_KO.get(x, "없음"))
        if t_new != t:
            f["terrain"] = None if t_new is None else {"kind": t_new, "left": 5, "src": None, "side": "opp",
                                                        "ext": False, "ask": False}
        if f.get("terrain"):
            f["terrain"]["left"] = int(c2.number_input("필드 남은 턴", 0, 8, int(f["terrain"]["left"]), key=f"{k}_ftl"))
        tr = c3.checkbox("트릭룸", value=bool(f.get("trickroom")), key=f"{k}_ftr")
        if tr and not f.get("trickroom"):
            f["trickroom"] = {"left": 5}
        if not tr:
            f["trickroom"] = None
        if f.get("trickroom"):
            f["trickroom"]["left"] = int(c3.number_input("트릭룸 남은 턴", 0, 5, int(f["trickroom"]["left"]),
                                                         key=f"{k}_ftrl"))
        s1, s2 = st.columns(2)
        for side, col in (("my", s1), ("opp", s2)):
            with col:
                st.markdown(f"<div class='pm-sub'><b>{_side_label(side)}</b></div>", unsafe_allow_html=True)
                cur = [c for c in SIDE_TIMED if f[side].get(c)]
                sel = st.multiselect(f"{_side_label(side)} 벽·순풍", list(SIDE_TIMED), default=cur,
                                     format_func=lambda x: COND_KO[x] + (f" ({f[side][x]['left']}턴)" if f[side].get(x) else ""),
                                     key=f"{k}_fs_{side}", label_visibility="collapsed", placeholder="벽·순풍 없음")
                for c in SIDE_TIMED:
                    if c in sel and not f[side].get(c):
                        f[side][c] = {"left": 4 if c == "tailwind" else 5, "side": side, "ext": False, "ask": False}
                    if c not in sel:
                        f[side][c] = None
                h1, h2, h3, h4 = st.columns(4)
                f[side]["stealthrock"] = h1.checkbox("스텔스록", value=bool(f[side]["stealthrock"]), key=f"{k}_sr_{side}")
                f[side]["spikes"] = int(h2.number_input("압정", 0, 3, int(f[side]["spikes"]), key=f"{k}_sp_{side}"))
                f[side]["toxicspikes"] = int(h3.number_input("독압정", 0, 2, int(f[side]["toxicspikes"]),
                                                             key=f"{k}_tsp_{side}"))
                f[side]["stickyweb"] = h4.checkbox("끈적끈적네트", value=bool(f[side]["stickyweb"]), key=f"{k}_sw_{side}")
    return f if f != (st_["field"] or empty_field()) else None


def opp_mega_forms(op) -> list:
    from common import data
    d = data()
    return [v["name"] for v in d.species.values() if v.get("isMega") and to_id(v.get("baseSpecies")) == to_id(op)]


by_name_global = {}


def render():
    global by_name_global
    game = load_game(st.session_state.get("game_id", ""))
    if not game:
        st.info("진행 중인 경기가 없어요.")
        st.button("새 경기 기록 시작", on_click=nav, args=("setup",), type="primary")
        return
    party = game["party_snapshot"]
    by_name = {s["species"]: s for s in party["sets"] if s.get("species")}
    by_name_global = by_name
    settings = load_settings()
    # ---- 수정 모드: 원래 기록을 채운 채로 n턴을 다시 보여 준다 ----
    ekey = f"edit_{game['id']}"
    edit_n = st.session_state.get(ekey)
    if edit_n and not (1 <= edit_n <= len(game["turns"])):
        edit_n = None
        st.session_state.pop(ekey, None)
    if edit_n:
        n = edit_n
        P = game["turns"][n - 1]
        st_ = current_state({**game, "turns": game["turns"][:n - 1]}, party)
    else:
        n = len(game["turns"]) + 1
        P = {}
        st_ = current_state(game, party)

    h1, h2 = st.columns([3, 2])
    h1.markdown(f"<div class='pm-h1'>{n}턴 기록</div>", unsafe_allow_html=True)
    with h1:
        stepper(2)
    with h2.expander("턴 로그 · 상대 팀 프리뷰"):
        turn_log_panel(game, st_, ekey)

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

    k = f"g{game['id']}_t{n}" if not edit_n else f"g{game['id']}_e{n}_{st.session_state.get(ekey + '_nonce', 0)}"
    me, op = st_["my_active"], st_["opp_active"]

    # ================= 1. 필드 바 =================
    field_edit = field_bar(st_, k, P, me)
    field_now = field_edit or st_["field"]
    vol = st_["vol"]
    PM, PO = P.get("my") or {}, P.get("opp") or {}

    # ================= 2. 행동 (나 | 상대) =================
    known = st_["opp_moves"].get(op, [])
    my_set = by_name[me]
    bench = [p for p in game["picks"] if p != me and p not in st_["my_fainted"]]
    col_me, col_op = st.columns(2, gap="medium")
    vol_edit = {"my": dict(vol["my"]), "opp": dict(vol["opp"])}
    with col_me:
        with st.container(border=True):
            my_max = st_["my_max"].get(me, 1)
            my_hp = st_["my_hp"].get(me, my_max)
            sleep = st_["sleep"]["my"].get(me)
            card(f"<div style='display:flex;justify-content:space-between'><b>나 · "
                 f"{ko((st_['my_mega'] == me and mega_form(my_set)) or me)}</b>"
                 f"<span class='pm-sub'>남은 {st_['my_left']}/3</span></div>{bar(my_hp, my_max, NAVY)}"
                 f"<div class='pm-sub'>HP {my_hp}/{my_max} · {STATUS_LABEL[st_['my_status'].get(me)]}"
                 f"{f' {sleep}턴째' if sleep else ''}"
                 f"{' · 랭크 ' + boost_text(st_['my_boosts'].get(me)) if st_['my_boosts'].get(me) else ''}"
                 f"{' · 도구 ' + ko(st_['items']['my'].get(me), 'items') if st_['items']['my'].get(me) else ' · 도구 없음(소모)'}"
                 f"{' · ' + _vol_text(vol['my']) if _vol_text(vol['my']) else ''}</div>")
            moves = [m for m in my_set["moves"] if m]
            if vol["my"].get("taunt"):
                moves = [m for m in moves if move_info(m).get("category") != "Status"]
                st.caption(f"도발 {vol['my']['taunt']}턴 남음 · 변화기술을 쓸 수 없어요")
            my_opts = moves + [f"교체 → {p}" for p in bench] + [NONE_ACT]
            forced = (NONE_ACT if vol["my"].get("recharge") else vol["my"].get("charge") or vol["my"].get("lock")
                      or (vol["my"].get("encore") or {}).get("move"))
            if not forced and to_id(st_["items"]["my"].get(me) or "").startswith("choice"):
                forced = st_.get("my_last_move", {}).get(me)
            p_my = (NONE_ACT if PM.get("kind") == "none" else f"교체 → {PM.get('target')}" if PM.get("kind") == "switch"
                    else PM.get("move")) if P else forced
            if forced and not P:
                st.caption(f"자동 선택: {ko_text(forced)}"
                           + (" (반동)" if forced == NONE_ACT else " (고정된 기술)"))
            my_choice = st.radio("내 행동", my_opts, index=_idx(my_opts, p_my), horizontal=True, key=f"{k}_my",
                                 format_func=ko_text)
            can_mega = bool(mega_form(my_set)) and st_["my_mega"] is None and my_choice in my_set["moves"]
            my_mega = st.checkbox("메가진화", value=bool(PM.get("mega")), key=f"{k}_mymega", disabled=not can_mega)
            my_pivot, my_pivot_hp = None, None
            if my_choice in my_set["moves"] and is_pivot(my_choice) and bench:
                q1, q2 = st.columns(2)
                pv = q1.selectbox(f"{ko(my_choice, 'moves')}(으)로 교체해 낸 포켓몬", bench + [NO_PIVOT], key=f"{k}_mypivot",
                                  index=_idx(bench + [NO_PIVOT], PM.get("pivot"), 0 if not P else len(bench)),
                                  format_func=lambda x: x if x == NO_PIVOT else ko(x))
                if pv != NO_PIVOT:
                    my_pivot = pv
                    my_pivot_hp = q2.number_input(f"들어간 {ko(me)}의 HP (최대 {my_max})", 0, my_max,
                                                  int(P.get("my_pivot_hp", my_hp)), key=f"{k}_mypivothp")
            if vol["my"].get("sub") and st.checkbox("대타출동이 사라짐", key=f"{k}_mysubgone"):
                vol_edit["my"].pop("sub", None)
    with col_op:
        with st.container(border=True):
            opp_hp = st_["opp_hp"].get(op, 100)
            sleep_o = st_["sleep"]["opp"].get(op)
            card(f"<div style='display:flex;justify-content:space-between'><b>상대 · {ko(op)}"
                 f"{' (메가)' if st_['opp_mega'] == op else ''}</b><span class='pm-sub'>남은 {st_['opp_left']}/3</span></div>"
                 f"{bar(opp_hp, 100, ORANGE)}<div class='pm-sub'>HP {opp_hp}% · {STATUS_LABEL[st_['opp_status'].get(op)]}"
                 f"{f' {sleep_o}턴째' if sleep_o else ''}"
                 f"{' · 랭크 ' + boost_text(st_['opp_boosts'].get(op)) if st_['opp_boosts'].get(op) else ''}"
                 f"{' · 도구 ' + ko(st_['items']['opp'].get(op), 'items') if st_['items']['opp'].get(op) else ''}"
                 f"{' · ' + _vol_text(vol['opp']) if _vol_text(vol['opp']) else ''}</div>")
            opp_opts = known + ["처음 보는 기술", "교체", NONE_ACT]
            forced_o = (NONE_ACT if vol["opp"].get("recharge") else vol["opp"].get("charge") or vol["opp"].get("lock")
                        or (vol["opp"].get("encore") or {}).get("move"))
            p_opp = (None if not P else NONE_ACT if PO.get("kind") == "none" else "교체" if PO.get("kind") == "switch"
                     else PO.get("move") if PO.get("move") in known else "처음 보는 기술") if P else forced_o
            opp_choice = st.radio("상대 행동", opp_opts, index=_idx(opp_opts, p_opp), horizontal=True, key=f"{k}_opp",
                                  format_func=ko_text)
            opp_move, opp_target = None, None
            if opp_choice == "처음 보는 기술":
                new_opts = [""] + learnset_names(op)
                opp_move = st.selectbox("상대가 쓴 기술", new_opts, key=f"{k}_oppnew", index=_idx(new_opts, PO.get("move")),
                                        format_func=lambda x: ko(x, "moves") if x else "기술 선택")
            elif opp_choice == "교체":
                cands = [p for p in game["opp_preview"] if p != op and p not in st_["opp_fainted"]]
                opp_target = st.selectbox("상대가 교체해 낸 포켓몬", cands, key=f"{k}_oppsw",
                                          index=_idx(cands, PO.get("target")), format_func=ko)
            elif opp_choice != NONE_ACT:
                opp_move = opp_choice
            can_omega = has_mega(op) and st_["opp_mega"] is None and bool(opp_move)
            opp_mega = st.checkbox("상대 메가진화", value=bool(PO.get("mega")), key=f"{k}_oppmega", disabled=not can_omega)
            mega_form_opp = None
            if opp_mega and can_omega:
                forms = opp_mega_forms(op)
                if len(forms) > 1:
                    mega_form_opp = st.selectbox("어느 메가진화인가요?", forms, key=f"{k}_omegaform",
                                                 index=_idx(forms, PO.get("mega_form")), format_func=ko)
                elif forms:
                    mega_form_opp = forms[0]
            opp_pivot, opp_pivot_hp = None, None
            opp_bench = [p for p in game["opp_preview"] if p != op and p not in st_["opp_fainted"]]
            if opp_move and is_pivot(opp_move) and st_["opp_left"] > 1:
                q1, q2 = st.columns(2)
                pv = q1.selectbox(f"상대가 {ko(opp_move, 'moves')}(으)로 교체해 낸 포켓몬", opp_bench + [NO_PIVOT],
                                  key=f"{k}_opppivot",
                                  index=_idx(opp_bench + [NO_PIVOT], PO.get("pivot"), 0 if not P else len(opp_bench)),
                                  format_func=lambda x: x if x == NO_PIVOT else ko(x))
                if pv != NO_PIVOT:
                    opp_pivot = pv
                    opp_pivot_hp = q2.number_input(f"들어간 상대 {ko(op)}의 HP (%)", 0, 100,
                                                   int(P.get("opp_pivot_hp", opp_hp)), key=f"{k}_opppivothp")
            if vol["opp"].get("sub") and st.checkbox("상대 대타출동이 사라짐", key=f"{k}_oppsubgone"):
                vol_edit["opp"].pop("sub", None)

    my_act = ({"kind": "none"} if my_choice == NONE_ACT else
              {"kind": "switch", "target": my_choice.split("→ ")[1]} if my_choice.startswith("교체") else
              {"kind": "move", "move": my_choice, "mega": bool(my_mega and can_mega)})
    if my_pivot:
        my_act["pivot"] = my_pivot
    opp_act = ({"kind": "none"} if opp_choice == NONE_ACT else
               {"kind": "switch", "target": opp_target} if opp_choice == "교체" else
               {"kind": "move", "move": opp_move, "mega": bool(opp_mega and can_omega)})
    if opp_pivot:
        opp_act["pivot"] = opp_pivot
    if mega_form_opp and opp_act.get("mega"):
        opp_act["mega_form"] = mega_form_opp

    # ================= 3. 행동 순서 =================
    with st.container(border=True):
        auto = suggest_order(my_act, opp_act) if settings.get("auto_order", True) else None
        if auto is None and my_act["kind"] == "move" and opp_act["kind"] == "move" and opp_act.get("move"):
            pm = move_info(my_act["move"]).get("priority", 0)
            first = st.radio(f"행동 순서 — {ko(my_act['move'])}와(과) {ko(opp_act['move'])}은(는) 둘 다 우선도 {pm}. "
                             "누가 먼저 움직였나요?", ["내가 먼저", "상대가 먼저"], horizontal=True, key=f"{k}_first",
                             index=1 if P.get("first") == "opp" else 0)
            first = "me" if first == "내가 먼저" else "opp"
        else:
            first = auto or "me"
            st.caption(f"행동 순서: {'내가' if first == 'me' else '상대가'} 먼저 (일반 교체는 항상 먼저, 우선도가 다르면 자동)")

    after_me = my_act["target"] if my_act["kind"] == "switch" else (my_pivot or me)
    after_op = opp_act["target"] if opp_act["kind"] == "switch" and opp_act.get("target") else (opp_pivot or op)

    # 지금까지 입력으로 자동 처리 미리 계산 (턴 결과 칸의 값은 이전 실행에서 입력된 값을 쓴다)
    ss = st.session_state
    draft = {"turn": n, "my": my_act, "opp": opp_act, "first": first,
             "my_hp": ss.get(ss.get(f"{k}_myhp_key", f"{k}_myhp")),
             "opp_hp": ss.get(ss.get(f"{k}_opphp_key", f"{k}_opphp")),
             "my_faint": bool(ss.get(f"{k}_myf")) or ss.get(ss.get(f"{k}_myhp_key", f"{k}_myhp")) == 0,
             "opp_faint": bool(ss.get(f"{k}_oppf")) or ss.get(ss.get(f"{k}_opphp_key", f"{k}_opphp")) == 0,
             "my_status": st_["my_status"].get(me), "opp_status": st_["opp_status"].get(op),
             "luck": [x for x in ("my_crit", "opp_crit", "my_miss", "opp_miss") if ss.get(f"{k}_{x}")]}
    if my_pivot:
        draft["my_pivot_hp"] = my_pivot_hp
    if opp_pivot:
        draft["opp_pivot_hp"] = opp_pivot_hp
    vol_start = vol_edit if vol_edit != vol else None
    pre = preview_turn(game, party, draft, st_, field_start=field_now, vol_start=vol_edit)

    # 랭크·운·드러난 정보 (행동 칸 아래, 양쪽)
    def carried(who, before, after, pivot_move):
        cur = st_[f"{who}_boosts"]
        if after == before or (pivot_move and to_id(pivot_move) == "batonpass"):
            return dict(cur.get(before, {}))
        return {}
    carry_me = carried("my", me, after_me, my_act.get("move") if my_pivot else None)
    carry_op = carried("opp", op, after_op, opp_act.get("move") if opp_pivot else None)

    def with_auto(carry, side, mon):
        out = dict(carry)
        for stt, dv in (pre.boosts[side].get(mon) or {}).items():
            out[stt] = max(-6, min(6, out.get(stt, 0) + dv))
        return {a: b for a, b in out.items() if b}
    auto_me, auto_op = with_auto(carry_me, "my", after_me), with_auto(carry_op, "opp", after_op)
    my_boosts, opp_boosts = dict(auto_me), dict(auto_op)
    luck, opp_item, opp_ability = [], "", ""
    d1, d2 = st.columns(2, gap="medium")
    for who, side, col, store, base_b, mon in (("내", "my", d1, my_boosts, auto_me, after_me),
                                               ("상대", "opp", d2, opp_boosts, auto_op, after_op)):
        with col:
            shown = {**base_b, **(P.get(f"{side}_boosts") or {})} if P.get(f"{side}_boosts") else base_b
            tag = abs(hash(str(sorted(shown.items())))) % 10000
            st.markdown(f"<div class='pm-sub'>{who} {ko(mon)} 랭크 (턴 후)</div>", unsafe_allow_html=True)
            bc = st.columns(5)
            for j, stat in enumerate(BOOST_STATS):
                store[stat] = int(bc[j].number_input({"atk": "공격", "def": "방어", "spa": "특공", "spd": "특방", "spe": "스피드"}[stat], -6, 6, int(shown.get(stat, 0)),
                                                     key=f"{k}_{side}b_{stat}_{mon}_{tag}"))
            l1, l2 = st.columns(2)
            if l1.checkbox(f"{who} 공격 급소", value=f"{side}_crit" in (P.get("luck") or []), key=f"{k}_{side}_crit"):
                luck.append(f"{side}_crit")
            if l2.checkbox(f"{who} 공격 빗나감", value=f"{side}_miss" in (P.get("luck") or []), key=f"{k}_{side}_miss"):
                luck.append(f"{side}_miss")
            if side == "opp":
                i1, i2 = st.columns(2)
                item_opts = [""] + all_items()
                opp_item = i1.selectbox("드러난 상대 도구", item_opts, key=f"{k}_oitem", index=_idx(item_opts, P.get("opp_item", "")),
                                        format_func=lambda x: ko(x, "items") if x else "모름")
                opp_abils = ko_sorted((species_info(after_op) or {}).get("abilities", []), "abilities")
                opp_ability = i2.selectbox("드러난 상대 특성", [""] + opp_abils, key=f"{k}_oabil",
                                           index=_idx([""] + opp_abils, P.get("opp_ability", "")),
                                           format_func=lambda x: ko(x, "abilities") if x else "모름")

    def next_chain(who, cands, key_base, label, fmt):
        """기절 뒤 나온 포켓몬 고르기. 설치기술 피해로 등장하자마자 기절하면 이어서 낸 포켓몬을 또 묻는다.
        반환: (설치기술로 바로 기절한 포켓몬 목록, 최종으로 남은 포켓몬 또는 None)"""
        prev = list(P.get(f"{who}_hazard_ko") or []) + [P.get(f"{who}_next")] if P else []
        chain, remaining, i = [], list(cands), 0
        while remaining:
            pick = st.selectbox(label if i == 0 else "이어서 낸 포켓몬", remaining, key=key_base + (f"_{i}" if i else ""),
                                format_func=fmt, index=_idx(remaining, prev[i] if i < len(prev) else None))
            mx = st_["my_max"].get(pick, 1) if who == "my" else 100
            cur = st_[f"{who}_hp"].get(pick, mx)
            loss = entry_loss(party, pre.items, pre.field, who, pick, mx)
            if loss <= 0:
                return chain, pick
            unit = "" if who == "my" else "%"
            if who == "my":
                dies = loss >= cur
            else:
                dies = st.checkbox(f"상대 {ko(pick)}이(가) 설치기술 피해로 나오자마자 기절함",
                                   value=(pick in prev[:-1]) if P else loss >= cur, key=f"{key_base}_hz{i}_{pick}",
                                   help=f"예상 피해 {loss}% · 현재 HP {cur}%")
            if not dies:
                st.caption(f"설치기술 피해 −{loss}{unit} → 다음 턴 HP {max(1, cur - loss)}{unit}")
                return chain, pick
            st.markdown(f"<div class='pm-note'>⚠ {'플레이어님의' if who == 'my' else '상대'} {ko(pick)}이(가) "
                        f"설치기술 피해({loss}{unit} ≥ HP {cur}{unit})로 나오자마자 기절해요</div>", unsafe_allow_html=True)
            chain.append(pick)
            remaining.remove(pick)
            i += 1
        return chain, None

    # ================= 4. 턴 결과 (나 | 상대) =================
    r1, r2 = st.columns(2, gap="medium")
    my_drag = my_drag_hp = opp_drag = opp_drag_hp = None
    with r1:
        with st.container(border=True):
            st.markdown("<div class='pm-sub'><b>턴 후 · 나</b></div>", unsafe_allow_html=True)
            my_bench_now = [p for p in game["picks"] if p != after_me and p not in st_["my_fainted"]
                            and not (p == me and my_pivot and my_pivot_hp == 0)]
            if my_bench_now and st.checkbox(
                    "내 포켓몬이 강제로 교체됨" + (" (상대 기술)" if forces_switch(opp_act.get("move")) else ""),
                    value=bool(P.get("my_dragged")) if P else forces_switch(opp_act.get("move")), key=f"{k}_mydrag_on",
                    help="드래곤테일·배대뒤치기·울부짖기·날려버리기, 상대 레드카드, 내 탈출버튼 등"):
                g1, g2 = st.columns(2)
                my_drag = g1.selectbox("강제로 나온 내 포켓몬", my_bench_now, key=f"{k}_mydrag", format_func=ko,
                                       index=_idx(my_bench_now, P.get("my_dragged")))
                d_max = st_["my_max"].get(after_me, 1)
                my_drag_hp = g2.number_input(f"밀려난 {ko(after_me)}의 HP", 0, d_max,
                                             int(P.get("my_dragged_hp", st_["my_hp"].get(after_me, d_max))), key=f"{k}_mydraghp")
            drag_out_me = after_me
            after_me2 = my_drag or after_me
            a_max = st_["my_max"].get(after_me2, 1)
            p_my_hp = (0 if P.get("my_faint") else P.get("my_hp")) if P else None
            c1, c2 = st.columns(2)
            # 이번 턴에 나온 포켓몬이면 설치기술 피해를 미리 뺀 값을 기본값으로
            my_loss = sum(int(a_max * e["frac"]) for e in pre.entry
                          if e["side"] == "my" and e["mon"] == after_me2 and e["phase"] != "faint")
            my_hp_key = f"{k}_myhp" + (f"_h{after_me2}{my_loss}" if my_loss else "")
            ss[f"{k}_myhp_key"] = my_hp_key
            my_hp_new = c1.number_input(f"HP ({ko(after_me2)}, 최대 {a_max})", 0, a_max,
                                        int(min(a_max, p_my_hp if p_my_hp is not None else
                                                max(0, st_["my_hp"].get(after_me2, a_max) - my_loss))),
                                        key=my_hp_key,
                                        help=f"설치기술 피해 {my_loss}을(를) 뺀 값이 기본값이에요" if my_loss else None)
            auto_ms = pre.status["my"].get(after_me2)
            cur_ms = P.get("my_status") if P else (auto_ms or st_["my_status"].get(after_me2))
            cur_ms = cur_ms if cur_ms in STATUS_OPTIONS else None
            my_status = c2.selectbox("상태이상", STATUS_OPTIONS, index=STATUS_OPTIONS.index(cur_ms),
                                     format_func=lambda x: STATUS_LABEL[x], key=f"{k}_myst_{auto_ms}")
            if int(my_hp_new) == 0:
                st.checkbox("기절 (HP 0 → 자동)", value=True, disabled=True, key=f"{k}_myf_auto")
                my_faint = True
            else:
                my_faint = st.checkbox("기절", value=bool(P.get("my_faint")), key=f"{k}_myf")
            my_next = None
            alive_after = [p for p in game["picks"] if p != after_me2 and p not in st_["my_fainted"]
                           and not (p == me and my_pivot and my_pivot_hp == 0)
                           and not (p == drag_out_me and my_drag and my_drag_hp == 0)]
            my_hz_ko = []
            if my_faint and alive_after:
                my_hz_ko, my_next = next_chain("my", alive_after, f"{k}_mynext", "다음에 낸 포켓몬", ko)
    with r2:
        with st.container(border=True):
            st.markdown("<div class='pm-sub'><b>턴 후 · 상대</b></div>", unsafe_allow_html=True)
            opp_bench_now = [p for p in game["opp_preview"] if p != after_op and p not in st_["opp_fainted"]
                             and not (p == op and opp_pivot and opp_pivot_hp == 0)]
            if st_["opp_left"] > 1 and st.checkbox(
                    "상대 포켓몬이 강제로 교체됨" + (" (내 기술)" if forces_switch(my_act.get("move")) else ""),
                    value=bool(P.get("opp_dragged")) if P else forces_switch(my_act.get("move")), key=f"{k}_oppdrag_on",
                    help="드래곤테일·배대뒤치기·울부짖기·날려버리기, 내 레드카드, 상대 탈출버튼 등"):
                g1, g2 = st.columns(2)
                opp_drag = g1.selectbox("강제로 나온 상대 포켓몬", opp_bench_now, key=f"{k}_oppdrag",
                                        index=_idx(opp_bench_now, P.get("opp_dragged")), format_func=ko)
                opp_drag_hp = g2.number_input(f"밀려난 상대 {ko(after_op)}의 HP (%)", 0, 100,
                                              int(P.get("opp_dragged_hp", st_["opp_hp"].get(after_op, 100))), key=f"{k}_oppdraghp")
            drag_out_op = after_op
            after_op2 = opp_drag or after_op
            p_opp_hp = (0 if P.get("opp_faint") else P.get("opp_hp")) if P else None
            c1, c2 = st.columns(2)
            opp_loss = sum(round(100 * e["frac"]) for e in pre.entry
                           if e["side"] == "opp" and e["mon"] == after_op2 and e["phase"] != "faint")
            opp_hp_key = f"{k}_opphp" + (f"_h{after_op2}{opp_loss}" if opp_loss else "")
            ss[f"{k}_opphp_key"] = opp_hp_key
            opp_hp_new = c1.number_input(f"HP % ({ko(after_op2)})", 0, 100,
                                         int(p_opp_hp if p_opp_hp is not None else
                                             max(0, st_["opp_hp"].get(after_op2, 100) - opp_loss)),
                                         key=opp_hp_key,
                                         help=f"설치기술 피해 {opp_loss}%를 뺀 값이 기본값이에요" if opp_loss else None)
            auto_os = pre.status["opp"].get(after_op2)
            cur_os = P.get("opp_status") if P else (auto_os or st_["opp_status"].get(after_op2))
            cur_os = cur_os if cur_os in STATUS_OPTIONS else None
            opp_status = c2.selectbox("상태이상", STATUS_OPTIONS, index=STATUS_OPTIONS.index(cur_os),
                                      format_func=lambda x: STATUS_LABEL[x], key=f"{k}_oppst_{auto_os}")
            if int(opp_hp_new) == 0:
                st.checkbox("기절 (HP 0 → 자동)", value=True, disabled=True, key=f"{k}_oppf_auto")
                opp_faint = True
            else:
                opp_faint = st.checkbox("기절", value=bool(P.get("opp_faint")), key=f"{k}_oppf")
            opp_next = None
            opp_cands = [p for p in game["opp_preview"] if p != after_op2 and p not in st_["opp_fainted"]
                         and not (p == op and opp_pivot and opp_pivot_hp == 0)
                         and not (p == drag_out_op and opp_drag and opp_drag_hp == 0)]
            opp_hz_ko = []
            if opp_faint and st_["opp_left"] > 1:
                seen = set(st_["opp_seen"])
                opp_hz_ko, opp_next = next_chain(
                    "opp", opp_cands, f"{k}_oppnext", "상대가 다음에 낸 포켓몬",
                    lambda p: ko(p) + ("" if p in seen else f" (팀 프리뷰 {game['opp_preview'].index(p) + 1}번)"))

    # ================= 5. 자동 반영 미리보기 + 저장 =================
    if pre.notes:
        st.markdown("<div class='pm-note'>🪄 저장하면 자동으로 반영돼요: " + " · ".join(ko_text(x) for x in pre.notes)
                    + "</div>", unsafe_allow_html=True)
    problems = []
    if opp_choice == "처음 보는 기술" and not opp_move:
        problems.append("상대가 쓴 기술을 골라 주세요.")
    if opp_faint and st_["opp_left"] > 1 and not opp_next and not opp_hz_ko:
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
        if my_hz_ko:
            turn["my_hazard_ko"] = my_hz_ko
        if opp_hz_ko:
            turn["opp_hazard_ko"] = opp_hz_ko
        if my_pivot:
            turn["my_pivot_hp"] = int(my_pivot_hp)
        if opp_pivot:
            turn["opp_pivot_hp"] = int(opp_pivot_hp)
        if my_drag:
            turn["my_dragged"], turn["my_dragged_hp"] = my_drag, int(my_drag_hp)
        if opp_drag:
            turn["opp_dragged"], turn["opp_dragged_hp"] = opp_drag, int(opp_drag_hp)
        if field_edit:
            turn["field_start"] = field_edit
            # 상대 날씨·벽이 연장됐다고 답했으면 깐 포켓몬의 지속 도구 확정
            for key in ("weather", "terrain"):
                slot = field_edit.get(key) or {}
                if slot.get("asked") and slot.get("src") and not (st_["field"].get(key) or {}).get("asked"):
                    item = (WEATHER_ROCK.get(slot["kind"]) if key == "weather" else "terrainextender")
                    turn.setdefault("items_start", {"my": {}, "opp": {}})["opp"][slot["src"]] = \
                        {"heatrock": "Heat Rock", "damprock": "Damp Rock", "smoothrock": "Smooth Rock",
                         "icyrock": "Icy Rock", "terrainextender": "Terrain Extender"}[item]
        if vol_start:
            turn["vol_start"] = vol_start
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
        elif _same_turn(turn, P):
            st.session_state.pop(ekey, None)
            st.rerun()
        elif n == len(game["turns"]):
            _apply_edit(game, n, turn)
            save_game(game)
            st.session_state.pop(ekey, None)
            st.rerun()
        else:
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
        with st.expander("경기 종료 (항복 · 시간 초과)"):
            st.caption("한쪽 포켓몬 3마리가 모두 기절하면 자동으로 종료돼요. 항복한 경기는 항복 직전 턴까지만 평가해요.")
            e1, e2, e3 = st.columns(3)
            if e1.button("내가 항복", use_container_width=True, disabled=n == 1):
                finish(game, "opp", "내가 항복")
                st.rerun()
            if e2.button("상대가 항복", use_container_width=True, disabled=n == 1):
                finish(game, "me", "상대가 항복")
                st.rerun()
            w = e3.radio("시간 초과 결과", ["승리", "패배"], key=f"{k}_timeout", horizontal=True)
            if e3.button("시간 초과로 종료", use_container_width=True, disabled=n == 1):
                finish(game, "me" if w == "승리" else "opp", "시간 초과")
                st.rerun()


def turn_log_panel(game, st_, ekey):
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
    st.markdown("<div class='pm-sub' style='margin-top:10px'><b>상대 팀 프리뷰</b></div>", unsafe_allow_html=True)
    for p in game["opp_preview"]:
        state = "기절" if p in st_["opp_fainted"] else ("등장" if p in st_["opp_seen"] else "미등장")
        moves = ", ".join(ko(m, "moves") for m in st_["opp_moves"].get(p, [])) or "-"
        color = MUTED if state == "미등장" else (ORANGE if state == "기절" else NAVY)
        st.markdown(f"<div class='pm-row'><div><b>{ko(p)}</b><div class='pm-sub'>{moves}</div></div>"
                    f"<span class='pm-badge' style='color:{color}'>{state}</span></div>", unsafe_allow_html=True)
