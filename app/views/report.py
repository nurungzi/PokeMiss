"""3. 결과 분석 — 요약, 실수 Top 3, 턴별 타임라인, 종합 코멘트."""
import streamlit as st

from common import (GREEN, NAVY_SOFT, NAVY_SOLID, ORANGE, ORANGE_BG, ORANGE_INK, ORANGE_SOFT, ORANGE_SOLID, PURPLE, ROW_HIT,
                    CARD, bar, card, current_model, fmt_date, get_reviewer, ko, ko_text, load_game, load_settings, nav,
                    result_badge, save_game)
from manual.record import build_log, own_sets_for


def analyze(game: dict, model_name: str = None):
    """경기 기록을 평가해서 game['review']에 저장한다."""
    model_name = model_name or current_model()
    party = game["party_snapshot"]
    log = build_log(game, party, my_name=load_settings().get("nickname") or "나")
    r = get_reviewer(model_name).review(log, side="p1", own_sets=own_sets_for(game, party))
    game["review"] = r.to_dict()
    game["model"] = model_name
    return game


SEV_STYLE = {"결정적인 실수": ("#FFFFFF", ORANGE_SOLID), "아쉬운 선택": (ORANGE_INK, ORANGE_BG)}


def render():
    game = load_game(st.session_state.get("game_id", ""))
    if not game or not game.get("review"):
        st.info("분석된 경기가 없어요.")
        st.button("이전 게임 보기", on_click=nav, args=("history",))
        return
    r = game["review"]
    turns = r["turns"]
    opp_seen = []
    for t in game["turns"]:
        for k in ("opp_next",):
            if t.get(k) and t[k] not in opp_seen:
                opp_seen.append(t[k])
        if (t.get("opp") or {}).get("kind") == "switch" and t["opp"].get("target") not in opp_seen:
            opp_seen.append(t["opp"]["target"])
    opp_seen = [game["opp_lead"]] + [x for x in opp_seen if x != game["opp_lead"]]
    end = game.get("end") or {}

    # ---- 머리글 ----
    h1, h2 = st.columns([3, 2])
    with h1:
        st.markdown(f"<div style='display:flex;gap:10px;align-items:center'>{result_badge(r['result'])}"
                    f"<span class='pm-h1' style='margin:0'>vs {' · '.join(ko(x) for x in opp_seen)}</span></div>"
                    f"<div class='pm-sub' style='margin-top:6px'>{fmt_date(game['created'])} · {game['party_name']} · "
                    f"선출 {' · '.join(ko(x) for x in game['picks'])} · 종료 사유: {end.get('reason', '-')}</div>",
                    unsafe_allow_html=True)
    with h2:
        b1, b2 = st.columns(2)
        if b1.button("기록 수정", use_container_width=True):
            game["status"] = "in_progress"
            game["end"] = None
            save_game(game)
            nav("turn", game_id=game["id"])
            st.rerun()
        if b2.button("최신 모델로 다시 분석", use_container_width=True):
            with st.spinner("다시 분석하는 중..."):
                analyze(game)
                save_game(game)
            st.rerun()
    st.write("")

    # ---- 요약 ----
    mistakes = [t for t in turns if t["verdict"] == "실수"]
    biggest = max(mistakes, key=lambda t: t["severity"]) if mistakes else None
    last = game["turns"][-1] if game["turns"] else {}
    my_left = 3 - sum(1 for t in game["turns"] if t.get("my_faint"))
    opp_left = 3 - sum(1 for t in game["turns"] if t.get("opp_faint"))
    stats = [("총 턴 수", len(game["turns"])), ("실수 턴", len(mistakes)),
             ("가장 큰 실수", f"{biggest['turn']}턴" if biggest else "없음"), ("남은 포켓몬", f"{my_left} : {opp_left}")]
    cols = st.columns(4)
    for c, (label, v) in zip(cols, stats):
        c.markdown(f"<div class='pm-stat'><div class='l'>{label}</div><div class='v'>{v}</div></div>", unsafe_allow_html=True)
    st.write("")

    # ---- 실수 Top 3 ----
    ranked = sorted([t for t in turns if t["verdict"] in ("실수", "검토")],
                    key=lambda t: (t["verdict"] != "실수", -t["severity"]))[:3]
    st.markdown("<div style='display:flex;justify-content:space-between;align-items:center'>"
                "<div class='pm-h2'>실수 Top 3</div><span class='pm-sub'>템플릿 해설 · API 키를 등록하면 LLM이 해설을 "
                "다듬어 줘요</span></div>", unsafe_allow_html=True)
    if not ranked:
        card(f"<div style='font-weight:700;color:{GREEN}'>눈에 띄는 실수가 없었어요</div>"
             "<div class='pm-sub'>평가한 모든 턴이 추천 수와 같거나 차이가 작았어요.</div>")
    max_gap = max([t["severity"] for t in turns] + [1.0])
    for m in ranked:
        label = m.get("severity_label") or ("결정적인 실수" if m["verdict"] == "실수" else "아쉬운 선택")
        fg, bgc = SEV_STYLE[label]
        text = ko_text(" ".join(m["reasons"])) or "추천 수가 기대 가치가 더 높았어요."
        low = " · 신뢰도 낮음" if m["confidence"] == "낮음" else ""
        card(f"<div style='display:flex;gap:8px;align-items:center;margin-bottom:10px'>"
             f"<span class='pm-badge' style='background:{NAVY_SOLID};color:#fff'>{m['turn']}턴</span>"
             f"<b>{m.get('mistake_type') or '더 나은 선택 가능'}</b>"
             f"<span class='pm-badge' style='background:{bgc};color:{fg}'>{label}</span>"
             f"<span class='pm-sub'>{low}</span></div>"
             f"<div style='display:grid;grid-template-columns:1fr 1fr 1fr;gap:14px'>"
             f"<div><div class='pm-sub'>내 선택</div><b>{ko(m['my_active'])} {ko_text(m['chosen'])}</b></div>"
             f"<div><div class='pm-sub'>추천 행동</div><b>{ko_text(m['recommended'])}</b></div>"
             f"<div><div class='pm-sub'>가치 차이 <span class='pm-mono'>{m['severity']:.2f}</span></div>"
             f"{bar(m['severity'], max_gap, ORANGE if m['verdict'] == '실수' else ORANGE_SOFT)}</div></div>"
             f"<div style='margin-top:10px;font-size:.92rem'>[{label}] {m['turn']}턴: {text}</div>")

    # ---- 턴별 타임라인 ----
    st.markdown("<div class='pm-h2' style='margin-top:8px'>턴별 타임라인</div>", unsafe_allow_html=True)
    rows = []
    thr = r["stats"].get("실수 기준값", 0.93)
    reviewed = {t["turn"]: t for t in turns}
    for rec in game["turns"]:
        if rec["turn"] not in reviewed:   # 평가하지 않은 턴도 타임라인에 보여 준다
            my = rec.get("my") or {}
            why = ("행동 못 함 (반동·기절·풀죽음 등)" if my.get("kind") in (None, "none")
                   else "평가 모델이 판단할 수 없는 상황")
            rows.append(f"<tr><td><b>{rec['turn']}턴</b></td><td class='pm-sub'>{why}</td><td class='pm-sub'>-</td>"
                        f"<td class='pm-sub'>평가 제외</td></tr>")
            continue
        t = reviewed[rec["turn"]]
        same = t["verdict"] in ("좋음", "무난")
        color = ORANGE if t["verdict"] == "실수" else (ORANGE_SOFT if t["verdict"] == "검토" else NAVY_SOFT)
        bg = ROW_HIT if t["verdict"] == "실수" else CARD
        luck = "".join(f"<div class='pm-sub' style='color:{PURPLE}'>🎲 {ko_text(x)}</div>" for x in t["luck"])
        rows.append(f"<tr style='background:{bg}'><td><b>{t['turn']}턴</b></td>"
                    f"<td>{ko(t['my_active'])} — {ko_text(t['chosen'])}{luck}</td>"
                    f"<td>{'같음' if same else ko_text(t['recommended'])}</td>"
                    f"<td style='width:30%'><div style='display:flex;gap:8px;align-items:center'>"
                    f"<span class='pm-mono' style='width:42px'>{t['severity']:.2f}</span>{bar(t['severity'], max_gap, color)}"
                    f"</div></td></tr>")
    card("<table class='pm-table'><tr><th>턴</th><th>내 선택</th><th>추천 행동</th><th>가치 차이</th></tr>"
         + "".join(rows) + "</table>"
         f"<div class='pm-note'>결정적인 실수: 휴리스틱과 DQN이 모두 다른 수를 추천하고 가치 차이가 {thr:.2f} 이상 · "
         "아쉬운 선택: 한쪽만 다른 수를 추천했거나 평가 모델이 효과를 충분히 반영하지 못하는 기술 · "
         "교체 관련 판정은 기준이 1.5배예요.</div>")

    # ---- 종합 코멘트 ----
    types = r["stats"].get("실수 유형") or {}
    extra = f" 가장 많이 나온 실수 유형은 '{max(types, key=types.get)}'예요." if types else ""
    card(f"<div class='pm-h2'>종합 코멘트</div><div style='line-height:1.7'>{ko_text(r['summary'])}{extra}</div>")
    st.markdown(f"<div class='pm-note'>분석 모델: {game.get('model')} · 기술·HP는 직접 입력한 기록 기준이에요. "
                "상대의 교체를 읽은 예측 플레이는 아직 충분히 평가하지 못해요.</div>", unsafe_allow_html=True)
