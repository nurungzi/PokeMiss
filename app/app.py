"""PokeMiss — 포켓몬 챔피언스 싱글 배틀 복기 코치.

포켓몬 챔피언스는 배틀 로그를 제공하지 않으므로, 턴마다 양측 행동·HP를 직접 기록하고
그 기록을 평가 모델(휴리스틱 + DQN 합의)로 분석한다.

실행 (프로젝트 폴더에서, 가상환경 켠 상태):
    streamlit run app/app.py
"""
import streamlit as st

st.set_page_config(page_title="PokeMiss — 배틀 복기 코치", page_icon="🎯", layout="wide")

from common import REGULATION, current_model, inject_css, nav  # noqa: E402
from views import history, home, party, report, settings, setup, turn  # noqa: E402

PAGES = {"home": home, "party": party, "setup": setup, "turn": turn, "report": report, "history": history,
         "settings": settings}
MENU = [("home", "홈"), ("party", "내 파티"), ("setup", "새 경기 기록"), ("history", "이전 게임"), ("settings", "설정")]

inject_css()
page = st.session_state.setdefault("page", "home")

with st.sidebar:
    st.markdown("<div class='pm-logo'>Poke<b>Miss</b></div><div class='pm-sub'>배틀 복기 코치</div>",
                unsafe_allow_html=True)
    st.write("")
    active = "setup" if page in ("turn",) else ("history" if page == "report" else page)
    for key, label in MENU:
        st.button(label, key=f"nav_{key}", on_click=nav, args=(key,), use_container_width=True,
                  type="primary" if key == active else "secondary")
    st.markdown(f"<div style='margin-top:18px'><span class='pm-chip'>{REGULATION} · 분석 모델 {current_model()}</span></div>",
                unsafe_allow_html=True)

PAGES.get(page, home).render()
