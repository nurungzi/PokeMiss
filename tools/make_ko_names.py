"""포켓몬·기술·도구·특성·성격·타입의 한국어 이름표를 만든다.

원본: PokeAPI CSV (https://github.com/PokeAPI/pokeapi, data/v2/csv, local_language_id=3 한국어)
결과: data/processed/champions/ko_names.json  {"species": {showdown_id: 한글}, "moves": ..., "items": ..., ...}

사용:
    git clone --depth 1 --filter=blob:none --sparse https://github.com/PokeAPI/pokeapi.git pokeapi
    (cd pokeapi && git sparse-checkout set --no-cone '/data/v2/csv/*')
    python tools/make_ko_names.py pokeapi/data/v2/csv
PokeAPI에 아직 없는 이름(챔피언스 신규 메가진화 등)은 KO_EXTRA에 직접 적고, 그래도 없으면 화면에 영어로 나온다.
"""
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed" / "champions"
KO = 3

FORME_KO = {"Mega": "메가", "Mega-X": "메가", "Mega-Y": "메가", "Alola": "알로라", "Galar": "가라르", "Hisui": "히스이",
            "Paldea": "팔데아", "Paldea-Combat": "팔데아", "Paldea-Blaze": "팔데아", "Paldea-Aqua": "팔데아"}
FORME_KO.update({"Mega-Z": "메가", "M-Mega": "메가", "F-Mega": "메가"})
FORME_SUFFIX = {"Mega-X": " X", "Mega-Y": " Y", "Mega-Z": " Z", "F-Mega": "(암컷)"}
# Showdown 폼 이름 → PokeAPI 폼 식별자 꼬리
FORME_ALIAS = {"F": "female", "M": "male", "Four": "family-of-four", "Low-Key": "low-key"}

# PokeAPI에 없거나 다르게 들어간 이름 (필요할 때 추가)
KO_EXTRA = {
    "species": {"polteageistantique": "포트데스(진품)", "basculegionf": "대쓰여너(암컷)", "mausholdfour": "파밀리쥐(네 식구)",
                "squawkabillyblue": "시비꼬(블루 페더)", "squawkabillyyellow": "시비꼬(옐로 페더)",
                "squawkabillywhite": "시비꼬(화이트 페더)", "palafinhero": "돌핀맨(마이티폼)",
                "taurospaldeacombat": "팔데아켄타로스(컴뱃종)", "taurospaldeablaze": "팔데아켄타로스(블레이즈종)",
                "taurospaldeaaqua": "팔데아켄타로스(워터종)", "greninjabond": "개굴닌자(유대변화)",
                "tatsugiri": "싸리용(젖힌 모습)", "tatsugiridroopy": "싸리용(늘어진 모습)",
                "tatsugiristretchy": "싸리용(뻗은 모습)", "tatsugiricurlymega": "메가싸리용(젖힌 모습)",
                "tatsugiridroopymega": "메가싸리용(늘어진 모습)", "tatsugiristretchymega": "메가싸리용(뻗은 모습)"},
    "moves": {"brickbreak": "깨트리기"},   # 게임 화면 기준 (PokeAPI에는 예전 이름 '깨뜨리다')
    "items": {"leek": "대파"},
    "abilities": {"embodyaspectcornerstone": "면영활성(주춧돌)", "embodyaspecthearthflame": "면영활성(화덕)",
                  "embodyaspectteal": "면영활성(벽록)", "embodyaspectwellspring": "면영활성(우물)"},
}


def to_id(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def read(csv_dir: Path, name: str):
    with open(csv_dir / f"{name}.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def names(csv_dir, table, key):
    ids = {r["id"]: r["identifier"] for r in read(csv_dir, table)}
    out = {}
    for r in read(csv_dir, f"{key}_names"):
        if r["local_language_id"] == str(KO):
            ident = ids.get(r[f"{key}_id"])
            if ident:
                out[to_id(ident)] = r["name"]
    return out


def main(csv_dir: Path):
    species_ko = {}
    sp_ids = {r["id"]: r["identifier"] for r in read(csv_dir, "pokemon_species")}
    for r in read(csv_dir, "pokemon_species_names"):
        if r["local_language_id"] == str(KO) and r["pokemon_species_id"] in sp_ids:
            species_ko[to_id(sp_ids[r["pokemon_species_id"]])] = r["name"]
    # 폼 이름 (예: 워시로토무) — pokemon_form_names의 pokemon_name 열
    form_ids = {r["id"]: r["identifier"] for r in read(csv_dir, "pokemon_forms")}
    form_ko = {}
    for r in read(csv_dir, "pokemon_form_names"):
        if r["local_language_id"] == str(KO) and r.get("pokemon_name"):
            form_ko[to_id(form_ids.get(r["pokemon_form_id"], ""))] = r["pokemon_name"]
    form_name_ko = {}
    for r in read(csv_dir, "pokemon_form_names"):
        if r["local_language_id"] == str(KO) and r.get("form_name"):
            form_name_ko[to_id(form_ids.get(r["pokemon_form_id"], ""))] = r["form_name"]

    moves_ko = names(csv_dir, "moves", "move")
    items_ko = names(csv_dir, "items", "item")
    abil_ko = names(csv_dir, "abilities", "ability")
    nat_ko = names(csv_dir, "natures", "nature")
    type_ko = names(csv_dir, "types", "type")

    def load(n):
        return json.loads((DATA / f"{n}.json").read_text(encoding="utf-8"))

    out = {"species": {}, "moves": {}, "items": {}, "abilities": {}, "natures": {}, "types": {}}
    missing = {k: [] for k in out}
    for sid, v in load("species").items():
        base_ko = species_ko.get(to_id(v["baseSpecies"]))
        ko = form_ko.get(sid)
        if not ko and base_ko:
            forme = v.get("forme") or ""
            if not forme:
                ko = base_ko
            elif forme in FORME_KO:
                ko = f"{FORME_KO[forme]}{base_ko}{FORME_SUFFIX.get(forme, '')}"
            else:
                key = to_id(v["baseSpecies"] + FORME_ALIAS.get(forme, forme))
                fn = form_name_ko.get(key) or form_name_ko.get(sid)
                if fn:
                    ko = fn if base_ko in fn else f"{base_ko}({fn})"
        ko = KO_EXTRA["species"].get(sid, ko)
        if ko:
            out["species"][sid] = ko
        else:
            missing["species"].append(v["name"])
    for kind, src in (("moves", moves_ko), ("items", items_ko), ("abilities", abil_ko), ("natures", nat_ko)):
        for k, v in load(kind).items():
            ko = KO_EXTRA.get(kind, {}).get(k) or src.get(k)
            if ko:
                out[kind][k] = ko
            else:
                missing[kind].append(v["name"])
    for t in ("normal fire water electric grass ice fighting poison ground flying psychic bug rock ghost dragon dark "
              "steel fairy").split():
        out["types"][t] = type_ko.get(t, t)

    (DATA / "ko_names.json").write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")
    for k, v in missing.items():
        print(f"{k}: 한국어 {len(out[k])}개, 없음 {len(v)}개 {v[:30]}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
