"""LLM API 키 보관 — 설정 파일(평문) 대신 운영체제의 자격 증명 저장소를 쓴다.

- Windows: 자격 증명 관리자(Windows Credential Manager) — 현재 Windows 사용자 계정으로 암호화되어 저장
- macOS: 키체인 / Linux: Secret Service (GNOME Keyring 등)
(keyring 패키지가 운영체제별 저장소를 골라 준다)

저장소를 쓸 수 없는 환경이면 키를 파일에 쓰지 않고, 앱을 켜 둔 동안 메모리에만 둔다.
예전 버전이 data/user/settings.json에 평문으로 저장한 키는 migrate_from_settings()가 옮기고 파일에서 지운다.
"""
from __future__ import annotations

SERVICE = "PokeMiss"
ACCOUNT = "llm_api_key"
_memory: dict = {}          # 저장소를 못 쓸 때 이번 실행 동안만 기억


def _keyring():
    try:
        import keyring
        from keyring.backends import fail
        kr = keyring.get_keyring()
        if isinstance(kr, fail.Keyring) or getattr(kr, "priority", 1) <= 0:
            return None
        return keyring
    except Exception:
        return None


def storage_name() -> str:
    """화면에 보여 줄 저장 위치 이름."""
    kr = _keyring()
    if kr is None:
        return "이번 실행 동안 메모리에만 (이 PC에서는 안전한 저장소를 쓸 수 없어요)"
    name = type(kr.get_keyring()).__module__
    if "Windows" in name or "win" in name.lower():
        return "Windows 자격 증명 관리자"
    if "macOS" in name or "OS_X" in name:
        return "macOS 키체인"
    return "운영체제 자격 증명 저장소"


def get_key() -> str:
    kr = _keyring()
    if kr is not None:
        try:
            return kr.get_password(SERVICE, ACCOUNT) or ""
        except Exception:
            pass
    return _memory.get(ACCOUNT, "")


def set_key(key: str) -> bool:
    """키를 저장한다. 운영체제 저장소에 저장되면 True, 메모리에만 두었으면 False."""
    key = (key or "").strip()
    if not key:
        return delete_key() or True
    kr = _keyring()
    if kr is not None:
        try:
            kr.set_password(SERVICE, ACCOUNT, key)
            _memory.pop(ACCOUNT, None)
            return True
        except Exception:
            pass
    _memory[ACCOUNT] = key
    return False


def delete_key() -> bool:
    _memory.pop(ACCOUNT, None)
    kr = _keyring()
    if kr is not None:
        try:
            kr.delete_password(SERVICE, ACCOUNT)
        except Exception:
            pass
    return False


def masked(key: str) -> str:
    """화면 표시용: 앞 6자 + … + 뒤 4자."""
    if not key:
        return ""
    return f"{key[:6]}…{key[-4:]}" if len(key) > 12 else "●●●●"


def migrate_from_settings(settings: dict) -> bool:
    """settings에 평문 키(llm_key)가 있으면 저장소로 옮기고 settings에서 지운다. 바뀌었으면 True."""
    if "llm_key" not in settings:
        return False
    old = settings.pop("llm_key") or ""
    if old and not get_key():
        set_key(old)
    return True
