"""Showdown 고레이팅 리플레이 수집기.

공식 공개 API만 사용한다 (pokemon-showdown-client 저장소의 WEB-API.md 기준).
    검색: https://replay.pokemonshowdown.com/search.json?format=<포맷>&sort=rating&page=<n>
          (한 번에 최대 51개, 페이지는 50개씩 넘어감, 최대 100페이지)
    원본: https://replay.pokemonshowdown.com/<리플레이 ID>.json  (log 포함)

사용법 (project 폴더에서, 인터넷 연결 필요):
    python tools/crawl_replays.py                          # 현재 레귤레이션(BSS), 레이팅 1500 이상, 50판
    python tools/crawl_replays.py --max 100 --min-rating 1400
    python tools/crawl_replays.py --formats gen9championsbssregmc,gen9championsbssregmb

결과
    data/replays/raw/<리플레이 ID>.json   원본 (이미 받은 건 다시 받지 않음)
    data/replays/index.csv               목록 (ID, 레이팅, 플레이어, 턴 수, 승자, 링크)

서버에 부담을 주지 않도록 요청 사이에 기본 1초씩 쉰다.
"""
import argparse
import csv
import json
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "parser"))
from showdown_log import parse_log  # noqa: E402

BASE = "https://replay.pokemonshowdown.com"
HEADERS = {"User-Agent": "PokeMiss-replay-research/0.1 (student portfolio project)"}


def get_json(session, url, params=None, retries=3):
    for attempt in range(retries):
        try:
            r = session.get(url, params=params, headers=HEADERS, timeout=20)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            text = r.text.lstrip()
            if text.startswith("]"):          # 일부 API는 앞에 ']'를 붙여서 돌려줌
                text = text[1:]
            return json.loads(text)
        except (requests.RequestException, json.JSONDecodeError) as e:
            if attempt == retries - 1:
                print(f"  ⚠ 요청 실패: {url} ({e})")
                return None
            time.sleep(2 * (attempt + 1))


def search(session, fmt, min_rating, need, delay):
    """레이팅 높은 순으로 리플레이 목록을 모은다."""
    found = []
    for page in range(1, 101):
        res = get_json(session, f"{BASE}/search.json", {"format": fmt, "sort": "rating", "page": page})
        time.sleep(delay)
        if not res:
            break
        for e in res[:50]:
            if e.get("private") or e.get("password"):
                continue
            if (e.get("rating") or 0) < min_rating:
                return found
            found.append(e)
        if len(res) < 51 or len(found) >= need * 2:   # 짧은 경기를 거를 여유분까지
            break
    return found


def main():
    ap = argparse.ArgumentParser()
    sys.path.insert(0, str(ROOT / "src" / "env"))
    from regulation import FORMAT_ID
    ap.add_argument("--formats", default=FORMAT_ID, help="기본값: 현재 레귤레이션 포맷")
    ap.add_argument("--min-rating", type=int, default=1500)
    ap.add_argument("--max", type=int, default=50, help="포맷별 최대 저장 개수")
    ap.add_argument("--min-turns", type=int, default=3, help="이보다 짧은 경기(조기 항복 등)는 제외")
    ap.add_argument("--delay", type=float, default=1.0, help="요청 사이 대기 시간(초)")
    ap.add_argument("--out", default=str(ROOT / "data" / "replays"))
    args = ap.parse_args()

    out = Path(args.out)
    raw = out / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    index_path = out / "index.csv"
    rows = {}
    if index_path.exists():
        with index_path.open(encoding="utf-8") as f:
            rows = {r["id"]: r for r in csv.DictReader(f)}

    session = requests.Session()
    for fmt in [f.strip() for f in args.formats.split(",") if f.strip()]:
        print(f"[{fmt}] 레이팅 {args.min_rating} 이상 검색 중...")
        entries = search(session, fmt, args.min_rating, args.max, args.delay)
        print(f"  검색 결과 {len(entries)}개")
        saved = sum(1 for r in rows.values() if r["format_id"] == fmt)
        for e in entries:
            if saved >= args.max:
                break
            rid = e["id"]
            path = raw / f"{rid}.json"
            if rid in rows:
                continue
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
            else:
                data = get_json(session, f"{BASE}/{rid}.json")
                time.sleep(args.delay)
                if not data or not data.get("log"):
                    continue
            battle = parse_log(json.dumps(data))
            if len(battle.turns) < args.min_turns or battle.winner not in ("p1", "p2"):
                continue
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            rows[rid] = {
                "id": rid, "format_id": fmt, "rating": e.get("rating") or "",
                "p1": battle.players.get("p1", ""), "p2": battle.players.get("p2", ""),
                "p1_rating": battle.ratings.get("p1") or "", "p2_rating": battle.ratings.get("p2") or "",
                "turns": len(battle.turns), "winner": battle.winner,
                "uploadtime": e.get("uploadtime", ""), "url": f"{BASE}/{rid}",
            }
            saved += 1
            print(f"  {saved:>3}. {rid}  레이팅 {e.get('rating')}  {len(battle.turns)}턴")

    fields = ["id", "format_id", "rating", "p1", "p2", "p1_rating", "p2_rating", "turns", "winner",
              "uploadtime", "url"]
    with index_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in sorted(rows.values(), key=lambda r: -float(r["rating"] or 0)):
            w.writerow(r)
    total_turns = sum(int(r["turns"]) for r in rows.values())
    print(f"\n완료: 리플레이 {len(rows)}개, 판단 약 {total_turns * 2}개 (턴 {total_turns} x 양측) → {index_path}")


if __name__ == "__main__":
    main()
