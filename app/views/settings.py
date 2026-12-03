"""5. 설정 — LLM 해설(BYOK), 분석 모델, 입력 편의, 백업, 닉네임."""
import json

import streamlit as st

from common import (USER_DIR, apply_theme, card, current_model, load_games, load_parties, load_settings, save_game,
                    save_parties, save_settings, theme_mode)

THEMES = {"light": "라이트 모드", "dark": "다크 모드"}

PROVIDERS = ["Claude (Anthropic)", "OpenAI", "Gemini"]


def render():
    s = load_settings()
    st.markdown("<div class='pm-h1'>설정</div>", unsafe_allow_html=True)
    left, right = st.columns(2, gap="large")

    with left:
        st.markdown("<div class='pm-h2'>LLM 해설 (선택)</div>", unsafe_allow_html=True)
        card("<div class='pm-sub'>API 키를 등록하면 템플릿 해설을 LLM이 자연스러운 문장으로 다듬어 줘요. 키는 이 PC의 "
             "data/user/settings.json에만 저장되고 외부로 전송되지 않아요. (해설 연결은 다음 버전에서 지원)</div>")
        prov = st.selectbox("제공자", PROVIDERS, index=PROVIDERS.index(s["llm_provider"]) if s.get("llm_provider") in PROVIDERS else 0)
        key = st.text_input("API 키", value=s.get("llm_key", ""), type="password")

        st.markdown("<div class='pm-h2' style='margin-top:16px'>분석 모델</div>", unsafe_allow_html=True)
        card(f"<div><b>{current_model() or '모델 없음'}</b> <span class='pm-sub'>· 항상 최신 모델로 분석해요</span></div>"
             "<div class='pm-sub' style='margin-top:4px'>새 모델이 models 폴더에 추가되면 자동으로 바뀌어요. 이전 경기는 "
             "리포트의 '최신 모델로 다시 분석'으로 다시 평가할 수 있어요. 휴리스틱과 DQN이 모두 다른 수를 추천할 때만 "
             "'결정적인 실수'로 표시해요.</div>")
        st.selectbox("언어", ["한국어", "English (추후 지원)"], disabled=True)

    with right:
        st.markdown("<div class='pm-h2'>화면</div>", unsafe_allow_html=True)
        cur_theme = theme_mode()
        theme = st.radio("테마", list(THEMES), index=list(THEMES).index(cur_theme), format_func=THEMES.get,
                         horizontal=True)
        if theme != cur_theme:
            s["theme"] = theme
            save_settings(s)
            apply_theme(theme)
            st.rerun()

        st.markdown("<div class='pm-h2' style='margin-top:16px'>입력 편의</div>", unsafe_allow_html=True)
        nick = st.text_input("닉네임", value=s.get("nickname", "나"))
        quick = st.toggle("빠른 입력 모드 (선택 입력 숨기기)", value=s.get("quick_mode", False))
        auto = st.toggle("행동 순서 자동 제안 (교체·우선도)", value=s.get("auto_order", True))

        if st.button("설정 저장", type="primary"):
            s.update({"llm_provider": prov, "llm_key": key, "nickname": nick or "나",
                      "quick_mode": quick, "auto_order": auto})
            save_settings(s)
            st.success("저장했어요.")

        st.markdown("<div class='pm-h2' style='margin-top:16px'>백업</div>", unsafe_allow_html=True)
        backup = {"parties": load_parties(), "games": load_games()}
        st.download_button("파티·경기 기록 백업 (JSON)", json.dumps(backup, ensure_ascii=False, indent=1),
                           file_name="pokemiss_backup.json", mime="application/json")
        up = st.file_uploader("백업 불러오기", type=["json"])
        if up is not None and st.button("불러오기"):
            try:
                data = json.loads(up.getvalue().decode("utf-8"))
                old = {p["id"]: p for p in load_parties()}
                old.update({p["id"]: p for p in data.get("parties", [])})
                save_parties(list(old.values()))
                for g in data.get("games", []):
                    save_game(g)
                st.success(f"파티 {len(data.get('parties', []))}개, 경기 {len(data.get('games', []))}개를 불러왔어요.")
            except Exception as e:
                st.error(f"백업 파일을 읽지 못했어요: {e}")
        st.caption(f"저장 위치: {USER_DIR}")
