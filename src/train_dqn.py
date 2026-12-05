"""마스킹 DQN 학습 (로컬 Showdown 서버 필요).

사용법 (project 폴더, 서버 실행 중):
    python src/train_dqn.py                       # 고정 2팀, 8,000판 → models/dqn_latest.npz
    python src/train_dqn.py --team-pool --pretrain --battles 30000 --out models/dqn_v3.npz   # 다양한 팀 (밤새)
    python src/train_dqn.py --battles 2000 --out models/dqn_test.npz   # 짧게 확인
    python src/train_dqn.py --team-pool --resume models/dqn_v3.npz --start 24000 --battles 30000 --out models/dqn_v3.npz
                                                    # 중간에 멈춘 학습 이어서 하기
    python src/train_dqn.py --team-pool --finetune models/dqn_v3.npz --pretrain --pretrain-updates 3000 --lr 1e-4 --battles 12000 --out models/dqn_v4.npz
                                                    # 새 레귤레이션(Reg M-D) 팀 풀로 v3를 이어서 학습 (미세 조정)
                                                    # --pretrain을 같이 주면 새 팀으로 휴리스틱 시범 경기를 모아
                                                    # 강화학습 내내 섞는다 (v3가 배운 걸 잃지 않게 붙잡는 역할)

포맷과 팀 풀은 현재 레귤레이션을 따른다 (src/env/regulation.py, data/processed/champions/meta.json).
Reg M-D면 data/teams/regmd/ 팀 풀을 쓴다. Showdown 서버도 그 포맷을 아는 최신 버전이어야 한다.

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
from agents.naming import account  # noqa: E402
from regulation import FORMAT_ID as FORMAT  # noqa: E402
from teams import TEAM_A, TEAM_B  # noqa: E402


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


from regulation import POOL_DIR  # noqa: E402  (Reg M-D: data/teams/regmd/)


def load_pool(name):
    return json.loads((POOL_DIR / name).read_text(encoding="utf-8"))


class Arena:
    """학습·평가에 쓰는 봇들을 한 번만 만들어 두고 팀만 바꿔 가며 재사용한다.

    (봇을 매번 새로 만들면 서버 접속이 계속 쌓여 수천 판 뒤에 접속 시간 초과가 난다)
    """

    def __init__(self, learner):
        kw = dict(battle_format=FORMAT, max_concurrent_battles=1)
        self.trainer = DQNPlayer(learner=learner, training=True, random_preview=0.3, account_configuration=account("DQN"), **kw)
        self.snapshot = QNetwork()
        self.has_snapshot = False
        self.opponents = {
            "heuristic": NoisyHeuristic(account_configuration=account("Heur"), **kw),
            "simple": SIMPLE(account_configuration=account("Simple"), **kw),
            "maxbp": MAXBP(account_configuration=account("MaxBP"), **kw),
            "random": RandomPlayer(account_configuration=account("Random"), **kw),
            "self": DQNPlayer(net=self.snapshot, account_configuration=account("Self"), **kw),
        }
        ekw = dict(battle_format=FORMAT, max_concurrent_battles=10)
        self.eval_me = DQNPlayer(net=learner.online, account_configuration=account("EvalDQN"), **ekw)
        self.eval_op = SIMPLE(account_configuration=account("EvalOpp"), **ekw)

    @staticmethod
    async def _clean(*players):
        """끝난 배틀 기록을 비워 메모리가 계속 늘지 않게 한다 (상대 쪽 종료 처리가 조금 늦을 수 있어 재시도)."""
        for p in players:
            for _ in range(50):
                try:
                    p.reset_battles()
                    break
                except EnvironmentError:
                    await asyncio.sleep(0.1)
            if hasattr(p, "decisions"):
                p.decisions.clear()
            if hasattr(p, "_last_was_switch"):
                p._last_was_switch.clear()

    def pick_opponent(self):
        r = random.random()
        if r < 0.25:
            return self.opponents["heuristic"]
        if r < 0.50:
            return self.opponents["simple"]
        if r < 0.60:
            return self.opponents["maxbp"]
        if r < 0.70:
            return self.opponents["random"]
        return self.opponents["self"] if self.has_snapshot else self.opponents["heuristic"]

    async def play(self, my_team, opp_team, n, opponent=None):
        opp = opponent or self.pick_opponent()
        self.trainer.update_team(my_team)
        opp.update_team(opp_team)
        await self.trainer.battle_against(opp, n_battles=n)
        await self._clean(self.trainer, opp)

    def update_snapshot(self, net):
        self.snapshot.copy_from(net)
        self.has_snapshot = True

    async def evaluate(self, n=100, eval_pool=None):
        """poke-env 휴리스틱 봇 상대 승률 (탐험 없이). 팀 풀 모드면 학습에 안 쓴 팀으로 평가."""
        pairs = ([(random.choice(eval_pool), random.choice(eval_pool)) for _ in range(n // 10)] if eval_pool
                 else [(TEAM_A, TEAM_B), (TEAM_B, TEAM_A)])
        per = 10 if eval_pool else n // 2
        wins = played = 0
        for my, opp in pairs:
            self.eval_me.update_team(my)
            self.eval_op.update_team(opp)
            await self.eval_me.battle_against(self.eval_op, n_battles=per)
            wins, played = wins + self.eval_me.n_won_battles, played + self.eval_me.n_finished_battles
            await self._clean(self.eval_me, self.eval_op)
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
    ap.add_argument("--resume", default="", help="저장된 모델에서 이어서 강화학습 (사전학습 건너뜀)")
    ap.add_argument("--start", type=int, default=0, help="--resume 시 이미 학습한 판수 (탐험 비율 계산용)")
    ap.add_argument("--lr", type=float, default=3e-4, help="학습률 (미세 조정은 1e-4 권장)")
    ap.add_argument("--finetune", default="", help="학습된 모델에서 시작해 탐험을 적게(15%%→5%%) 하며 새 팀 풀로 미세 조정")
    ap.add_argument("--demo-decay", type=float, default=0.0,
                    help="강화학습 중 시범 데이터 비중을 이 비율 지점까지 0으로 줄임 (예: 0.5 = 절반 지점). 0이면 유지")
    args = ap.parse_args()
    train_pool = load_pool("pool_train.json") if args.team_pool else None
    eval_pool = load_pool("pool_eval.json") if args.team_pool else None
    random.seed(args.seed)
    np.random.seed(args.seed)

    learner = DQNLearner(seed=args.seed, lr=args.lr)
    print(f"포맷 {FORMAT} · 팀 풀 {POOL_DIR if train_pool else '고정 2팀'}", flush=True)
    if args.finetune:
        args.resume = args.finetune
    if args.resume:
        loaded = QNetwork.load(args.resume)
        learner.online.copy_from(loaded)
        learner.target.copy_from(loaded)
        print(f"이어서 학습: {args.resume} ({args.start}판부터)", flush=True)
    arena = Arena(learner)
    done, t0 = args.start, time.time()

    def teams():
        if train_pool:
            return random.choice(train_pool), random.choice(train_pool)
        return (TEAM_A, TEAM_B) if random.random() < 0.5 else (TEAM_B, TEAM_A)

    if args.pretrain and (args.finetune or not args.resume):
        print(f"[1/3] 휴리스틱 시범 경기 {args.demo_battles}판 수집 중...", flush=True)
        demo_done = 0
        arena.trainer.demo_mode = True
        while demo_done < args.demo_battles:
            my_team, opp_team = teams()
            await arena.play(my_team, opp_team, args.chunk)
            demo_done += args.chunk
        arena.trainer.demo_mode = False
        print(f"  시범 데이터 {learner.demo.n}개 ({time.time() - t0:.0f}초)", flush=True)
        print(f"[2/3] 사전학습 {args.pretrain_updates}회...", flush=True)
        learner.pretrain(args.pretrain_updates, log_every=args.pretrain_updates // 4)
        wr = await arena.evaluate(100, eval_pool)
        print(f"  사전학습 후 평가: poke-env 휴리스틱 상대 {wr:.0%}{' (새 팀)' if eval_pool else ''}", flush=True)
        learner.online.save(args.out.replace(".npz", "_pretrain.npz"), {"stage": "pretrain", "eval_vs_simple": wr})
        if args.finetune:
            learner.target.copy_from(learner.online)
        print("[3/3] 강화학습...", flush=True)
    report_every = max(args.chunk, args.battles // 10)
    next_report = (done // report_every + 1) * report_every
    while done < args.battles:
        if args.finetune:
            eps = max(0.05, 0.15 - 0.10 * done / (0.3 * args.battles))
        elif args.pretrain:
            eps = max(0.05, 0.2 - 0.15 * done / (0.3 * args.battles))
            if args.demo_decay > 0:
                learner.demo_weight = max(0.0, 1.0 - done / (args.demo_decay * args.battles))
        else:
            eps = max(0.05, 1.0 - done / (0.4 * args.battles))
        my_team, opp_team = teams()
        arena.trainer.epsilon = eps
        await arena.play(my_team, opp_team, args.chunk)
        done += args.chunk
        if done % 1000 < args.chunk:
            arena.update_snapshot(learner.online)
        if done >= next_report:
            next_report += report_every
            wr = await arena.evaluate(100, eval_pool)
            loss = np.mean(learner.losses[-500:]) if learner.losses else float("nan")
            print(f"{done:>6}판  epsilon {eps:.2f}  업데이트 {learner.updates:>6}  loss {loss:.4f}  "
                  f"평가: poke-env 휴리스틱 상대 {wr:.0%}{' (새 팀)' if eval_pool else ''}  ({time.time() - t0:.0f}초)", flush=True)
            learner.online.save(args.out, {"battles": done, "format": FORMAT, "eval_vs_simple": wr,
                                           "team_pool": bool(train_pool), "finetuned_from": args.finetune})
    learner.online.save(args.out, {"battles": done, "format": FORMAT, "team_pool": bool(train_pool),
                                   "finetuned_from": args.finetune})
    print(f"저장: {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
