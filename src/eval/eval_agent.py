"""봇 승률 측정 (로컬 Showdown 서버 필요). 휴리스틱 봇과 DQN 모두 평가한다.

사용법 (project 폴더, 서버 실행 중):
    python src/eval/eval_agent.py --agent dqn --model models/dqn_v1.npz --n 200
    python src/eval/eval_agent.py --agent heuristic --n 200
    python src/eval/eval_agent.py --agent dqn --model models/dqn_v3.npz --team-pool --n 200   # 처음 보는 팀으로

판수의 절반은 A팀, 나머지 절반은 B팀으로 평가한다. 결과: data/results/<agent>_eval.json
"""
import argparse
import asyncio
import json
import math
import random
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "src" / "env")]

from poke_env.player import MaxBasePowerPlayer, RandomPlayer, SimpleHeuristicsPlayer  # noqa: E402

from agents.dqn import DQNPlayer, QNetwork  # noqa: E402
from agents.heuristic import HeuristicPlayer  # noqa: E402
from agents.naming import account  # noqa: E402
from eval_heuristic import with_mega, wilson  # noqa: E402
from teams import TEAM_A, TEAM_B  # noqa: E402

from regulation import FORMAT_ID as FORMAT, POOL_DIR, REG_CODE  # noqa: E402
OPPONENTS = {
    "heuristic": (HeuristicPlayer, "우리 휴리스틱 봇"),
    "simple": (with_mega(SimpleHeuristicsPlayer), "poke-env 기본 휴리스틱 봇(메가 사용)"),
    "maxbp": (with_mega(MaxBasePowerPlayer), "최고 위력 봇(메가 사용)"),
    "random": (RandomPlayer, "랜덤 봇"),
}


def make_agent(kind, team, net):
    if kind == "dqn":
        return DQNPlayer(battle_format=FORMAT, team=team, net=net, max_concurrent_battles=10, account_configuration=account("Eval"))
    return HeuristicPlayer(battle_format=FORMAT, team=team, max_concurrent_battles=10, account_configuration=account("Eval"))


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", choices=["dqn", "heuristic"], default="dqn")
    ap.add_argument("--model", default=str(ROOT / "models" / "dqn_v1.npz"))
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--opponents", default="heuristic,simple,maxbp,random")
    ap.add_argument("--team-pool", action="store_true", help="학습에 안 쓴 200팀(pool_eval.json)에서 뽑아 평가")
    args = ap.parse_args()
    pool = json.loads((POOL_DIR / "pool_eval.json").read_text(encoding="utf-8")) if args.team_pool else None
    rng = random.Random(0)
    net = QNetwork.load(args.model) if args.agent == "dqn" else None
    keys = [k for k in args.opponents.split(",") if not (args.agent == "heuristic" and k == "heuristic")]
    results = []
    for key in keys:
        cls, label = OPPONENTS[key]
        t0, wins, played = time.time(), 0, 0
        pairs = ([(rng.choice(pool), rng.choice(pool)) for _ in range(args.n // 10)] if pool
                 else [(TEAM_A, TEAM_B), (TEAM_B, TEAM_A)])
        per_pair = 10 if pool else args.n // 2
        for my, opp in pairs:
            me = make_agent(args.agent, my, net)
            op = cls(battle_format=FORMAT, team=opp, max_concurrent_battles=10, account_configuration=account("Eval"))
            await me.battle_against(op, n_battles=per_pair)
            wins, played = wins + me.n_won_battles, played + me.n_finished_battles
        lo, hi = wilson(wins, played)
        results.append({"opponent": key, "battles": played, "wins": wins, "win_rate": wins / max(1, played),
                        "ci95": [round(lo, 3), round(hi, 3)]})
        print(f"{args.agent} vs {label:<26} {wins:>4}/{played}  승률 {wins / max(1, played):.1%}  "
              f"(95% 신뢰구간 {lo:.1%}~{hi:.1%}, {time.time() - t0:.0f}초)")
    out = ROOT / "data" / "results" / f"{args.agent}{'_pool' if pool else ''}_eval{'' if REG_CODE == 'mc' else '_' + REG_CODE}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"agent": args.agent, "model": args.model if args.agent == "dqn" else None,
                               "format": FORMAT, "teams": "pool_eval(200)" if pool else "TEAM_A/TEAM_B", "date": datetime.now().isoformat(timespec="seconds"),
                               "results": results}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"저장: {out}")


if __name__ == "__main__":
    asyncio.run(main())
