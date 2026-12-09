"""LLM 해설 (BYOK) — 템플릿 해설을 자연스러운 문장으로 다듬는다.

원칙
- 판정(실수 여부·추천 수·가치 차이)은 평가 모델이 정하고, LLM은 문장만 다듬는다.
- 포켓몬·기술 이름, 숫자, 추천 행동은 우리 데이터 그대로 써야 한다 → 응답을 검사해서 어기면 그 턴은 템플릿 해설로 대신한다.
- 사용자가 등록한 키로 Claude(Anthropic) / OpenAI / Gemini 중 하나를 직접 호출한다 (추가 패키지 없이 requests만 사용).

사용:
    from llm.explain import explain_game, test_connection
    result = explain_game(items, summary, provider="claude", api_key=..., model=None)
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Optional

import requests

PROVIDERS = {
    # 이름: (화면 표시, 기본 모델)
    "claude": ("Claude (Anthropic)", "claude-haiku-5-5"),
    "openai": ("OpenAI", "gpt-4o-mini"),
    "gemini": ("Gemini", "gemini-2.5-flash"),
}
TIMEOUT = 60

SYSTEM_PROMPT = """너는 포켓몬 챔피언스 싱글 배틀(3vs3, 레벨 50) 복기 코치다. 사용자는 방금 끝난 경기를 돌아보는 한국어 플레이어다.
입력 JSON
- context: 경기 결과, 양쪽 선출, 턴마다 실제로 일어난 일(경기_흐름)과 판정
- turns: 평가 모델이 실수·아쉬운 선택으로 판정한 턴들. 각 턴에
  · 판정(verdict_label), 내 선택(chosen), 추천 행동(recommended), 템플릿 해설(template)
  · 근거: 그 턴 상황(양쪽 HP·상태·랭크·도구, 상대가 먼저 움직일 확률, 상대의 가장 위험한 공격)과
          후보 행동별 예상 결과(예상 데미지 %, 이번 턴 쓰러뜨릴 확률 %, 교체 시 받을 피해 %)
  · 근거.상대_실제_행동(있을 때): 상대가 실제로 교체했다면, 교체해 들어온 포켓몬에게 내 선택과 추천 행동이 실제로 어땠을지
  · 이번_턴_실제_결과, 다음_턴_실제_결과: 기록된 실제 HP 변화·기절
- template_summary: 템플릿 종합 코멘트

할 일
1. 턴마다 3~4문장 해설: ① 그 턴 상황을 한 줄로 짚고 ② 내 선택이 왜 위험하거나 손해였는지를 근거의 수치로 설명하고
   ③ 추천 행동을 했다면 어떻게 됐을지 근거의 예상 결과로 보여 주고 ④ 실제 결과가 그 판단과 어떻게 이어졌는지 연결해라.
   (예: 실제로 그 턴에 쓰러졌다면 그 사실을, 운 요소가 있었다면 그것도 구분해서)
2. 종합 코멘트 4~5문장: 경기_흐름에서 승부가 갈린 턴, 실수들 사이의 공통점(반복되는 습관),
   다음 경기에서 바로 써먹을 구체적인 조언 1~2개.

게임 규칙 (이와 다르게 설명하지 마라)
- 교체는 두 종류이고 순서 규칙이 다르다. 행동 표기로 구분하라.
  · 일반 교체("일반 교체 → 포켓몬", chosen·recommended·후보_행동에서는 "교체 → 포켓몬"): 스피드와 관계없이 항상 기술보다 먼저 처리된다. 상대가 일반 교체한 턴에는
    플레이어님의 기술이 교체해 들어온 포켓몬에게 맞는다. 이런 턴에는 '상대가 먼저 움직일 확률'을 언급하지 마라.
  · 기술로 하는 교체("유턴(기술로 교체 → 포켓몬)"처럼 기술 이름 뒤에 교체가 붙은 것: 유턴·퀵턴·볼트체인지·막말내뱉기·바톤터치 등):
    공격(또는 변화) 기술이라 다른 기술과 똑같이 우선도 → 스피드 순서로 처리되고, 기술을 쓴 직후에 교체된다.
    먼저 움직이면 상대의 공격은 교체해 들어온 포켓몬이 맞고, 나중에 움직이면 원래 포켓몬이 공격을 맞은 뒤 교체된다.
    이런 턴에는 누가 먼저 움직였는지가 중요하다.
  · 드래곤테일·울부짖기 등으로 끌려 나온 강제 교체("강제로 교체됨")는 플레이어님이 고른 행동이 아니다.
- 기술끼리는 우선도가 높은 쪽이 먼저, 우선도가 같으면 스피드가 빠른 쪽이 먼저다.
- 기합의띠·옹골참은 HP가 가득일 때 한 방에 쓰러지지 않고 1을 남긴다 (연속기 제외).
- 판정은 '그 턴을 고를 때 알 수 있던 정보' 기준이다. 상대_실제_행동이 있으면 판단 시점 평가와 실제 결과를 구분해서 말해라.
  특히 추천 행동이 교체해 들어온 포켓몬에게 통하지 않았다면, 그 점을 분명히 인정하고 상대의 교체를 읽는 관점에서 설명해라.

반드시 지킬 것
- 사용자를 "플레이어님"으로 부르고, 사용자의 포켓몬과 선택은 "플레이어님의 몰드류", "플레이어님이 고른 칼춤"처럼 써라.
  "제가", "내가" 같은 1인칭은 쓰지 마라 (너는 코치이지 플레이어가 아니다). 상대는 "상대 에이스번"처럼 써라.
- 판정을 바꾸지 마라. 추천 행동, 내 선택, 판정 등급은 입력 그대로다. 추천 행동 이름을 턴 해설에 꼭 넣어라.
- 포켓몬·기술·도구 이름은 입력에 나온 한국어 표기 그대로 써라.
- 숫자는 입력에 있는 것만 써라. 새 숫자를 계산하거나 지어내지 마라. '평가값_최선대비'와 value_gap 숫자는 직접 말하지 말고
  "차이가 컸다/작았다"로만 표현해라.
- 입력에 없는 사실(상대의 숨은 도구·특성, 기록에 없는 일)을 단정하지 마라. 추측이면 "~일 수 있어요"로 써라.
- 존댓말(~요체), 친근하지만 군더더기 없이. 마크다운·이모지 없이 평문으로.

출력은 다른 말 없이 JSON 하나만:
{"turns": [{"turn": 턴 번호, "text": "해설"}], "summary": "종합 코멘트"}"""


class LLMError(Exception):
    """사용자에게 그대로 보여 줄 수 있는 한국어 오류."""


@dataclass
class ExplainResult:
    provider: str
    model: str
    turns: dict = field(default_factory=dict)        # {턴 번호(str): 해설}
    summary: str = ""
    fallback: list = field(default_factory=list)     # 검사에 걸려 템플릿으로 대신한 턴 번호
    summary_fallback: bool = False
    seconds: float = 0.0

    def to_dict(self) -> dict:
        return {"provider": self.provider, "model": self.model, "turns": self.turns, "summary": self.summary,
                "fallback": self.fallback, "summary_fallback": self.summary_fallback,
                "seconds": round(self.seconds, 1), "created": time.strftime("%Y-%m-%dT%H:%M:%S")}


# ---------------------------------------------------------------------------
# 제공자별 호출
# ---------------------------------------------------------------------------
def _http_error(resp: requests.Response, provider: str) -> LLMError:
    try:
        body = resp.json()
        msg = (body.get("error") or {}).get("message") if isinstance(body.get("error"), dict) else body.get("error")
    except Exception:
        msg = resp.text[:200]
    name = PROVIDERS[provider][0]
    if resp.status_code in (401, 403):
        return LLMError(f"{name} API 키가 올바르지 않거나 권한이 없어요. 설정에서 키를 확인해 주세요. ({msg})")
    if resp.status_code == 404:
        return LLMError(f"{name}에서 모델을 찾을 수 없어요. 설정의 모델 이름을 확인해 주세요. ({msg})")
    if resp.status_code == 429:
        return LLMError(f"{name} 요청 한도를 넘었거나 크레딧이 부족해요. 잠시 후 다시 시도해 주세요. ({msg})")
    return LLMError(f"{name} 호출 실패 (HTTP {resp.status_code}): {msg}")


def call_llm(provider: str, api_key: str, model: Optional[str], system: str, user: str,
             max_tokens: int = 2000) -> str:
    """LLM을 한 번 호출해 텍스트 응답을 돌려준다."""
    if provider not in PROVIDERS:
        raise LLMError(f"지원하지 않는 제공자예요: {provider}")
    if not api_key:
        raise LLMError("API 키가 없어요. 설정에서 키를 등록해 주세요.")
    model = model or PROVIDERS[provider][1]
    try:
        if provider == "claude":
            r = requests.post("https://api.anthropic.com/v1/messages", timeout=TIMEOUT,
                              headers={"x-api-key": api_key, "anthropic-version": "2023-06-01",
                                       "content-type": "application/json"},
                              json={"model": model, "max_tokens": max_tokens, "system": system,
                                    "messages": [{"role": "user", "content": user}]})
            if r.status_code != 200:
                raise _http_error(r, provider)
            return "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
        if provider == "openai":
            r = requests.post("https://api.openai.com/v1/chat/completions", timeout=TIMEOUT,
                              headers={"Authorization": f"Bearer {api_key}", "content-type": "application/json"},
                              json={"model": model, "max_tokens": max_tokens,
                                    "messages": [{"role": "system", "content": system},
                                                 {"role": "user", "content": user}]})
            if r.status_code != 200:
                raise _http_error(r, provider)
            return r.json()["choices"][0]["message"]["content"] or ""
        # gemini
        r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                          timeout=TIMEOUT, headers={"x-goog-api-key": api_key, "content-type": "application/json"},
                          json={"systemInstruction": {"parts": [{"text": system}]},
                                "contents": [{"role": "user", "parts": [{"text": user}]}],
                                "generationConfig": {"maxOutputTokens": max_tokens}})
        if r.status_code != 200:
            raise _http_error(r, provider)
        cands = r.json().get("candidates") or []
        return "".join(p.get("text", "") for p in ((cands[0].get("content") or {}).get("parts") or [])) if cands else ""
    except requests.Timeout:
        raise LLMError(f"{PROVIDERS[provider][0]} 응답이 {TIMEOUT}초 안에 오지 않았어요. 다시 시도해 주세요.")
    except requests.ConnectionError:
        raise LLMError("인터넷에 연결할 수 없어요. 연결을 확인해 주세요.")


def test_connection(provider: str, api_key: str, model: Optional[str] = None) -> str:
    """키·모델이 동작하는지 짧게 확인한다. 성공하면 응답 앞부분을 돌려준다."""
    out = call_llm(provider, api_key, model, "짧게 한국어로만 답해.", "연결 확인: '연결 성공'이라고만 답해.",
                   max_tokens=20)
    if not out.strip():
        raise LLMError("응답이 비어 있어요. 모델 이름을 확인해 주세요.")
    return out.strip()[:40]


# ---------------------------------------------------------------------------
# 해설 만들기 + 검사
# ---------------------------------------------------------------------------
_NUM = re.compile(r"\d+(?:\.\d+)?")


def _numbers(text: str) -> set:
    return set(_NUM.findall(text or ""))


def _parse_json(text: str) -> dict:
    text = text.strip()
    m = re.search(r"\{.*\}", text, re.S)       # ```json ... ``` 같은 감싸기 제거
    if not m:
        raise ValueError("JSON 없음")
    return json.loads(m.group(0))


def check_turn_text(text: str, item: dict, context_numbers: Optional[set] = None) -> Optional[str]:
    """LLM 해설이 규칙을 지켰는지 검사. 문제가 있으면 이유를, 없으면 None."""
    if not text or len(text) < 10:
        return "비어 있음"
    if len(text) > 900:
        return "너무 김"
    rec = item.get("recommended_name") or ""
    if rec and rec not in text:
        return f"추천 행동 '{rec}'이 빠짐"
    allowed = _numbers(json.dumps(item, ensure_ascii=False)) | (context_numbers or set())
    extra = {n for n in _numbers(text) if n not in allowed}
    if extra:
        return f"입력에 없는 숫자 {sorted(extra)}"
    return None


def explain_game(items: list[dict], summary: str, provider: str, api_key: str,
                 model: Optional[str] = None, context: Optional[dict] = None) -> ExplainResult:
    """items: [{"turn", "verdict_label", "mistake_type", "my_active", "chosen", "recommended", "recommended_name",
                "value_gap", "template"}] (이름은 이미 한국어로 바뀐 상태)
    summary: 템플릿 종합 코멘트."""
    model = model or PROVIDERS[provider][1]
    payload = {"context": context or {}, "turns": items, "template_summary": summary}
    t0 = time.time()
    raw = call_llm(provider, api_key, model, SYSTEM_PROMPT, json.dumps(payload, ensure_ascii=False, indent=1),
                   max_tokens=3000)
    res = ExplainResult(provider=provider, model=model, seconds=time.time() - t0)
    try:
        data = _parse_json(raw)
    except Exception:
        # 형식이 깨지면 전부 템플릿으로
        res.turns = {str(it["turn"]): it["template"] for it in items}
        res.fallback = [it["turn"] for it in items]
        res.summary, res.summary_fallback = summary, True
        return res
    got = {int(t.get("turn", -1)): str(t.get("text", "")).strip() for t in data.get("turns", []) if isinstance(t, dict)}
    ctx_nums = _numbers(json.dumps(context or {}, ensure_ascii=False))   # 경기 흐름의 다른 턴 수치는 연결 설명에 써도 됨
    for it in items:
        text = got.get(int(it["turn"]), "")
        problem = check_turn_text(text, it, ctx_nums)
        if problem:
            res.turns[str(it["turn"])] = it["template"]
            res.fallback.append(it["turn"])
        else:
            res.turns[str(it["turn"])] = text
    s = str(data.get("summary", "")).strip()
    allowed = _numbers(json.dumps(payload, ensure_ascii=False))
    if not s or len(s) > 1200 or ({n for n in _numbers(s)} - allowed):
        res.summary, res.summary_fallback = summary, True
    else:
        res.summary = s
    return res
