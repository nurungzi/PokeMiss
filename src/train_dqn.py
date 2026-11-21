"""마스킹 DQN 학습 (로컬 Showdown 서버 필요).

사용법 (project 폴더, 서버 실행 중):
    python src/train_dqn.py                       # 고정 2팀, 8,000판 → models/dqn_latest.npz
    python src/train_dqn.py --team-pool --pretrain --battles 30000 --out models/dqn_v3.npz   # 다양한 팀 (밤새)
    python src/train_dqn.py --battles 2000 --out models/dqn_test.npz   # 짧게 확인

--team-pool: data/teams/pool_train.json (1,800팀)에서 매번 양쪽 팀을 무작위로 뽑는다.
--pretrain : 휴리스틱 봇이 둔 경기 2,000판을 시범 데이터로 모아 먼저 학습한 뒤(사전학습),
             탐험을 적게(20% → 5%) 하면서 강화학습으로 다듬는다. 휴리스틱 수준에서 출발하게 된다.
평가는 학습에 쓰지 않은 data/teams/pool_eval.json (200팀)으로 한다.

학습 상대를 섞는 이유: 한 봇만 상대로 학습하면 그 봇의 약점만 외운다 (실험에서 확인:
휴리스틱 상대 97%인데 poke-env 봇 상대 45%). 그래서 아래 비율로 섞는다.
    휴리스틱(15% 무작위) 25% / poke-env 휴리스틱 25% / 최고 위력 10% / 랜덤 10% / 과거의 자기 자신 30%
"""
import argparse
import asyncio
import json
import random
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "src" / "env")]

from poke_env.battle import Move  # noqa: E402
from poke_env.player import MaxBasePowerPlayer, RandomPlayer, SimpleHeuristicsPlayer  # noqa: E402
from poke_env.player.battle_order import SingleBattleOrder  # noqa: E402

from agents.dqn import DQNLearner, DQNPlayer, QNetwork  # noqa: E402
from agents.heuristic import HeuristicPlayer  # noqa: E402
from teams import TEAM_A, TEAM_B  # noqa: E402

FORMAT = "gen9championsbssregmc"


def with_mega(cls):
    class MegaVersion(cls):
        def choose_move(self, battle):
            order = super().choose_move(battle)
            if isinstance(order, SingleBattleOrder) and isinstance(order.order, Move) and battle.can_mega_evolve:
                order.mega = True
            return order
    MegaVersion.__name__ = cls.__name__ + "Mega"
    return MegaVersion


class NoisyHeuristic(HeuristicPlayer):
    def choose_move(self, battle):
        if random.random() < 0.15:
            return self.choose_random_move(battle)
        return super().choose_move(battle)


SIMPLE, MAXBP = with_mega(SimpleHeuristicsPlayer), with_mega(MaxBasePowerPlayer)


def pick_opponent(team, snapshot):
    r = random.random()
    kw = dict(battle_format=FORMAT, team=team, max_concurrent_battles=1)
    if r < 0.25:
        return "heuristic", NoisyHeuristic(**kw)
    if r < 0.50:
        return "simple", SIMPLE(**kw)
    if r < 0.60:
        return "maxbp", MAXBP(**kw)
    if r < 0.70:
        return "random", RandomPlayer(**kw)
    if snapshot is not None:
        return "self", DQNPlayer(net=snapshot, **kw)
    return "heuristic", HeuristicPlayer(**kw)


POOL_DIR = ROOT / "data" / "teams"


def load_pool(name):
    return json.loads((POOL_DIR / name).read_text(encoding="utf-8"))


async def evaluate(net, n=100, eval_pool=None):
    """poke-env 휴리스틱 봇 상대 승률. 팀 풀 모드면 학습에 안 쓴 팀으로 평가."""
    wins = played = 0
    if eval_pool:
        for i in range(n // 10):
            my, opp = random.choice(eval_pool), random.choice(eval_pool)
            me = DQNPlayer(battle_format=FORMAT, team=my, net=net, max_concurrent_battles=10)
            op = SIMPLE(battle_format=FORMAT, team=opp, max_concurrent_battles=10)
            await me.battle_against(op, n_battles=10)
            wins, played = wins + me.n_won_battles, played + me.n_finished_battles
        return wins / max(1, played)
    for my, opp in ((TEAM_A, TEAM_B), (TEAM_B, TEAM_A)):
        me = DQNPlayer(battle_format=FORMAT, team=my, net=net, max_concurrent_battles=10)
        op = SIMPLE(battle_format=FORMAT, team=opp, max_concurrent_battles=10)
        await me.battle_against(op, n_battles=n // 2)
        wins, played = wins + me.n_won_battles, played + me.n_finished_battles
    return wins / max(1, played)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--battles", type=int, default=8000)
    ap.add_argument("--chunk", type=int, default=20, help="상대를 바꾸는 단위 (판)")
    ap.add_argument("--out", default=str(ROOT / "models" / "dqn_latest.npz"))
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--team-pool", action="store_true", help="다양한 팀(1,800팀)으로 학습")
    ap.add_argument("--pretrain", action="store_true", help="휴리스틱 시범 데이터로 사전학습")
    ap.add_argument("--demo-battles", type=int, default=2000)
    ap.add_argument("--pretrain-updates", type=int, default=20000)
    args = ap.parse_args()
    train_pool = load_pool("pool_train.json") if args.team_pool else None
    eval_pool = load_pool("pool_eval.json") if args.team_pool else None
    random.seed(args.seed)
    np.random.seed(args.seed)

    learner = DQNLearner(seed=args.seed)
    snapshot = None
    done, t0 = 0, time.time()

    def teams():
        if train_pool:
            return random.choice(train_pool), random.choice(train_pool)
        return (TEAM_A, TEAM_B) if random.random() < 0.5 else (TEAM_B, TEAM_A)

    if args.pretrain:
        print(f"[1/3] 휴리스틱 시범 경기 {args.demo_battles}판 수집 중...", flush=True)
        demo_done = 0
        while demo_done < args.demo_battles:
            my_team, opp_team = teams()
            me = DQNPlayer(battle_format=FORMAT, team=my_team, learner=learner, training=True,
                           demo_mode=True, random_preview=0.3, max_concurrent_battles=1)
            _, opp = pick_opponent(opp_team, None)
            await me.battle_against(opp, n_battles=args.chunk)
            demo_done += args.chunk
        print(f"  시범 데이터 {learner.demo.n}개 ({time.time() - t0:.0f}초)", flush=True)
        print(f"[2/3] 사전학습 {args.pretrain_updates}회...", flush=True)
        learner.pretrain(args.pretrain_updates, log_every=args.pretrain_updates // 4)
        wr = await evaluate(learner.online, 100, eval_pool)
        print(f"  사전학습 후 평가: poke-env 휴리스틱 상대 {wr:.0%}{' (새 팀)' if eval_pool else ''}", flush=True)
        learner.online.save(args.out.replace(".npz", "_pretrain.npz"), {"stage": "pretrain", "eval_vs_simple": wr})
        print("[3/3] 강화학습...", flush=True)
    report_every = max(args.chunk, args.battles // 10)
    next_report = report_every
    while done < args.battles:
        if args.pretrain:
            eps = max(0.05, 0.2 - 0.15 * done / (0.3 * args.battles))
        else:
            eps = max(0.05, 1.0 - done / (0.4 * args.battles))
        my_team, opp_team = teams()
        me = DQNPlayer(battle_format=FORMAT, team=my_team, learner=learner, training=True,
                       epsilon=eps, random_preview=0.3, max_concurrent_battles=1)
        _, opp = pick_opponent(opp_team, snapshot)
        await me.battle_against(opp, n_battles=args.chunk)
        done += args.chunk
        if done % 1000 < args.chunk:
            snapshot = QNetwork()
            snapshot.copy_from(learner.online)
        if done >= next_report:
            next_report += report_every
            wr = await evaluate(learner.online, 100, eval_pool)
            loss = np.mean(learner.losses[-500:]) if learner.losses else float("nan")
            print(f"{done:>6}판  epsilon {eps:.2f}  업데이트 {learner.updates:>6}  loss {loss:.4f}  "
                  f"평가: poke-env 휴리스틱 상대 {wr:.0%}{' (새 팀)' if eval_pool else ''}  ({time.time() - t0:.0f}초)", flush=True)
            learner.online.save(args.out, {"battles": done, "format": FORMAT, "eval_vs_simple": wr,
                                           "team_pool": bool(train_pool)})
    learner.online.save(args.out, {"battles": done, "format": FORMAT, "team_pool": bool(train_pool)})
    print(f"저장: {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
