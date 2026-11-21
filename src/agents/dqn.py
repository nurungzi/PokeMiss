"""행동 마스킹 Double DQN (numpy 구현).

왜 numpy인가
------------
상태 301차원 → 은닉층 256 x 2 → 행동 10개의 작은 신경망이라 GPU 이점이 거의 없고,
학습 속도는 대전 시뮬레이션이 좌우한다. 의존성 없이 노트북 CPU에서도 그대로 추론할 수 있다.

핵심
----
- 불가능한 행동은 Q값을 -inf로 막고 고른다 (행동 선택과 목표값 계산 모두)
- Double DQN: 다음 상태의 행동은 온라인 망으로 고르고, 값은 목표 망으로 평가
- 탐험: epsilon 확률로 (반은 휴리스틱 봇의 선택, 반은 무작위). 좋은 경험이 초반부터 쌓여 학습이 빨라진다
- 보상: 승리 +1 / 패배 -1, 상대 기절 +0.1 / 내 기절 -0.1
- 휴리스틱 사전학습 (DQfD 방식): 먼저 휴리스틱 봇이 둔 경기를 '시범'으로 모아, 시범 행동의 Q값이
  다른 행동보다 최소 margin만큼 크도록 학습한다(큰 마진 손실). 강화학습 초반에는 시범 데이터를 섞어
  휴리스틱 수준 밑으로 무너지지 않게 하고, 점점 비중(demo_weight)을 줄여 0으로 만든다.
  → 마진 손실 때문에 시범에 없던 행동의 Q값이 지나치게 낮아지는 문제(실수 점수 과장)를 강화학습이 바로잡는다.
- Q값 = 그 행동을 했을 때 기대되는 최종 보상 → 복기 평가에서 Q(최선) - Q(내 선택)이 실수 점수
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path
from typing import Optional

import numpy as np

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agents.heuristic import HeuristicPlayer  # noqa: E402
from env.state import N_ACTIONS, STATE_SIZE, StateEncoder, action_to_order, order_to_action  # noqa: E402


# ---------------------------------------------------------------------------
# 신경망 (numpy MLP + Adam)
# ---------------------------------------------------------------------------
class QNetwork:
    def __init__(self, in_dim: int = STATE_SIZE, hidden: int = 256, out_dim: int = N_ACTIONS, seed: int = 0):
        rng = np.random.default_rng(seed)
        self.p = {
            "W1": rng.normal(0, np.sqrt(2 / in_dim), (in_dim, hidden)).astype(np.float32),
            "b1": np.zeros(hidden, np.float32),
            "W2": rng.normal(0, np.sqrt(2 / hidden), (hidden, hidden)).astype(np.float32),
            "b2": np.zeros(hidden, np.float32),
            "W3": rng.normal(0, np.sqrt(1 / hidden), (hidden, out_dim)).astype(np.float32),
            "b3": np.zeros(out_dim, np.float32),
        }
        self.m = {k: np.zeros_like(v) for k, v in self.p.items()}
        self.v = {k: np.zeros_like(v) for k, v in self.p.items()}
        self.t = 0

    def forward(self, x: np.ndarray, keep: bool = False):
        h1p = x @ self.p["W1"] + self.p["b1"]
        h1 = np.maximum(h1p, 0)
        h2p = h1 @ self.p["W2"] + self.p["b2"]
        h2 = np.maximum(h2p, 0)
        q = h2 @ self.p["W3"] + self.p["b3"]
        if keep:
            self._cache = (x, h1p, h1, h2p, h2)
        return q

    def backward(self, dq: np.ndarray) -> dict:
        x, h1p, h1, h2p, h2 = self._cache
        g = {"W3": h2.T @ dq, "b3": dq.sum(0)}
        dh2 = (dq @ self.p["W3"].T) * (h2p > 0)
        g["W2"], g["b2"] = h1.T @ dh2, dh2.sum(0)
        dh1 = (dh2 @ self.p["W2"].T) * (h1p > 0)
        g["W1"], g["b1"] = x.T @ dh1, dh1.sum(0)
        return g

    def adam_step(self, g: dict, lr: float = 3e-4, b1: float = 0.9, b2: float = 0.999, eps: float = 1e-8,
                  clip: float = 10.0):
        norm = np.sqrt(sum(float((v ** 2).sum()) for v in g.values()))
        scale = min(1.0, clip / (norm + 1e-8))
        self.t += 1
        for k in self.p:
            gk = g[k] * scale
            self.m[k] = b1 * self.m[k] + (1 - b1) * gk
            self.v[k] = b2 * self.v[k] + (1 - b2) * gk * gk
            mh = self.m[k] / (1 - b1 ** self.t)
            vh = self.v[k] / (1 - b2 ** self.t)
            self.p[k] -= (lr * mh / (np.sqrt(vh) + eps)).astype(np.float32)

    def copy_from(self, other: "QNetwork"):
        self.p = {k: v.copy() for k, v in other.p.items()}

    def save(self, path: Path | str, meta: Optional[dict] = None):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(path, **self.p, __meta__=np.array(json.dumps(meta or {}, ensure_ascii=False)))

    @classmethod
    def load(cls, path: Path | str) -> "QNetwork":
        d = np.load(path, allow_pickle=False)
        net = cls(d["W1"].shape[0], d["W1"].shape[1], d["W3"].shape[1])
        net.p = {k: d[k].astype(np.float32) for k in ("W1", "b1", "W2", "b2", "W3", "b3")}
        net.meta = json.loads(str(d["__meta__"])) if "__meta__" in d else {}
        return net


def masked_argmax(q: np.ndarray, mask: np.ndarray) -> np.ndarray:
    q = np.where(mask > 0, q, -np.inf)
    return q.argmax(-1)


# ---------------------------------------------------------------------------
# 경험 저장소
# ---------------------------------------------------------------------------
class ReplayBuffer:
    def __init__(self, capacity: int = 200_000):
        self.cap = capacity
        self.s = np.zeros((capacity, STATE_SIZE), np.float32)
        self.a = np.zeros(capacity, np.int64)
        self.r = np.zeros(capacity, np.float32)
        self.s2 = np.zeros((capacity, STATE_SIZE), np.float32)
        self.m = np.zeros((capacity, N_ACTIONS), np.int8)
        self.m2 = np.zeros((capacity, N_ACTIONS), np.int8)
        self.d = np.zeros(capacity, np.float32)
        self.i = 0
        self.n = 0

    def add(self, s, a, r, s2, m2, done, m=None):
        j = self.i
        self.s[j], self.a[j], self.r[j], self.s2[j], self.m2[j], self.d[j] = s, a, r, s2, m2, float(done)
        self.m[j] = m if m is not None else 1
        self.i = (self.i + 1) % self.cap
        self.n = min(self.n + 1, self.cap)

    def sample(self, k: int, with_mask: bool = False):
        idx = np.random.randint(0, self.n, size=k)
        out = (self.s[idx], self.a[idx], self.r[idx], self.s2[idx], self.m2[idx], self.d[idx])
        return out + (self.m[idx],) if with_mask else out


# ---------------------------------------------------------------------------
# 학습기
# ---------------------------------------------------------------------------
class DQNLearner:
    def __init__(self, gamma: float = 0.97, lr: float = 3e-4, batch: int = 64, target_every: int = 2000,
                 train_every: int = 2, warmup: int = 2000, seed: int = 0, margin: float = 0.3,
                 demo_weight: float = 1.0):
        self.online = QNetwork(seed=seed)
        self.target = QNetwork(seed=seed)
        self.target.copy_from(self.online)
        self.buffer = ReplayBuffer()
        self.demo = ReplayBuffer(100_000)       # 휴리스틱 시범 데이터
        self.margin, self.demo_weight = margin, demo_weight
        self.gamma, self.lr, self.batch = gamma, lr, batch
        self.target_every, self.train_every, self.warmup = target_every, train_every, warmup
        self.steps = 0
        self.updates = 0
        self.losses: list[float] = []
        self.margin_losses: list[float] = []

    def q_values(self, state: np.ndarray) -> np.ndarray:
        return self.online.forward(state[None])[0]

    def observe(self, s, a, r, s2, m2, done, m=None, demo: bool = False):
        if demo:
            self.demo.add(s, a, r, s2, m2, done, m)
            return
        self.buffer.add(s, a, r, s2, m2, done, m)
        self.steps += 1
        if self.buffer.n >= self.warmup and self.steps % self.train_every == 0:
            self.train_step()
            if self.demo.n >= self.batch and self.demo_weight > 0:   # 강화학습 중에도 시범 데이터를 섞는다
                self.train_step(demo=True)

    def _td_grad(self, q, a, r, s2, m2, d):
        q_next_online = self.online.forward(s2)
        has_valid = m2.any(1)
        a2 = masked_argmax(q_next_online, np.where(has_valid[:, None], m2, 1))
        q_next = self.target.forward(s2)[np.arange(len(a2)), a2]
        y = r + self.gamma * (1 - d) * np.where(has_valid, q_next, 0.0)
        err = q[np.arange(len(a)), a] - y
        dq = np.zeros_like(q)
        dq[np.arange(len(a)), a] = np.clip(err, -1.0, 1.0) / len(a)
        loss = float(np.mean(np.where(np.abs(err) < 1, 0.5 * err ** 2, np.abs(err) - 0.5)))
        return dq, loss

    def train_step(self, demo: bool = False):
        buf = self.demo if demo else self.buffer
        s, a, r, s2, m2, d, m = buf.sample(self.batch, with_mask=True)
        q = self.online.forward(s, keep=True)
        dq, loss = self._td_grad(q, a, r, s2, m2, d)
        if demo:
            # 큰 마진 손실: max_a [Q(s,a) + margin*(a != 시범행동)] - Q(s, 시범행동)
            idx = np.arange(len(a))
            bonus = np.where(np.arange(N_ACTIONS)[None, :] == a[:, None], 0.0, self.margin)
            qm = np.where(m > 0, q + bonus, -np.inf)
            best = qm.argmax(1)
            active = best != a
            dq[idx[active], best[active]] += self.demo_weight / len(a)
            dq[idx[active], a[active]] -= self.demo_weight / len(a)
            self.margin_losses.append(float(np.mean(np.where(active, qm[idx, best] - q[idx, a], 0.0))))
        self.online.adam_step(self.online.backward(dq), lr=self.lr)
        self.losses.append(loss)
        self.updates += 1
        if self.updates % self.target_every == 0:
            self.target.copy_from(self.online)

    def pretrain(self, n_updates: int, log_every: int = 0):
        """시범 데이터만으로 먼저 학습한다."""
        for i in range(n_updates):
            self.train_step(demo=True)
            if log_every and (i + 1) % log_every == 0:
                print(f"  사전학습 {i + 1}/{n_updates}  마진 손실 {np.mean(self.margin_losses[-500:]):.4f}", flush=True)


# ---------------------------------------------------------------------------
# poke-env 플레이어
# ---------------------------------------------------------------------------
class DQNPlayer(HeuristicPlayer):
    """학습 중이면 경험을 모으고, 아니면 Q값이 가장 큰 행동을 고른다.

    팀 프리뷰(선출)는 휴리스틱 규칙을 쓴다 (학습 범위 밖). 학습 중에는 선출을 가끔 무작위로 바꿔
    다양한 조합을 경험하게 한다.
    """

    WIN, FAINT = 1.0, 0.1

    def __init__(self, *args, learner: Optional[DQNLearner] = None, net: Optional[QNetwork] = None,
                 training: bool = False, epsilon: float = 0.0, random_preview: float = 0.0,
                 demo_mode: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        self.encoder = StateEncoder(self.data, self.brain)
        self.learner = learner
        self.net = net or (learner.online if learner else None)
        self.training = training
        self.epsilon = epsilon
        self.random_preview = random_preview
        self.demo_mode = demo_mode            # True면 휴리스틱으로 두면서 시범 데이터를 모은다
        self._prev: dict[str, tuple] = {}
        self.last_q: Optional[np.ndarray] = None

    def teampreview(self, battle):
        if self.training and random.random() < self.random_preview:
            order = random.sample(range(1, 7), 6)
            mons = list(battle.team.values())
            for i in order[:3]:
                mons[i - 1]._selected_in_teampreview = True
            return "/team " + "".join(map(str, order))
        return super().teampreview(battle)

    def _faint_score(self, battle) -> float:
        mine = sum(1 for p in battle.team.values() if p.fainted)
        theirs = sum(1 for p in battle.opponent_team.values() if p.fainted)
        return self.FAINT * (theirs - mine)

    def choose_move(self, battle):
        state, mask = self.encoder.encode(battle)
        if not mask.any():
            return self.choose_random_move(battle)
        tag = battle.battle_tag
        shaping = self._faint_score(battle)
        if self.training and tag in self._prev:
            ps, pa, pshape, pm = self._prev[tag]
            self.learner.observe(ps, pa, shaping - pshape, state, mask, False, pm, demo=self.demo_mode)

        q = self.net.forward(state[None])[0] if self.net is not None else np.zeros(N_ACTIONS)
        self.last_q = np.where(mask > 0, q, np.nan)
        action = int(masked_argmax(q, mask))
        if self.demo_mode:
            h = order_to_action(battle, HeuristicPlayer.choose_move(self, battle))
            action = h if h is not None and mask[h] else action
        elif self.training and random.random() < self.epsilon:
            if random.random() < 0.5:
                h = order_to_action(battle, HeuristicPlayer.choose_move(self, battle))
                action = h if h is not None and mask[h] else int(random.choice(np.flatnonzero(mask)))
            else:
                action = int(random.choice(np.flatnonzero(mask)))
        order = action_to_order(self, battle, action)
        if order is None:
            return self.choose_random_move(battle)
        if self.training:
            self._prev[tag] = (state, action, shaping, mask)
        return order

    def _battle_finished_callback(self, battle):
        tag = battle.battle_tag
        if self.training and tag in self._prev:
            ps, pa, pshape, pm = self._prev.pop(tag)
            final = self._faint_score(battle) - pshape
            final += self.WIN if battle.won else (-self.WIN if battle.lost else 0.0)
            self.learner.observe(ps, pa, final, np.zeros(STATE_SIZE, np.float32),
                                 np.zeros(N_ACTIONS, np.int8), True, pm, demo=self.demo_mode)
