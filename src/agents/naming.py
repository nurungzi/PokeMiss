"""Showdown 접속 이름을 프로세스마다 다르게 만든다.

poke-env는 기본으로 "DQNPlayer 1"처럼 이름을 붙이는데, 학습 두 개(또는 학습 + 평가)를 동시에 돌리면
같은 이름이 겹쳐 서버가 접속을 거부한다 (nametaken). 그래서 실행마다 무작위 꼬리표를 붙인다.
"""
import itertools
import random
import string

from poke_env.ps_client.account_configuration import AccountConfiguration

TAG = "".join(random.choices(string.ascii_lowercase + string.digits, k=4))
_count = itertools.count(1)


def account(label: str) -> AccountConfiguration:
    """예: account("DQN") → "DQN-k3f9-1" (Showdown 이름 길이 제한 18자 이내)."""
    return AccountConfiguration(f"{label[:9]}-{TAG}-{next(_count)}"[:18], None)
