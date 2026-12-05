"""1. 내 파티 추가 — 파티 저장, 슬롯 편집(기술·도구·특성·능력 포인트), 규칙 검사."""
import json

import streamlit as st

from common import (GREEN, GREEN_BG, GREEN_LINE, LINE, NAVY, NAVY_BG, ORANGE, ORANGE_BG, ORANGE_LINE, REGULATION, STAT_KO,
                    SUB, all_items, card, ko, ko_sorted, ko_text, learnset_names, legal_species, load_parties, natures,
                    new_id, save_parties, species_info)
from manual.record import empty_set, export_showdown_team, mega_form, parse_showdown_team, set_stats, validate_party


def _new_party(name="새 파티"):
    return {"id": new_id(), "name": name, "regulation": REGULATION, "sets": [empty_set() for _ in range(6)]}


def render():
    parties = load_parties()
    st.markdown("<div class='pm-h1'>내 파티</div>", unsafe_allow_html=True)
    st.markdown("<div class='pm-sub'>경기에 쓸 파티 6마리를 저장해 두면, 경기 기록 때 기술과 HP가 자동으로 채워져요.</div>",
                unsafe_allow_html=True)
    st.write("")
    left, right = st.columns([1, 2.4], gap="large")

    with left:
        st.markdown("<div class='pm-h2'>저장된 파티</div>", unsafe_allow_html=True)
        if "party_edit" not in st.session_state and parties:
            st.session_state["party_edit"] = parties[0]["id"]
        for p in parties:
            members = " · ".join(ko(s["species"]) for s in p["sets"] if s.get("species")) or "비어 있음"
            selected = st.session_state.get("party_edit") == p["id"]
            if st.button(f"{'▶ ' if selected else ''}{p['name']}", key=f"pp_{p['id']}", use_container_width=True):
                st.session_state["party_edit"] = p["id"]
                st.session_state.pop("slot", None)
                st.rerun()
            st.caption(f"{p.get('regulation', REGULATION)} · {members}")
        if st.button("+ 새 파티 만들기", use_container_width=True):
            np_ = _new_party(f"파티 {chr(65 + len(parties))}")
            parties.append(np_)
            save_parties(parties)
            st.session_state["party_edit"] = np_["id"]
            st.rerun()
        with st.expander("Showdown 텍스트로 가져오기"):
            txt = st.text_area("팀 텍스트 (Showdown Export 형식)", height=200, key="import_txt",
                               placeholder="Garchomp @ Garchompite\nAbility: Rough Skin\nEVs: 2 HP / 32 Atk / 32 Spe\nJolly Nature\n- Earthquake\n...")
            name = st.text_input("파티 이름", value=f"파티 {chr(65 + len(parties))}", key="import_name")
            if st.button("가져오기", disabled=not txt.strip()):
                sets = parse_showdown_team(txt)
                if not sets:
                    st.error("팀을 읽지 못했어요.")
                else:
                    np_ = _new_party(name)
                    np_["sets"] = (sets + [empty_set() for _ in range(6)])[:6]
                    parties.append(np_)
                    save_parties(parties)
                    st.session_state["party_edit"] = np_["id"]
                    st.rerun()

    with right:
        party = next((p for p in parties if p["id"] == st.session_state.get("party_edit")), None)
        if party is None:
            card("<div class='pm-h2'>아직 저장된 파티가 없어요</div><div class='pm-sub'>왼쪽에서 새 파티를 만들거나 "
                 "Showdown 텍스트로 가져오세요.</div>")
            return
        before = json.dumps(party, ensure_ascii=False, sort_keys=True)
        c1, c2 = st.columns([2, 1])
        party["name"] = c1.text_input("파티 이름", value=party["name"], key=f"pname_{party['id']}")
        c2.selectbox("레귤레이션", [f"{REGULATION} (현재)"], key=f"preg_{party['id']}", disabled=True)
        party["regulation"] = REGULATION

        # 슬롯 6개 요약
        slot = st.session_state.get("slot", 0)
        cols = st.columns(3)
        for i, s in enumerate(party["sets"]):
            with cols[i % 3]:
                mv = " · ".join(ko(m, "moves") for m in s.get("moves", []) if m) or "기술 없음"
                mega = f" <span class='pm-badge' style='background:{NAVY_BG};color:{NAVY}'>메가진화 가능</span>" if mega_form(s) else ""
                border = NAVY if i == slot else LINE
                card(f"<div class='pm-sub'>#{i + 1}</div><div style='font-weight:700'>{ko(s.get('species')) or '빈 슬롯'}{mega}</div>"
                     f"<div class='pm-sub'>{ko(s.get('item'), 'items') or '도구 없음'} · {ko(s.get('ability'), 'abilities') or '-'}</div>"
                     f"<div class='pm-sub' style='margin-top:4px'>{mv}</div>", style=f"border-color:{border}; min-height:118px")
                if st.button("편집", key=f"edit_{party['id']}_{i}", use_container_width=True):
                    st.session_state["slot"] = i
                    st.rerun()

        # 슬롯 편집
        s = party["sets"][slot]
        st.markdown(f"<div class='pm-h2' style='margin-top:6px'>슬롯 {slot + 1} 편집 — {ko(s.get('species')) or '빈 슬롯'}</div>",
                    unsafe_allow_html=True)
        k = f"{party['id']}_{slot}"
        species_list = [""] + legal_species()
        cur = s.get("species") if s.get("species") in species_list else ""
        s["species"] = st.selectbox("포켓몬 (이름으로 검색)", species_list, index=species_list.index(cur), key=f"sp_{k}",
                                     format_func=lambda x: ko(x, "species") if x else "선택 안 함")
        info = species_info(s["species"])
        a1, a2, a3 = st.columns(3)
        items = [""] + all_items()
        s["item"] = a1.selectbox("도구", items, index=items.index(s["item"]) if s.get("item") in items else 0, key=f"it_{k}",
                               format_func=lambda x: ko(x, "items") if x else "도구 없음")
        abil = ko_sorted(info["abilities"], "abilities") if info else [""]
        s["ability"] = a2.selectbox("특성", abil, index=abil.index(s["ability"]) if s.get("ability") in abil else 0, key=f"ab_{k}",
                                  format_func=lambda x: ko(x, "abilities") if x else "-")
        nats = natures()
        s["nature"] = a3.selectbox("성격", nats, index=nats.index(s["nature"]) if s.get("nature") in nats else 0, key=f"na_{k}",
                                 format_func=lambda x: ko(x, "natures"))
        moves = [""] + (learnset_names(s["species"]) if s["species"] else [])
        mc = st.columns(4)
        new_moves = []
        for j in range(4):
            m = s["moves"][j] if j < len(s.get("moves", [])) else ""
            new_moves.append(mc[j].selectbox(f"기술 {j + 1}", moves, index=moves.index(m) if m in moves else 0, key=f"mv_{k}_{j}",
                                             format_func=lambda x: ko(x, "moves") if x else "-"))
        s["moves"] = new_moves

        st.markdown("**능력 포인트**")
        sc = st.columns(6)
        sp = {}
        for j, stat in enumerate(("hp", "atk", "def", "spa", "spd", "spe")):
            sp[stat] = sc[j].number_input(STAT_KO[stat], 0, 32, int((s.get("sp") or {}).get(stat, 0)), key=f"spv_{k}_{stat}")
        s["sp"] = {kk: v for kk, v in sp.items() if v}
        total = sum(sp.values())
        color = ORANGE if total > 66 else SUB
        st.markdown(f"<div class='pm-sub' style='color:{color}'>{total} / 66 사용 · 능력치당 최대 32</div>", unsafe_allow_html=True)
        if info and total <= 66:
            stats = set_stats(s)
            st.caption("실수치 (레벨 50): " + " / ".join(f"{STAT_KO[x]} {stats[x]}" for x in stats) + f" · 성격 {ko(s['nature'], 'natures')}")

        # 바꾸는 즉시 자동 저장 (다른 슬롯·화면으로 옮겨도 입력이 사라지지 않게)
        if json.dumps(party, ensure_ascii=False, sort_keys=True) != before:
            save_parties([party if p["id"] == party["id"] else p for p in parties])
            st.rerun()
        st.caption("✓ 입력할 때마다 자동으로 저장돼요.")

        issues = validate_party(party["sets"])
        if issues:
            card(f"<div style='font-weight:700;color:{ORANGE}'>규칙 검사</div>" +
                 "".join(f"<div class='pm-sub'>• {ko_text(x)}</div>" for x in issues), style=f"background:{ORANGE_BG}; border-color:{ORANGE_LINE}")
        else:
            card(f"<div style='font-weight:700;color:{GREEN}'>규칙 검사 통과</div><div class='pm-sub'>{REGULATION} 사용 가능 포켓몬 · "
                 "도구 중복 없음(도구 조항) · 같은 도감 번호 없음(종 조항) · 능력 포인트 66 이하</div>",
                 style=f"background:{GREEN_BG}; border-color:{GREEN_LINE}")
        b1, b2, b3 = st.columns([1, 1, 1])
        if b1.button("파티 저장", type="primary", use_container_width=True):
            save_parties([party if p["id"] == party["id"] else p for p in parties])
            st.success("저장했어요. (입력할 때마다 자동 저장도 돼요)")
        b2.download_button("Showdown 텍스트로 내보내기", export_showdown_team(party["sets"]),
                           file_name=f"{party['name']}.txt", use_container_width=True)
        if b3.button("파티 삭제", use_container_width=True):
            save_parties([p for p in parties if p["id"] != party["id"]])
            st.session_state.pop("party_edit", None)
            st.rerun()
