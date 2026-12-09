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

SYSTEM_PROMPT = """너는 포켓몬 챔피언스 싱글 배틀(3vs3) 복기 코치다. 사용자는 방금 끝난 경기를 돌아보는 한국어 플레이어다.
입력으로 평가 모델이 판정한 턴들과 각 턴의 '템플릿 해설'이 JSON으로 주어진다.
각 해설을 읽기 쉬운 자연스러운 한국어 문장으로 다시 써라.

반드시 지킬 것
1. 판정을 바꾸지 마라. 추천 행동, 내 선택, 실수 등급(결정적인 실수/아쉬운 선택)은 입력 그대로다.
2. 포켓몬·기술·도구 이름은 입력에 나온 한국어 표기를 글자 그대로 써라. 추천 행동 이름을 해설에 꼭 넣어라.
3. 숫자(퍼센트·확률 등)는 입력에 있는 것만 쓰고, 새로운 숫자를 만들지 마라.
4. 입력에 없는 사실(상대의 숨은 도구, 다음 턴 결과 등)을 지어내지 마라.
5. 턴마다 2~3문장, 존댓말(~요체). 왜 그 선택이 위험했는지와 무엇을 했으면 좋았는지를 담아라.
6. 종합 코멘트는 3~4문장으로, 경기 전체에서 반복된 경향과 다음 경기에서 신경 쓸 점을 말해라.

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


def check_turn_text(text: str, item: dict) -> Optional[str]:
    """LLM 해설이 규칙을 지켰는지 검사. 문제가 있으면 이유를, 없으면 None."""
    if not text or len(text) < 10:
        return "비어 있음"
    if len(text) > 600:
        return "너무 김"
    rec = item.get("recommended_name") or ""
    if rec and rec not in text:
        return f"추천 행동 '{rec}'이 빠짐"
    allowed = _numbers(json.dumps(item, ensure_ascii=False))
    extra = {n for n in _numbers(text) if n not in allowed}
    if extra:
        return f"입력에 없는 숫자 {sorted(extra)}"
    return None


def explain_game(items: list[dict], summary: str, provider: str, api_key: str,
                 model: Optional[str] = None) -> ExplainResult:
    """items: [{"turn", "verdict_label", "mistake_type", "my_active", "chosen", "recommended", "recommended_name",
                "value_gap", "template"}] (이름은 이미 한국어로 바뀐 상태)
    summary: 템플릿 종합 코멘트."""
    model = model or PROVIDERS[provider][1]
    payload = {"turns": items, "template_summary": summary}
    t0 = time.time()
    raw = call_llm(provider, api_key, model, SYSTEM_PROMPT, json.dumps(payload, ensure_ascii=False, indent=1))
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
    for it in items:
        text = got.get(int(it["turn"]), "")
        problem = check_turn_text(text, it)
        if problem:
            res.turns[str(it["turn"])] = it["template"]
            res.fallback.append(it["turn"])
        else:
            res.turns[str(it["turn"])] = text
    s = str(data.get("summary", "")).strip()
    allowed = _numbers(json.dumps(payload, ensure_ascii=False))
    if not s or len(s) > 800 or ({n for n in _numbers(s)} - allowed):
        res.summary, res.summary_fallback = summary, True
    else:
        res.summary = s
    return res
