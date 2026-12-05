"""상위 플레이어 리플레이로 평가자(DQN·휴리스틱)를 검증한다.

사용법 (project 폴더, 서버 필요 없음):
    python src/eval/replay_agreement.py --models models/dqn_v1.npz models/dqn_v3.npz
    python src/eval/replay_agreement.py --models models/dqn_v3.npz --min-rating 1450 --max-per-player 10

측정하는 것
-----------
1. 일치율: 상위 플레이어가 실제로 고른 행동이 평가자의 1순위(top-1) / 상위 2개(top-2)와 같은 비율
   - 무작위 기준선: 각 턴 선택지 수의 역수 평균 (선택지가 3개면 33%)
   - 한 플레이어가 많은 판에 나오므로, 플레이어별 평균(macro)도 함께 보여 준다
2. 실수 기준값: DQN 기준 Q(최선) - Q(플레이어 선택)의 분포.
   "상위 플레이어의 선택 중 10%만 실수로 찍히는 값"(90번째 백분위수)을 실수 기준으로 추천한다.

결과: data/results/replay_agreement.json, data/results/replay_decisions.csv
"""
import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "src" / "parser"), str(ROOT / "src" / "eval")]

from agents.dqn import QNetwork  # noqa: E402
from agents.heuristic import HeuristicPlayer  # noqa: E402
from env.state import N_ACTIONS, StateEncoder, order_to_action  # noqa: E402
from replay_view import ReplayViewBuilder, chosen_action  # noqa: E402
from showdown_log import parse_log  # noqa: E402

ACTION_NAMES = [f"기술{i + 1}" for i in range(4)] + [f"메가+기술{i + 1}" for i in range(4)] + ["교체1", "교체2"]


def collect_decisions(replay_dir: Path, min_rating: int, max_per_player: int, data=None, formats=None):
    """리플레이 → (재구성 전투, 실제 선택, 메타정보) 목록."""
    decisions, per_player_games, skipped = [], defaultdict(int), defaultdict(int)
    files = sorted(replay_dir.glob("*.json"))
    if formats:   # 예: Reg M-D 리플레이만 (gen9championsbssregmd)
        files = [f for f in files if json.loads(f.read_text(encoding="utf-8")).get("formatid") in formats]
    for f in files:
        battle = parse_log(f)
        builder = ReplayViewBuilder(battle, data)
        for side in ("p1", "p2"):
            player = battle.players.get(side, "")
            rating = battle.ratings.get(side) or 0
            if rating < min_rating:
                skipped["레이팅 미달"] += 1
                continue
            if max_per_player and per_player_games[player] >= max_per_player:
                skipped["플레이어별 판수 제한"] += 1
                continue
            per_player_games[player] += 1
            for t in battle.turns:
                try:
                    view = builder.build(t, side)
                except Exception:
                    view = None
                if view is None:
                    skipped["상태 재구성 불가"] += 1
                    continue
                a = chosen_action(view, t, side)
                if a is None:
                    skipped["비교 불가 턴(고정 행동·행동 못 함 등)"] += 1
                    continue
                decisions.append({"view": view, "action": a, "replay": f.stem, "side": side, "player": player,
                                  "rating": rating, "turn": t.turn, "won": battle.winner == side})
    return decisions, dict(skipped), len(files)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="*", default=[str(ROOT / "models" / "dqn_v1.npz")])
    ap.add_argument("--replays", default=str(ROOT / "data" / "replays" / "raw"))
    ap.add_argument("--min-rating", type=int, default=0, help="이 레이팅 미만인 플레이어 쪽은 제외")
    ap.add_argument("--max-per-player", type=int, default=10, help="한 플레이어당 최대 판수 (0 = 제한 없음)")
    ap.add_argument("--percentile", type=float, default=90.0)
    ap.add_argument("--formats", default="", help="이 포맷의 리플레이만 (쉼표로 구분, 예: gen9championsbssregmd). 비우면 전부")
    args = ap.parse_args()

    decisions, skipped, n_files = collect_decisions(Path(args.replays), args.min_rating, args.max_per_player,
                                                  formats={x.strip() for x in args.formats.split(",") if x.strip()})
    if not decisions:
        print("비교할 수 있는 판단이 없습니다.")
        return
    encoder = StateEncoder()
    heur = HeuristicPlayer(start_listening=False)
    nets = {Path(m).stem: QNetwork.load(m) for m in args.models}

    rows = []
    for d in decisions:
        view, a = d["view"], d["action"]
        state, mask = encoder.encode(view)
        if not mask[a]:
            continue
        n_valid = int(mask.sum())
        row = {k: d[k] for k in ("replay", "side", "player", "rating", "turn", "won")}
        row.update({"chosen": ACTION_NAMES[a], "n_valid": n_valid, "random_top1": 1 / n_valid,
                    "random_top2": min(1.0, 2 / n_valid)})
        try:
            h = order_to_action(view, heur._choose(view))
        except Exception:
            h = None
        row["heuristic"] = ACTION_NAMES[h] if h is not None else ""
        row["heuristic_top1"] = float(h == a)
        for name, net in nets.items():
            q = net.forward(state[None])[0]
            qm = np.where(mask > 0, q, -np.inf)
            order = np.argsort(-qm)
            row[f"{name}_pick"] = ACTION_NAMES[int(order[0])]
            row[f"{name}_top1"] = float(order[0] == a)
            row[f"{name}_top2"] = float(a in order[:2])
            row[f"{name}_gap"] = float(qm[order[0]] - q[a])
        rows.append(row)

    def rate(key, subset=None):
        sub = subset if subset is not None else rows
        return float(np.mean([r[key] for r in sub])) if sub else float("nan")

    players = defaultdict(list)
    for r in rows:
        players[r["player"]].append(r)

    def macro(key):
        return float(np.mean([rate(key, rs) for rs in players.values()]))

    evaluators = [("무작위", "random_top1", "random_top2"), ("휴리스틱", "heuristic_top1", None)]
    evaluators += [(f"DQN {n}", f"{n}_top1", f"{n}_top2") for n in nets]
    print(f"\n리플레이 {n_files}개 → 비교한 판단 {len(rows)}개 (플레이어 {len(players)}명)")
    print("제외: " + ", ".join(f"{k} {v}" for k, v in skipped.items()))
    print(f"\n{'평가자':<22}{'top-1':>8}{'top-2':>8}{'top-1(플레이어 평균)':>22}")
    summary = {}
    for label, k1, k2 in evaluators:
        t1, t2, m1 = rate(k1), (rate(k2) if k2 else None), macro(k1)
        summary[label] = {"top1": t1, "top2": t2, "top1_macro": m1}
        print(f"{label:<22}{t1:>8.1%}{(f'{t2:.1%}' if t2 is not None else '-'):>8}{m1:>22.1%}")

    thresholds = {}
    for name in nets:
        gaps = np.array([r[f"{name}_gap"] for r in rows])
        thr = float(np.percentile(gaps, args.percentile))
        thresholds[name] = thr
        print(f"\n[DQN {name}] Q 차이 분포: 중앙값 {np.median(gaps):.3f} / 75% {np.percentile(gaps, 75):.3f} / "
              f"90% {np.percentile(gaps, 90):.3f} / 최대 {gaps.max():.3f}")
        print(f"  → 추천 실수 기준값: Q 차이 > {thr:.3f} (상위 플레이어 선택의 {100 - args.percentile:.0f}%만 실수로 표시)")

    out = ROOT / "data" / "results"
    tag = ("_" + "_".join(sorted(f.replace("gen9championsbss", "") for f in args.formats.split(",") if f.strip()))
           if args.formats.strip() else "")   # 예: --formats gen9championsbssregmd → replay_agreement_regmd.json
    out.mkdir(parents=True, exist_ok=True)
    (out / f"replay_agreement{tag}.json").write_text(json.dumps({
        "replays": n_files, "decisions": len(rows), "players": len(players), "skipped": skipped,
        "min_rating": args.min_rating, "max_per_player": args.max_per_player,
        "summary": summary, "mistake_threshold": thresholds, "percentile": args.percentile,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    with (out / f"replay_decisions{tag}.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"\n저장: {out / f'replay_agreement{tag}.json'}, {out / f'replay_decisions{tag}.csv'}")


if __name__ == "__main__":
    main()
