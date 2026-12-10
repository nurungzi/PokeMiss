"""API 키 보관 테스트: 평문 파일에 남지 않고, 저장소가 없으면 메모리에만. 실행: python tests/test_secret.py"""
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src")]


def install_fake_keyring(working: bool):
    """운영체제 저장소를 흉내 내는 가짜 keyring."""
    store = {}
    kr_mod = types.ModuleType("keyring")
    backends = types.ModuleType("keyring.backends")
    fail = types.ModuleType("keyring.backends.fail")

    class FailKeyring:
        priority = 0

    class FakeWindowsKeyring:
        priority = 5

    fail.Keyring = FailKeyring
    backends.fail = fail
    kr_mod.backends = backends
    kr_mod.get_keyring = lambda: FakeWindowsKeyring() if working else FailKeyring()
    kr_mod.get_password = lambda s, a: store.get((s, a))
    kr_mod.set_password = lambda s, a, v: store.__setitem__((s, a), v)
    kr_mod.delete_password = lambda s, a: store.pop((s, a), None)
    sys.modules.update({"keyring": kr_mod, "keyring.backends": backends, "keyring.backends.fail": fail})
    return store


def fresh_secret():
    sys.modules.pop("llm.secret", None)
    import llm.secret as secret
    return secret


def test_key_goes_to_os_store_not_settings():
    store = install_fake_keyring(True)
    secret = fresh_secret()
    settings = {"nickname": "나", "llm_provider": "claude", "llm_key": "sk-ant-api03-SECRET-1234"}
    assert secret.migrate_from_settings(settings)
    assert "llm_key" not in settings                       # 파일에서 지워짐
    assert secret.get_key() == "sk-ant-api03-SECRET-1234"   # 저장소에서 읽힘
    assert ("PokeMiss", "llm_api_key") in store
    assert secret.masked(secret.get_key()) == "sk-ant…1234"
    secret.delete_key()
    assert secret.get_key() == ""


def test_without_os_store_key_stays_in_memory_only():
    store = install_fake_keyring(False)
    secret = fresh_secret()
    assert secret.set_key("sk-test-abcdefgh9999") is False  # 저장소 없음 → 메모리
    assert secret.get_key() == "sk-test-abcdefgh9999" and not store


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print(f"통과: {t.__name__}")
    print(f"전체 {len(tests)}개 테스트 통과")
