"""1. 홈 — 새 경기 시작, 진행 중 경기, 최근 경기, 자주 나온 실수 유형, 해설 방식."""
from collections import Counter

import streamlit as st

from llm.explain import PROVIDERS
from llm.secret import get_key
from common import NAVY, WARN, WARN_BG, bar, card, fmt_date, ko, load_games, load_settings, nav, result_badge


OLD = {"Claude (Anthropic)": "claude", "OpenAI": "openai", "Gemini": "gemini"}


def opp_names(game: dict) -> str:
    seen = [game.get("opp_lead")]
    for t in game.get("turns", []):
        for p in ((t.get("opp") or {}).get("target") if (t.get("opp") or {}).get("kind") == "switch" else None,
                  t.get("opp_next")):
            if p and p not in seen:
                seen.append(p)
    return " · ".join(ko(p) for p in seen if p)


def mistake_count(game: dict) -> int:
    return sum(1 for t in (game.get("review") or {}).get("turns", []) if t["verdict"] == "실수")


def mistake_types(games: list[dict]) -> Counter:
    c = Counter()
    for g in games:
        c.update((g.get("review") or {}).get("stats", {}).get("실수 유형", {}))
    return c


def type_bars(c: Counter, top: int = 5):
    if not c:
        st.caption("아직 분석한 경기에서 나온 실수가 없어요.")
        return
    mx = max(c.values())
    rows = "".join(f"<div style='display:grid;grid-template-columns:1.6fr 2fr 40px;gap:10px;align-items:center;"
                   f"margin:7px 0'><span>{k}</span>{bar(v, mx, NAVY)}<span class='pm-mono'>{v}회</span></div>"
                   for k, v in c.most_common(top))
    card(rows)


def render():
    games = load_games()
    done = [g for g in games if g.get("status") == "done"]
    live = [g for g in games if g.get("status") == "in_progress"]
    nick = load_settings().get("nickname") or "트레이너"

    st.markdown(f"<div class='pm-hero'><div class='pm-sub'>{nick}님, 안녕하세요</div>"
                "<div class='pm-h1' style='margin:6px 0 4px'>방금 끝난 경기, 어디서 갈렸는지 확인해 보세요</div>"
                "<div class='pm-sub'>포켓몬 챔피언스는 배틀 로그를 주지 않아요. 경기 중에 턴마다 양측 행동과 HP를 "
                "기록하면, 턴별로 더 나은 선택이 있었는지 알려 드려요.</div></div>", unsafe_allow_html=True)
    b1, b2, _ = st.columns([1.2, 1, 2])
    b1.button("새 경기 기록 시작", type="primary", on_click=nav, args=("setup",), use_container_width=True)
    b2.button("내 파티 관리", on_click=nav, args=("party",), use_container_width=True)
    st.write("")

    left, right = st.columns([1.6, 1], gap="large")
    with left:
        if live:
            g = live[0]
            card(f"<div style='display:flex;justify-content:space-between;align-items:center'><div>"
                 f"<span class='pm-badge' style='background:{WARN_BG};color:{WARN}'>기록 중</span> "
                 f"<b>vs {opp_names(g)}</b><div class='pm-sub'>{fmt_date(g['created'])} · {g['party_name']} · "
                 f"{len(g['turns'])}턴까지 기록</div></div></div>")
            st.button("이어서 기록하기", key="resume", on_click=nav, args=("turn",), kwargs={"game_id": g["id"]})
        st.markdown("<div class='pm-h2'>최근 경기</div>", unsafe_allow_html=True)
        if not done:
            st.caption("아직 분석한 경기가 없어요. 첫 경기를 기록해 보세요.")
        for g in done[:3]:
            c1, c2 = st.columns([4, 1])
            r = (g.get("review") or {}).get("result") or ("승리" if (g.get("end") or {}).get("winner") == "me" else "패배")
            c1.markdown(f"<div class='pm-row'><div>{result_badge(r)} <b>vs {opp_names(g)}</b>"
                        f"<div class='pm-sub'>{fmt_date(g['created'])} · {len(g['turns'])}턴 · 실수 턴 "
                        f"{mistake_count(g)}</div></div></div>", unsafe_allow_html=True)
            c2.button("리포트 보기", key=f"rep_{g['id']}", on_click=nav, args=("report",), kwargs={"game_id": g["id"]})
        if len(done) > 3:
            st.button("이전 게임 전체 보기", on_click=nav, args=("history",))

    with right:
        st.markdown("<div class='pm-h2'>자주 나온 실수 유형 <span class='pm-sub' style='font-weight:400'>· 최근 10경기"
                    "</span></div>", unsafe_allow_html=True)
        type_bars(mistake_types(done[:10]))
        s = load_settings()
        has_key = bool(get_key())
        card("<div class='pm-h2'>해설 방식</div>"
             f"<div><b>{'LLM 해설 (' + PROVIDERS.get(OLD.get(s.get('llm_provider'), s.get('llm_provider')), (s.get('llm_provider') or '',))[0] + ')' if has_key else '템플릿 해설'}</b></div>"
             "<div class='pm-sub'>기본은 규칙 기반 템플릿 해설이에요. 본인 API 키를 등록하면 LLM이 해설 문장을 자연스럽게 "
             "다듬어 줘요. 키는 운영체제의 자격 증명 저장소에 암호화되어 보관돼요.</div>")
        st.button("API 키 등록" if not has_key else "API 키 관리", on_click=nav, args=("settings",))
