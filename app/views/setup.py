"""2-1. 게임 정보 입력 — 경기 준비 (내 파티, 상대 팀 프리뷰 6마리, 내 선출 3마리·선봉)."""
from datetime import datetime

import streamlit as st

from common import REGULATION, card, ko, ko_text, legal_species, load_parties, nav, new_id, save_game
from manual.record import validate_party


def stepper(active: int):
    names = ["경기 준비", "턴 기록", "종료 · 분석"]
    html = "".join(f"<span class='pm-step {'on' if i + 1 <= active else ''}'><span class='n'>{i + 1}</span>{n}</span>"
                   for i, n in enumerate(names))
    st.markdown(f"<div style='margin: 4px 0 14px 0'>{html}</div>", unsafe_allow_html=True)


def render():
    st.markdown("<div class='pm-h1'>새 경기 기록</div>", unsafe_allow_html=True)
    stepper(1)
    parties = load_parties()
    if not parties:
        card("<div class='pm-h2'>먼저 내 파티를 저장해 주세요</div><div class='pm-sub'>경기 기록에는 내 파티 6마리의 기술·도구·"
             "능력 포인트가 필요해요.</div>")
        st.button("내 파티로 가기", on_click=nav, args=("party",), type="primary")
        return

    c1, c2 = st.columns(2)
    party = c1.selectbox("사용할 내 파티", parties, format_func=lambda p: f"{p['name']} ({p.get('regulation', REGULATION)})")
    c2.radio("기록 시점", ["경기 중 실시간 기록", "경기 후 몰아서 기록"], horizontal=True, key="rec_mode")
    issues = validate_party(party["sets"])
    if issues:
        st.warning("이 파티는 규칙 검사를 통과하지 못했어요: " + ko_text(issues[0]))

    st.markdown("<div class='pm-h2' style='margin-top:10px'>상대 팀 프리뷰 (6마리)</div>", unsafe_allow_html=True)
    st.markdown("<div class='pm-sub'>선출 화면에 공개된 상대 포켓몬을 입력하세요. 상대가 실제로 낸 3마리는 경기 중 등장할 때 "
                "표시됩니다.</div>", unsafe_allow_html=True)
    names = [""] + legal_species()
    oc = st.columns(6)
    opp = []
    for i in range(6):
        opp.append(oc[i].selectbox(f"상대 {i + 1}", names, key=f"opp_{i}",
                                   format_func=lambda x: ko(x, "species") if x else "-"))

    st.markdown("<div class='pm-h2' style='margin-top:14px'>내 선출 3마리 · 선봉</div>", unsafe_allow_html=True)
    st.markdown("<div class='pm-sub'>누른 순서대로 1·2·3번이 되고, 1번이 선봉입니다.</div>", unsafe_allow_html=True)
    mine = [s["species"] for s in party["sets"] if s.get("species")]
    picks = st.multiselect("선출", mine, max_selections=3, key="picks", label_visibility="collapsed",
                           format_func=lambda x: ko(x, "species"))
    st.caption(f"{len(picks)} / 3 선택" + (f" · 선봉: {ko(picks[0])}" if picks else ""))

    opp_filled = [o for o in opp if o]
    lead = st.selectbox("상대 선봉 (경기 시작 때 나온 포켓몬)", [""] + opp_filled, key="opp_lead",
                        format_func=lambda x: ko(x, "species") if x else "-")

    ready = len(picks) == 3 and len(opp_filled) == 6 and len(set(opp_filled)) == 6 and lead
    if not ready:
        st.caption("상대 6마리, 내 선출 3마리, 상대 선봉을 모두 입력하면 시작할 수 있어요.")
    b1, b2 = st.columns([1, 2])
    b1.button("취소하고 홈으로", on_click=nav, args=("home",), use_container_width=True)
    if b2.button("경기 시작 — 1턴 기록하기", type="primary", disabled=not ready, use_container_width=True):
        game = {"id": new_id(), "created": datetime.now().isoformat(timespec="seconds"), "status": "in_progress",
                "regulation": REGULATION, "party_id": party["id"], "party_name": party["name"],
                "party_snapshot": party, "picks": picks, "opp_preview": opp_filled, "opp_lead": lead,
                "turns": [], "end": None, "review": None}
        save_game(game)
        nav("turn", game_id=game["id"])
        st.rerun()
