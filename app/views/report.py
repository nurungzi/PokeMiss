"""3. 결과 분석 — 요약, 실수 Top 3, 턴별 타임라인, 종합 코멘트."""
import streamlit as st

from common import (GREEN, NAVY_SOFT, NAVY_SOLID, ORANGE, ORANGE_BG, ORANGE_INK, ORANGE_SOFT, ORANGE_SOLID, PURPLE, ROW_HIT,
                    CARD, bar, card, current_model, fmt_date, get_reviewer, ko, ko_text, load_game, load_settings, nav,
                    result_badge, save_game)
import json

from llm.secret import get_key
from manual.record import build_log, current_state, own_sets_for


def analyze(game: dict, model_name: str = None):
    """경기 기록을 평가해서 game['review']에 저장한다."""
    model_name = model_name or current_model()
    party = game["party_snapshot"]
    log = build_log(game, party, my_name=load_settings().get("nickname") or "나")
    state_ = current_state(game, party)
    extras = {turn: {"field": fs, "vol": vs, "items": its} for turn, (fs, vs, its) in state_.get("turn_start", {}).items()}
    r = get_reviewer(model_name).review(log, side="p1", own_sets=own_sets_for(game, party), extras=extras)
    game["review"] = r.to_dict()
    game["model"] = model_name
    return game


def _rec_core(rec: str) -> str:
    """추천 행동에서 해설에 꼭 들어가야 할 핵심 이름 (기술 이름 또는 교체 대상)."""
    core = (rec or "").split("→")[-1].replace("메가진화 + ", "").strip()
    return ko_text(core)


def _act_text(a: dict) -> str:
    if not a or a.get("kind") == "none":
        return "행동 못 함"
    if a["kind"] == "switch":
        return f"일반 교체 → {ko(a.get('target'))}"
    return ("메가진화 + " if a.get("mega") else "") + ko(a.get("move"), "moves") + \
        (f"(기술로 교체 → {ko(a['pivot'])})" if a.get("pivot") else "")


def turn_outcomes(game: dict) -> dict:
    """턴마다 실제로 일어난 일 (기록 기준) {턴: {"행동", "결과", "문장"}}."""
    party = game["party_snapshot"]
    out = {}
    turns = game.get("turns", [])
    for i, t in enumerate(turns):
        before = current_state({**game, "turns": turns[:i]}, party)
        after = current_state({**game, "turns": turns[:i + 1]}, party)
        me, op = before["my_active"], before["opp_active"]
        events = []
        for who, b_mon, label in (("my", me, "내"), ("opp", op, "상대")):
            if b_mon in after[f"{who}_fainted"] and b_mon not in before[f"{who}_fainted"]:
                events.append(f"{'플레이어의' if who == 'my' else '상대'} {ko(b_mon)} 기절")
        for who in ("my", "opp"):
            for m in t.get(f"{who}_hazard_ko") or []:
                events.append(f"{'플레이어의' if who == 'my' else '상대'} {ko(m)}이(가) 나오자마자 설치기술로 기절")
        if t.get("my_dragged"):
            events.append(f"플레이어의 포켓몬이 강제로 교체됨 → {ko(t['my_dragged'])}")
        if t.get("opp_dragged"):
            events.append(f"상대 포켓몬이 강제로 교체됨 → {ko(t['opp_dragged'])}")

        def pct(st_, who, mon):
            if who == "my":
                mx = st_["my_max"].get(mon, 1)
                return round(100 * st_["my_hp"].get(mon, mx) / max(1, mx))
            return st_["opp_hp"].get(mon, 100)
        hp = (f"플레이어의 {ko(me)} HP {pct(before, 'my', me)}% → {pct(after, 'my', me)}%, "
              f"상대 {ko(op)} HP {pct(before, 'opp', op)}% → {pct(after, 'opp', op)}%")
        luck = {"my_crit": "내 공격 급소", "opp_crit": "상대 공격 급소", "my_miss": "내 공격 빗나감",
                "opp_miss": "상대 공격 빗나감"}
        events += [luck[x] for x in (t.get("luck") or []) if x in luck]
        both_moves = (t.get("my") or {}).get("kind") == "move" and (t.get("opp") or {}).get("kind") == "move"
        first = (("플레이어가 먼저 행동" if t.get("first", "me") == "me" else "상대가 먼저 행동") if both_moves
                 else "일반 교체는 기술보다 먼저 처리됨" if "switch" in ((t.get("my") or {}).get("kind"), (t.get("opp") or {}).get("kind"))
                 else "")
        out[t["turn"]] = {"행동": f"플레이어: {_act_text(t.get('my'))} / 상대: {_act_text(t.get('opp'))}"
                                  + (f" ({first})" if first else ""),
                          "결과": hp + (" · " + ", ".join(events) if events else ""),
                          "기절": [e for e in events if e.endswith("기절")],
                          "턴_시작_남은_포켓몬": f"플레이어 {before['my_left']} : 상대 {before['opp_left']}",
                          "턴_후_남은_포켓몬": f"플레이어 {after['my_left']} : 상대 {after['opp_left']}",
                          # 화면(타임라인)용 구조화 정보 — LLM에는 보내지 않는다
                          "_ui": {"my_act": _act_text(t.get("my")), "opp_act": _act_text(t.get("opp")),
                                  "my_mon": me, "opp_mon": op,
                                  "my_hp": (pct(before, "my", me), pct(after, "my", me)),
                                  "opp_hp": (pct(before, "opp", op), pct(after, "opp", op)),
                                  "my_next": (after["my_active"], pct(after, "my", after["my_active"]))
                                  if after["my_active"] != me else None,
                                  "opp_next": (after["opp_active"], pct(after, "opp", after["opp_active"]))
                                  if after["opp_active"] != op else None,
                                  "order": ("나 먼저" if t.get("first", "me") == "me" else "상대 먼저") if both_moves
                                  else ("교체 우선" if first else ""),
                                  "events": [e for e in events if not e.endswith("기절")]}}
    return out


def _public(o):
    """LLM에 보낼 때 화면용 키(_ui)는 뺀다."""
    return {k: v for k, v in o.items() if not k.startswith("_")} if o else o


def outcome_sentence(o: dict) -> str:
    """템플릿 해설에 덧붙일 '실제로 일어난 일' 한 문장."""
    if not o or not o.get("기절"):
        return ""
    names = [x.replace(" 기절", "").replace("플레이어의 ", "") for x in o["기절"]]
    return f" 실제로 이 턴에 {', '.join(names)}이(가) 쓰러졌어요."


def to_id_safe(x) -> str:
    import re
    return re.sub(r"[^a-z0-9]", "", str(x or "").lower())


def _ko_json(obj):
    return json.loads(ko_text(json.dumps(obj, ensure_ascii=False)))


def llm_items(game: dict) -> tuple[list, str]:
    """LLM에 보낼 턴 목록(이름은 한국어)과 템플릿 종합 코멘트."""
    r = game["review"]
    items = []
    outcomes = turn_outcomes(game)
    for m in [t for t in r["turns"] if t["verdict"] in ("실수", "검토")]:
        nxt = outcomes.get(m["turn"] + 1)
        label = m.get("severity_label") or ("결정적인 실수" if m["verdict"] == "실수" else "아쉬운 선택")
        items.append({"turn": m["turn"], "verdict_label": label, "mistake_type": m.get("mistake_type") or "",
                      "my_active": ko(m["my_active"]), "chosen": ko_text(m["chosen"]),
                      "recommended": ko_text(m["recommended"]), "recommended_name": _rec_core(m["recommended"]),
                      "value_gap": round(m["severity"], 2),
                      "template": (ko_text(" ".join(m["reasons"])) or "추천 수가 기대 가치가 더 높았어요.")
                      + outcome_sentence(outcomes.get(m["turn"])),
                      "근거": _ko_json(m.get("evidence") or {}),
                      "이번_턴_실제_결과": _public(outcomes.get(m["turn"])),
                      "다음_턴_실제_결과": _public(nxt)})
    return items, summary_text(r)


def llm_flow(game: dict) -> list:
    """종합 코멘트용 경기 흐름: 턴마다 행동·결과·판정."""
    verdicts = {t["turn"]: t for t in game["review"]["turns"]}
    flow = []
    for n, o in turn_outcomes(game).items():
        v = verdicts.get(n)
        flow.append({"턴": n, **{k: o[k] for k in ("행동", "결과", "턴_시작_남은_포켓몬", "턴_후_남은_포켓몬")},
                     "판정": (v.get("severity_label") or v["verdict"]) if v else "평가 제외",
                     **({"추천": ko_text(v["recommended"])} if v and v["verdict"] in ("실수", "검토") else {})})
    return flow


def summary_text(r: dict) -> str:
    types = r["stats"].get("실수 유형") or {}
    extra = f" 가장 많이 나온 실수 유형은 '{max(types, key=types.get)}'예요." if types else ""
    return ko_text(r["summary"]) + extra


def _review_key(r: dict) -> str:
    """분석 결과가 바뀌면(다시 분석) 예전 LLM 해설은 쓰지 않도록 구분하는 값."""
    return f"{r['stats'].get('모델')}|" + ",".join(f"{t['turn']}:{t['verdict']}:{t['recommended']}" for t in r["turns"])


def make_llm(game: dict):
    """설정의 키로 LLM 해설을 만들어 game['llm']에 저장한다. 실패하면 LLMError."""
    from llm.explain import explain_game
    s = load_settings()
    items, summary = llm_items(game)
    end = game.get("end") or {}
    context = {"결과": game["review"]["result"], "종료_사유": end.get("reason"),
               "내_선출": [ko(x) for x in game["picks"]], "상대_팀_프리뷰": [ko(x) for x in game["opp_preview"]],
               "경기_흐름": llm_flow(game)}
    res = explain_game(items, summary, provider=s.get("llm_provider") or "claude", api_key=get_key(),
                       model=s.get("llm_model") or None, context=context)
    game["llm"] = {**res.to_dict(), "review_key": _review_key(game["review"])}
    save_game(game)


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
            game["status"] = "in_progress"           # 종료 정보는 남겨 두고, 턴을 안 바꾸면 바로 다시 분석할 수 있게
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
    settings = load_settings()
    llm = game.get("llm") if game.get("llm", {}).get("review_key") == _review_key(r) else None
    h1, h2 = st.columns([3, 2])
    h1.markdown("<div class='pm-h2'>실수 Top 3</div>", unsafe_allow_html=True)
    with h2:
        if not get_key():
            st.caption("템플릿 해설 · 설정에서 API 키를 등록하면 LLM이 해설을 다듬어 줘요")
        else:
            if st.button("LLM 해설 다시 만들기" if llm else "LLM 해설 만들기", use_container_width=True):
                from llm.explain import LLMError
                with st.spinner("LLM이 해설을 다듬는 중..."):
                    try:
                        make_llm(game)
                        st.rerun()
                    except LLMError as e:
                        st.error(str(e))
    if llm:
        fb = f" · 규칙에 안 맞아 템플릿으로 대신한 턴: {', '.join(map(str, llm['fallback']))}" if llm.get("fallback") else ""
        st.caption(f"LLM 해설 · {llm['model']} ({llm['seconds']}초){fb} — 판정과 수치는 평가 모델 결과 그대로예요.")
    if not ranked:
        card(f"<div style='font-weight:700;color:{GREEN}'>눈에 띄는 실수가 없었어요</div>"
             "<div class='pm-sub'>평가한 모든 턴이 추천 수와 같거나 차이가 작았어요.</div>")
    max_gap = max([t["severity"] for t in turns] + [1.0])
    outcomes = turn_outcomes(game)
    for m in ranked:
        label = m.get("severity_label") or ("결정적인 실수" if m["verdict"] == "실수" else "아쉬운 선택")
        fg, bgc = SEV_STYLE[label]
        template = (ko_text(" ".join(m["reasons"])) or "추천 수가 기대 가치가 더 높았어요.") \
            + outcome_sentence(outcomes.get(m["turn"]))
        llm_text = (llm or {}).get("turns", {}).get(str(m["turn"]))
        text = llm_text or f"[{label}] {m['turn']}턴: {template}"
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
             f"<div style='margin-top:10px;font-size:.92rem;line-height:1.65'>{text}</div>")
        if llm_text and llm_text != template:
            with st.expander(f"{m['turn']}턴 템플릿 해설과 비교"):
                st.markdown(f"**템플릿 해설**  \n{template}  \n\n**LLM 해설**  \n{llm_text}")

    # ---- 턴별 타임라인 ----
    st.markdown("<div class='pm-h2' style='margin-top:8px'>턴별 타임라인</div>", unsafe_allow_html=True)
    rows = []
    thr = r["stats"].get("실수 기준값", 0.93)
    reviewed = {t["turn"]: t for t in turns}
    for rec in game["turns"]:
        n = rec["turn"]
        o = (outcomes.get(n) or {}).get("_ui") or {}
        t = reviewed.get(n)
        # 행동 (양쪽)
        acts = (f"<div><span class='pm-sub'>나</span> <b>{ko(o.get('my_mon'))}</b> {o.get('my_act', '')}</div>"
                f"<div><span class='pm-sub'>상대</span> <b>{ko(o.get('opp_mon'))}</b> {o.get('opp_act', '')}</div>")
        # 결과 (순서·HP·사건)
        def hp_line(mon, hp, nxt, unit="%"):
            line = f"{ko(mon)} {hp[0]}→<b>{hp[1]}</b>%"
            if nxt:
                line += f" · {ko(nxt[0])} {nxt[1]}%"
            return line
        res = ""
        if o:
            res = (f"<div class='pm-sub'>{o['order']}</div>" if o.get("order") else "") + \
                  f"<div>{hp_line(o['my_mon'], o['my_hp'], o.get('my_next'))}</div>" + \
                  f"<div>{hp_line(o['opp_mon'], o['opp_hp'], o.get('opp_next'))}</div>"
            faint = (outcomes.get(n) or {}).get("기절") or []
            for e in faint + o.get("events", []):
                res += f"<div class='pm-sub' style='color:{ORANGE if e in faint else PURPLE}'>{'✖' if e in faint else '🎲'} {e}</div>"
        if t is None:
            my = rec.get("my") or {}
            why = "행동 못 함" if my.get("kind") in (None, "none") else "판단할 수 없는 상황"
            rows.append(f"<tr><td><b>{n}턴</b><div class='pm-sub'>평가 제외</div></td><td>{acts}</td><td>{res}</td>"
                        f"<td class='pm-sub'>{why}</td><td></td></tr>")
            continue
        # 추천 (모든 턴에 표시 + 같으면 다음 후보)
        color = ORANGE if t["verdict"] == "실수" else (ORANGE_SOFT if t["verdict"] == "검토" else NAVY_SOFT)
        bg = ROW_HIT if t["verdict"] == "실수" else CARD
        verdict_txt = t.get("severity_label") or {"좋음": "좋은 선택", "무난": "무난"}.get(t["verdict"], t["verdict"])
        vcolor = ORANGE if t["verdict"] == "실수" else (ORANGE_SOFT if t["verdict"] == "검토" else GREEN)
        same = to_id_safe(t["recommended"]) == to_id_safe(t["chosen"])
        rec_html = (f"<div>{'<span class=pm-sub>추천과 같음</span> ' if same else ''}<b>{ko_text(t['recommended'])}</b></div>")
        opts = (t.get("evidence") or {}).get("후보_행동") or []
        mine = next((x for x in opts if "내 선택" in x.get("역할", "")), None)
        others = sorted([x for x in opts if "내 선택" not in x.get("역할", "")], key=lambda x: -x.get("평가값_최선대비", 0))
        if mine and others:
            alt = others[0] if same else next((x for x in others if "추천" not in x.get("역할", "")), None)
            if alt:
                diff = alt["평가값_최선대비"] - mine["평가값_최선대비"]
                rec_html += (f"<div class='pm-sub'>{'다음 후보' if same else '그 밖의 후보'}: {ko_text(alt['행동'])} "
                             f"<span class='pm-mono'>({diff:+.2f})</span></div>")
        if t.get("dqn_pick") and to_id_safe(t["dqn_pick"]) not in (to_id_safe(t["recommended"]), to_id_safe(t["chosen"])):
            rec_html += f"<div class='pm-sub'>DQN 1순위: {ko_text(t['dqn_pick'])}</div>"
        hs = (t.get("evidence") or {}).get("상대_실제_행동") or {}
        if hs.get("추천_행동이_통하지_않음"):
            rec_html += (f"<div class='pm-sub' style='color:{PURPLE}'>🔄 상대가 {ko(hs['교체해_들어온_포켓몬'])}(으)로 교체해서 "
                         f"추천 수는 통하지 않았을 거예요</div>")
        rows.append(f"<tr style='background:{bg}'><td><b>{n}턴</b>"
                    f"<div style='color:{vcolor};font-size:.8rem;font-weight:700'>{verdict_txt}</div></td>"
                    f"<td>{acts}</td><td>{res}</td><td>{rec_html}</td>"
                    f"<td style='width:16%'><div style='display:flex;gap:6px;align-items:center'>"
                    f"<span class='pm-mono' style='width:36px'>{t['severity']:.2f}</span>{bar(t['severity'], max_gap, color)}"
                    f"</div></td></tr>")
    card("<table class='pm-table'><tr><th>턴</th><th>행동</th><th>결과 (순서 · HP)</th><th>추천 행동</th><th>가치 차이</th></tr>"
         + "".join(rows) + "</table>"
         f"<div class='pm-note'>결정적인 실수: 휴리스틱과 DQN이 모두 다른 수를 추천하고 가치 차이가 {thr:.2f} 이상 · "
         "아쉬운 선택: 한쪽만 다른 수를 추천했거나 평가 모델이 효과를 충분히 반영하지 못하는 기술 · "
         "교체 관련 판정은 기준이 1.5배예요. · 후보 옆 숫자는 내 선택 대비 평가값 차이 (+면 그 후보가 더 좋다고 본 것). "
         "HP는 턴 시작→턴 후 %, '·' 뒤는 새로 나온 포켓몬이에요.</div>")

    # ---- 종합 코멘트 ----
    tmpl_summary = summary_text(r)
    shown = (llm or {}).get("summary") or tmpl_summary
    card(f"<div class='pm-h2'>종합 코멘트</div><div style='line-height:1.7'>{shown}</div>")
    if llm and shown != tmpl_summary:
        with st.expander("종합 코멘트 템플릿과 비교"):
            st.markdown(f"**템플릿**  \n{tmpl_summary}  \n\n**LLM**  \n{shown}")
    st.markdown(f"<div class='pm-note'>분석 모델: {game.get('model')} · 기술·HP는 직접 입력한 기록 기준이에요. "
                "상대의 교체를 읽은 예측 플레이는 아직 충분히 평가하지 못해요.</div>", unsafe_allow_html=True)
