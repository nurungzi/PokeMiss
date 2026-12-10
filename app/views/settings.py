"""5. 설정 — LLM 해설(BYOK), 분석 모델, 입력 편의, 백업, 닉네임."""
import json

import streamlit as st

from common import (USER_DIR, apply_theme, card, current_model, load_games, load_parties, load_settings, save_game,
                    save_parties, save_settings, theme_mode)

THEMES = {"light": "라이트 모드", "dark": "다크 모드"}

from llm.explain import PROVIDERS, LLMError, test_connection  # noqa: E402
from llm.secret import delete_key, get_key, masked, set_key, storage_name  # noqa: E402

OLD_NAMES = {"Claude (Anthropic)": "claude", "OpenAI": "openai", "Gemini": "gemini"}   # 예전 설정 파일 호환


def render():
    s = load_settings()
    st.markdown("<div class='pm-h1'>설정</div>", unsafe_allow_html=True)
    left, right = st.columns(2, gap="large")

    with left:
        st.markdown("<div class='pm-h2'>LLM 해설 (선택)</div>", unsafe_allow_html=True)
        card("<div class='pm-sub'>본인 API 키를 등록하면 결과 분석에서 [LLM 해설 만들기]로 템플릿 해설을 자연스러운 문장으로 "
             "다듬을 수 있어요. 판정·추천 수·수치는 평가 모델 결과를 그대로 쓰고, LLM은 문장만 다듬어요. 키는 설정 파일이 아니라 "
             f"<b>{storage_name()}</b>에 암호화되어 보관되고, 해설을 만들 때 선택한 제공자에게만 전송돼요. "
             "백업 파일에도 들어가지 않아요.</div>")
        keys = list(PROVIDERS)
        saved = OLD_NAMES.get(s.get("llm_provider"), s.get("llm_provider"))
        prov = st.selectbox("제공자", keys, index=keys.index(saved) if saved in keys else 0,
                            format_func=lambda x: PROVIDERS[x][0])
        stored = get_key()
        key_in = st.text_input("API 키", value="", type="password",
                               placeholder=f"저장된 키: {masked(stored)} — 바꾸려면 새 키를 입력" if stored else "키를 입력하세요",
                               help="저장된 키는 화면에 다시 보여 주지 않아요.")
        key = key_in.strip() or stored
        model_default = PROVIDERS[prov][1]
        model = st.text_input("모델 이름", value=s.get("llm_model") if saved == prov and s.get("llm_model") else model_default,
                              key=f"llm_model_{prov}", help=f"비워 두면 기본 모델({model_default})을 써요.")
        if st.button("연결 테스트", disabled=not key):
            try:
                with st.spinner("확인하는 중..."):
                    out = test_connection(prov, key, model or None)
                st.success(f"연결 성공 — {PROVIDERS[prov][0]} · {model or model_default}: “{out}”")
            except LLMError as e:
                st.error(str(e))
        k1, k2 = st.columns(2)
        if k1.button("키 저장", type="primary", disabled=not key_in.strip(), use_container_width=True):
            ok = set_key(key_in.strip())
            s.update({"llm_provider": prov, "llm_model": model.strip()})
            save_settings(s)
            if ok:
                st.success(f"키를 {storage_name()}에 저장했어요.")
            else:
                st.warning("이 PC에서는 안전한 저장소를 쓸 수 없어서, 키를 파일에 쓰지 않고 앱을 켜 둔 동안만 기억해요. "
                           "앱을 다시 켜면 키를 다시 입력해야 해요.")
        if k2.button("키 삭제", disabled=not stored, use_container_width=True):
            delete_key()
            st.success("저장된 키를 지웠어요.")
            st.rerun()
        st.caption("제공자·모델 이름은 [키 저장] 또는 오른쪽 아래 [설정 저장]으로 저장돼요.")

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
            s.update({"llm_provider": prov, "llm_model": model.strip(), "nickname": nick or "나",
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
