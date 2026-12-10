"""화면 공통: 디자인(기획 때 만든 UI 데모 기준), 저장소, 데이터 도우미."""
from __future__ import annotations

import json
import re
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "src", ROOT / "src" / "env", ROOT / "src" / "parser", ROOT / "src" / "eval"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from env.champions_calc import default_data, to_id  # noqa: E402

USER_DIR = ROOT / "data" / "user"
GAMES_DIR = USER_DIR / "games"
from env.regulation import REG_LABEL as REGULATION  # noqa: E402

# 디자인 토큰 (UI 데모 기준) — 라이트/다크 팔레트를 CSS 변수로 두고, 화면 코드는 var(--pm-…)만 쓴다
PALETTES = {
    "light": {"navy": "#1E3F8A", "navy-solid": "#1E3F8A", "navy-bg": "#E8EEFB", "navy-soft": "#9FB5E8",
              "orange": "#B3461A", "orange-solid": "#B3461A", "orange-bg": "#FCEDE5", "orange-soft": "#E08A5C",
              "orange-line": "#F3C9B5", "orange-ink": "#8A3713", "green": "#1F7A4D", "green-bg": "#E5F3EC",
              "green-line": "#BFE3CF", "warn": "#8A6400", "warn-bg": "#FFF4D6", "purple": "#7C5CC4",
              "ink": "#16181D", "sub": "#4A505C", "muted": "#9AA1AD", "line": "#DDE1E8", "track": "#EEF0F4",
              "bg": "#F4F5F8", "card": "#FFFFFF", "row-hit": "#FFF7F3"},
    "dark": {"navy": "#8FB0F5", "navy-solid": "#3B63C4", "navy-bg": "#1C2A47", "navy-soft": "#3D5A99",
             "orange": "#F0905F", "orange-solid": "#C9562A", "orange-bg": "#3A2218", "orange-soft": "#B8693F",
             "orange-line": "#5C3522", "orange-ink": "#F6B898", "green": "#5CC892", "green-bg": "#14301F",
             "green-line": "#24543A", "warn": "#E8C35A", "warn-bg": "#3A3112", "purple": "#B39CF0",
             "ink": "#E8EAEE", "sub": "#A3A9B5", "muted": "#6B7280", "line": "#2C313B", "track": "#2A2F38",
             "bg": "#0F1115", "card": "#181B21", "row-hit": "#2A1C16"},
}
_V = lambda k: f"var(--pm-{k})"  # noqa: E731
NAVY, NAVY_SOLID, NAVY_BG, NAVY_SOFT = _V("navy"), _V("navy-solid"), _V("navy-bg"), _V("navy-soft")
ORANGE, ORANGE_SOLID, ORANGE_BG, ORANGE_SOFT = _V("orange"), _V("orange-solid"), _V("orange-bg"), _V("orange-soft")
ORANGE_LINE, ORANGE_INK = _V("orange-line"), _V("orange-ink")
GREEN, GREEN_BG, GREEN_LINE = _V("green"), _V("green-bg"), _V("green-line")
WARN, WARN_BG, PURPLE, MUTED = _V("warn"), _V("warn-bg"), _V("purple"), _V("muted")
INK, SUB, LINE, BG, CARD, TRACK, ROW_HIT = _V("ink"), _V("sub"), _V("line"), _V("bg"), _V("card"), _V("track"), _V("row-hit")
STATUS_KO = {None: "상태이상 없음", "brn": "화상", "par": "마비", "psn": "독", "tox": "맹독", "slp": "잠듦", "frz": "얼음"}
STATUS_OPTIONS = [None, "brn", "par", "psn", "tox", "slp", "frz"]
WEATHER_KO = {None: "없음", "SunnyDay": "쾌청", "RainDance": "비", "Sandstorm": "모래바람", "Snowscape": "설경"}
STAT_KO = {"hp": "HP", "atk": "공격", "def": "방어", "spa": "특수공격", "spd": "특수방어", "spe": "스피드"}


def theme_mode() -> str:
    """설정에서 고른 테마. 처음에는 브라우저(Streamlit)의 테마를 따른다."""
    mode = load_settings().get("theme")
    if mode in PALETTES:
        return mode
    try:
        return st.context.theme.type or "light"
    except Exception:
        return "light"


def apply_theme(mode: str = None):
    """Streamlit 위젯 색도 같은 팔레트로 맞춘다 (다음 실행부터 반영되므로 바꾼 뒤에는 st.rerun())."""
    mode = mode or theme_mode()
    p = PALETTES[mode]
    opts = {"theme.base": mode, "theme.primaryColor": p["navy-solid"], "theme.backgroundColor": p["bg"],
            "theme.secondaryBackgroundColor": p["card"], "theme.textColor": p["ink"]}
    try:
        from streamlit import config as _cfg
        for k, v in opts.items():
            if _cfg.get_option(k) != v:
                _cfg.set_option(k, v)
    except Exception:
        pass
    try:   # 다음에 앱을 켤 때도 같은 테마로 시작
        cfg = ROOT / ".streamlit" / "config.toml"
        text = "[theme]\n" + "".join(f'{k.split(".")[1]} = "{v}"\n' for k, v in opts.items())
        if not cfg.exists() or cfg.read_text(encoding="utf-8") != text:
            cfg.parent.mkdir(exist_ok=True)
            cfg.write_text(text, encoding="utf-8")
    except Exception:
        pass
    return mode


def inject_css():
    mode = apply_theme()
    pal = "".join(f"--pm-{k}: {v};" for k, v in PALETTES[mode].items())
    st.markdown(f"""
<style>
:root {{ {pal} }}
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+KR:wght@400;500;600;700&family=IBM+Plex+Mono:wght@500&display=swap');
html, body, [class*="css"], .stMarkdown, .stButton button, input, textarea, select {{ font-family: 'IBM Plex Sans KR', sans-serif; }}
.stApp {{ background: {BG}; color: {INK}; }}
.stApp [data-testid="stWidgetLabel"] p, .stApp label, .stApp .stMarkdown p, .stApp .stCaption {{ color: {INK}; }}
.stApp [data-testid="stCaptionContainer"] {{ color: {SUB}; }}
.block-container, [data-testid="stMainBlockContainer"] {{ padding-top: 4.2rem !important; max-width: 1180px; }}
section[data-testid="stSidebar"] {{ background: {CARD}; border-right: 1px solid {LINE}; }}
.pm-logo {{ font-weight: 700; font-size: 1.45rem; color: {INK}; letter-spacing: -0.02em; }}
.pm-logo b {{ color: {NAVY}; }}
.pm-chip {{ display:inline-block; padding: 3px 10px; border-radius: 999px; background:{NAVY_BG}; color:{NAVY};
           font-size: .78rem; font-weight: 600; }}
.pm-card {{ background:{CARD}; border:1px solid {LINE}; border-radius: 12px; padding: 18px 20px; margin-bottom: 14px; }}
.pm-hero {{ background:{CARD}; border:1px solid {LINE}; border-radius: 14px; padding: 26px 28px; margin-bottom: 14px; }}
.pm-h1 {{ font-size: 1.5rem; font-weight: 700; color:{INK}; margin: 0 0 6px 0; }}
.pm-h2 {{ font-size: 1.05rem; font-weight: 700; color:{INK}; margin: 0 0 10px 0; }}
.pm-sub {{ color:{SUB}; font-size: .88rem; }}
.pm-mono {{ font-family: 'IBM Plex Mono', monospace; }}
.pm-badge {{ display:inline-block; padding: 2px 9px; border-radius: 6px; font-size: .78rem; font-weight: 700; }}
.pm-stat {{ background:{CARD}; border:1px solid {LINE}; border-radius: 12px; padding: 14px 16px; }}
.pm-stat .v {{ font-size: 1.45rem; font-weight: 700; color:{INK}; }}
.pm-stat .l {{ font-size: .8rem; color:{SUB}; }}
.pm-bar {{ height: 8px; border-radius: 999px; background:{TRACK}; overflow:hidden; }}
.pm-bar > div {{ height: 100%; border-radius: 999px; }}
.pm-row {{ display:flex; justify-content:space-between; align-items:center; padding: 10px 0; border-bottom: 1px solid {TRACK}; }}
.pm-table {{ width:100%; border-collapse: collapse; font-size: .9rem; }}
.pm-table th {{ text-align:left; color:{SUB}; font-weight:600; font-size:.8rem; padding: 8px 10px; border-bottom:1px solid {LINE}; }}
.pm-table td {{ padding: 9px 10px; border-bottom: 1px solid {TRACK}; }}
.pm-step {{ display:inline-flex; align-items:center; gap:8px; margin-right: 18px; color:{SUB}; font-weight:600; }}
.pm-step .n {{ width:24px; height:24px; border-radius:999px; display:inline-flex; align-items:center; justify-content:center;
              background:{TRACK}; color:{SUB}; font-size:.8rem; }}
.pm-step.on {{ color:{NAVY}; }} .pm-step.on .n {{ background:{NAVY_SOLID}; color:#FFFFFF; }}
.pm-note {{ color:{SUB}; font-size:.78rem; margin-top: 6px; }}
div.stButton > button[kind="primary"] {{ background:{NAVY_SOLID}; border-color:{NAVY_SOLID}; color:#FFFFFF; }}
</style>""", unsafe_allow_html=True)


def card(html: str, cls: str = "pm-card", style: str = ""):
    st.markdown(f"<div class='{cls}' style='{style}'>{html}</div>", unsafe_allow_html=True)


def bar(value: float, max_value: float, color: str) -> str:
    w = 0 if max_value <= 0 else max(2, min(100, round(100 * value / max_value)))
    return f"<div class='pm-bar'><div style='width:{w}%; background:{color}'></div></div>"


def result_badge(result: str) -> str:
    color, bgc = (GREEN, GREEN_BG) if result == "승리" else ((ORANGE, ORANGE_BG) if result == "패배" else (SUB, TRACK))
    return f"<span class='pm-badge' style='color:{color}; background:{bgc}'>{result}</span>"


# ---------------------------------------------------------------------------
# 저장소 (이 PC에만 저장: data/user/)
# ---------------------------------------------------------------------------
def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def load_parties() -> list[dict]:
    return _read(USER_DIR / "parties.json", [])


def save_parties(parties: list[dict]):
    _write(USER_DIR / "parties.json", parties)


def get_party(pid: str):
    return next((p for p in load_parties() if p["id"] == pid), None)


def load_settings() -> dict:
    """설정 (API 키는 여기 없다 — llm.secret으로 운영체제 저장소에 따로 보관)."""
    from llm.secret import migrate_from_settings
    raw = _read(USER_DIR / "settings.json", {})
    if migrate_from_settings(raw):            # 예전 버전의 평문 키를 옮기고 파일에서 지운다
        _write(USER_DIR / "settings.json", raw)
    return {"nickname": "나", "quick_mode": False, "auto_order": True, **raw}


def save_settings(s: dict):
    s = {k: v for k, v in s.items() if k != "llm_key"}   # 키는 절대 파일에 쓰지 않는다
    _write(USER_DIR / "settings.json", s)


def load_games() -> list[dict]:
    games = [_read(p, None) for p in sorted(GAMES_DIR.glob("*.json"))]
    games = [g for g in games if g]
    return sorted(games, key=lambda g: g.get("created", ""), reverse=True)


def load_game(gid: str):
    return _read(GAMES_DIR / f"{gid}.json", None)


def save_game(game: dict):
    game["updated"] = datetime.now().isoformat(timespec="seconds")
    _write(GAMES_DIR / f"{game['id']}.json", game)


def delete_game(gid: str):
    p = GAMES_DIR / f"{gid}.json"
    if p.exists():
        p.unlink()


def new_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]


# ---------------------------------------------------------------------------
# 데이터 도우미
# ---------------------------------------------------------------------------
@st.cache_resource
def data():
    return default_data()


@st.cache_data
def legal_species() -> list[str]:
    d = data()
    names = [v["name"] for v in d.species.values() if v.get("legal") and not v.get("isMega")]
    return ko_sorted(names, "species")


@st.cache_data
def all_items() -> list[str]:
    return ko_sorted((v["name"] for v in data().items.values()), "items")


@st.cache_data
def natures() -> list[str]:
    return ko_sorted((v["name"] for v in data().natures.values()), "natures")


def species_info(name: str):
    return data().species.get(to_id(name)) if name else None


def learnset_names(name: str) -> list[str]:
    d = data()
    sid = to_id(name)
    ids = d.learnsets.get(sid) or []
    if not ids:   # 폼은 기본 종의 기술을 쓴다
        base = d.species.get(sid, {}).get("baseSpecies")
        ids = d.learnsets.get(to_id(base), []) if base else []
    return ko_sorted((d.moves[m]["name"] for m in ids if m in d.moves), "moves")


def move_info(name: str) -> dict:
    return data().moves.get(to_id(name), {})


def has_mega(name: str) -> bool:
    base = species_info(name)
    return bool(base) and any(f["isMega"] and f["baseSpecies"] == base["name"] for f in data().species.values())


# ---------------------------------------------------------------------------
# 한국어 이름 (data/processed/champions/ko_names.json, tools/make_ko_names.py로 생성)
# 저장·분석은 영어 이름 그대로 하고, 화면에 보여 줄 때만 한국어로 바꾼다.
# ---------------------------------------------------------------------------
@st.cache_resource
def _ko_tables():
    path = ROOT / "data" / "processed" / "champions" / "ko_names.json"
    try:
        tables = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        tables = {}
    flat = {}
    for kind in ("natures", "abilities", "items", "moves", "species"):   # 뒤에 오는 종류가 우선
        flat.update(tables.get(kind, {}))
    d = data()
    english = set()
    for table in (d.species, d.moves, d.items, d.abilities, d.natures):
        english.update(v["name"] for v in table.values() if to_id(v["name"]) in flat)
    names = sorted(english, key=len, reverse=True)
    pattern = re.compile(r"(?<![A-Za-z])(" + "|".join(map(re.escape, names)) + r")(?![A-Za-z])") if names else None
    return tables, flat, pattern


def ko(name, kind: str = None) -> str:
    """영어 이름 하나를 한국어로 (없으면 원래 이름)."""
    if not name:
        return name or ""
    tables, flat, _ = _ko_tables()
    table = tables.get(kind, {}) if kind else flat
    return table.get(to_id(name)) or flat.get(to_id(name)) or name


def ko_text(text) -> str:
    """문장 안의 영어 포켓몬·기술·도구·특성 이름을 모두 한국어로."""
    if not text:
        return text or ""
    _, flat, pattern = _ko_tables()
    if pattern is None:
        return str(text)
    return pattern.sub(lambda m: flat.get(to_id(m.group(1)), m.group(1)), str(text))


def ko_sorted(names, kind: str = None) -> list:
    """한국어 가나다순 정렬."""
    return sorted(names, key=lambda n: ko(n, kind))


def fmt_date(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%m/%d %H:%M")
    except Exception:
        return iso or "-"


@st.cache_resource(show_spinner="분석 모델을 불러오는 중...")
def get_reviewer(model_name: str):
    from review import Reviewer
    path = ROOT / "models" / f"{model_name}.npz"
    if not path.exists():
        cands = sorted((ROOT / "models").glob("*.npz"))
        path = cands[-1]
    return Reviewer(path)


def available_models() -> list[str]:
    return sorted(p.stem for p in (ROOT / "models").glob("*.npz"))


def current_model() -> str:
    """항상 가장 최신 모델을 쓴다: dqn_vN 중 N이 가장 큰 완성본 (사전학습 중간본 _pretrain 등은 제외)."""
    best, best_v = "", -1
    for name in available_models():
        m = re.fullmatch(r"dqn_v(\d+)", name)
        if m and int(m.group(1)) > best_v:
            best, best_v = name, int(m.group(1))
    return best or (available_models() or [""])[-1]


def nav(page: str, **state):
    """다른 화면으로 이동 (버튼 콜백에서 호출)."""
    st.session_state["page"] = page
    for k, v in state.items():
        st.session_state[k] = v
