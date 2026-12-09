"""LLM 해설 검사 테스트 (실제 API는 부르지 않고 응답을 흉내 낸다). 실행: python tests/test_llm_explain.py"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src")]

import llm.explain as ex  # noqa: E402

ITEMS = [
    {"turn": 2, "verdict_label": "결정적인 실수", "mistake_type": "위험한 상황에서 랭크업", "my_active": "몰드류",
     "chosen": "칼춤", "recommended": "지진", "recommended_name": "지진", "value_gap": 2.12,
     "template": "상대 에이스번의 플레어드라이브에 100% 확률로 쓰러질 수 있는 상황에서 랭크업을 했어요. 추천 수 지진은(는) 예상 데미지 100%, 100% 확률로 쓰러뜨릴 수 있었어요."},
    {"turn": 5, "verdict_label": "아쉬운 선택", "mistake_type": "교체 타이밍 놓침", "my_active": "히드런",
     "chosen": "마그마스톰", "recommended": "교체 → 아머까오", "recommended_name": "아머까오", "value_gap": 0.9,
     "template": "상대가 지면 기술을 가졌을 수 있어요."},
]


def fake(reply):
    ex.call_llm = lambda *a, **k: reply


def test_good_reply_is_used():
    fake(json.dumps({"turns": [
        {"turn": 2, "text": "에이스번의 플레어드라이브에 100% 쓰러지는 상황이라 칼춤보다 지진으로 먼저 쓰러뜨리는 게 안전했어요."},
        {"turn": 5, "text": "상대가 지면 기술을 가졌을 수 있으니 아머까오로 교체하는 편이 나았어요."}],
        "summary": "랭크업 타이밍을 조심하면 좋아요."}, ensure_ascii=False))
    r = ex.explain_game(ITEMS, "템플릿 요약", "claude", "k")
    assert not r.fallback and not r.summary_fallback, r
    assert "지진" in r.turns["2"]


def test_invented_number_or_missing_recommendation_falls_back():
    fake("```json\n" + json.dumps({"turns": [
        {"turn": 2, "text": "칼춤 대신 지진을 썼다면 87% 확률로 이겼어요."},           # 없는 숫자
        {"turn": 5, "text": "히드런은 그냥 공격하는 게 좋았어요. 다음엔 신중하게."}],   # 추천(아머까오) 빠짐
        "summary": "좋았어요."}, ensure_ascii=False) + "\n```")
    r = ex.explain_game(ITEMS, "템플릿 요약", "claude", "k")
    assert r.fallback == [2, 5], r.fallback
    assert r.turns["2"] == ITEMS[0]["template"]


def test_broken_json_uses_template_everywhere():
    fake("죄송해요, 지금은 답할 수 없어요.")
    r = ex.explain_game(ITEMS, "템플릿 요약", "claude", "k")
    assert r.fallback == [2, 5] and r.summary == "템플릿 요약" and r.summary_fallback


def test_missing_key_is_friendly_error():
    import importlib
    importlib.reload(ex)
    try:
        ex.call_llm("claude", "", None, "s", "u")
        raise AssertionError("키 없이 통과하면 안 됨")
    except ex.LLMError as e:
        assert "API 키" in str(e)


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print(f"통과: {t.__name__}")
    print(f"전체 {len(tests)}개 테스트 통과")
