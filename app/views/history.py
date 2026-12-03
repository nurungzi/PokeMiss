"""4. 이전 게임 — 경기 목록, 필터, 누적 실수 유형, 내보내기."""
import json

import streamlit as st

from common import WARN, WARN_BG, card, delete_game, fmt_date, ko, load_games, load_parties, nav, result_badge
from views.home import mistake_count, mistake_types, opp_names, type_bars


def _result(g):
    if g.get("status") != "done":
        return "기록 중"
    return (g.get("review") or {}).get("result") or ("승리" if (g.get("end") or {}).get("winner") == "me" else "패배")


def render():
    st.markdown("<div class='pm-h1'>이전 게임</div>", unsafe_allow_html=True)
    games = load_games()
    if not games:
        st.info("아직 기록한 경기가 없어요.")
        st.button("새 경기 기록 시작", type="primary", on_click=nav, args=("setup",))
        return

    f1, f2, f3 = st.columns(3)
    res = f1.selectbox("결과", ["전체", "승리", "패배", "기록 중"])
    parties = ["전체"] + sorted({g["party_name"] for g in games})
    pf = f2.selectbox("파티", parties)
    q = f3.text_input("상대 포켓몬 검색", placeholder="예: 한카리아스")
    rows = [g for g in games if (res == "전체" or _result(g) == res) and (pf == "전체" or g["party_name"] == pf)
            and (not q or q.lower() in " ".join(g.get("opp_preview", []) + [ko(x) for x in g.get("opp_preview", [])]).lower())]

    done = [g for g in rows if g.get("status") == "done"]
    wins = sum(1 for g in done if _result(g) == "승리")
    cols = st.columns(4)
    for c, (l, v) in zip(cols, [("경기 수", len(rows)), ("승률", f"{100 * wins / len(done):.0f}%" if done else "-"),
                                ("평균 턴", f"{sum(len(g['turns']) for g in done) / len(done):.1f}" if done else "-"),
                                ("경기당 실수 턴", f"{sum(mistake_count(g) for g in done) / len(done):.1f}" if done else "-")]):
        c.markdown(f"<div class='pm-stat'><div class='l'>{l}</div><div class='v'>{v}</div></div>", unsafe_allow_html=True)
    st.write("")

    left, right = st.columns([2, 1], gap="large")
    with left:
        hdr = st.columns([1, 3.2, 1, 1, 1.3])
        for c, t in zip(hdr, ["결과", "상대 · 파티", "턴", "실수 턴", ""]):
            c.markdown(f"<span class='pm-sub'><b>{t}</b></span>", unsafe_allow_html=True)
        for g in rows:
            c = st.columns([1, 3.2, 1, 1, 1.3])
            r = _result(g)
            c[0].markdown(result_badge(r) if r != "기록 중" else
                          f"<span class='pm-badge' style='background:{WARN_BG};color:{WARN}'>기록 중</span>",
                          unsafe_allow_html=True)
            c[1].markdown(f"<b>vs {opp_names(g)}</b><div class='pm-sub'>{fmt_date(g['created'])} · {g['party_name']}</div>",
                          unsafe_allow_html=True)
            c[2].write(len(g["turns"]))
            c[3].write(mistake_count(g) if r != "기록 중" else "-")
            if r == "기록 중":
                c[4].button("이어서", key=f"h_{g['id']}", on_click=nav, args=("turn",), kwargs={"game_id": g["id"]})
            else:
                c[4].button("리포트", key=f"h_{g['id']}", on_click=nav, args=("report",), kwargs={"game_id": g["id"]})

    with right:
        st.markdown("<div class='pm-h2'>누적 실수 유형</div>", unsafe_allow_html=True)
        type_bars(mistake_types(done), top=8)
        st.download_button("기록 내보내기 (JSON)", json.dumps(rows, ensure_ascii=False, indent=1),
                           file_name="pokemiss_games.json", mime="application/json", use_container_width=True)
        with st.expander("경기 삭제"):
            target = st.selectbox("삭제할 경기", [g["id"] for g in rows],
                                  format_func=lambda i: next(f"{fmt_date(g['created'])} vs {opp_names(g)}"
                                                             for g in rows if g["id"] == i))
            if st.button("삭제", type="secondary"):
                delete_game(target)
                st.rerun()
