/**
 * DQN 학습용 팀 풀 생성기 (선택 사항: data/teams/ 에 이미 2,000팀이 들어 있음).
 *
 * Showdown 챔피언스 랜덤 배틀 세트(포켓몬별 역할형 기술 구성)로 팀을 만들고,
 * BSS 규칙에 맞게 다듬은 뒤(레벨 50, 도구 중복 제거, 능력 포인트 배분) 규칙 검사기를 통과한 팀만 저장한다.
 *
 * 포맷은 data/processed/champions/meta.json(현재 레귤레이션)을 따른다.
 * data/teams/reg<코드>/extra_sets.json이 있으면(tools/make_reg_sets.py) 그 세트도 섞는다.
 *
 * 사용법 (project 폴더, Showdown을 한 번 이상 실행해서 dist 폴더가 있어야 함):
 *   node tools/make_team_pool.js 2000
 *   → data/teams/reg<코드>/pool_train.json (90%), pool_eval.json (10%)   예: data/teams/regmd/
 */
'use strict';
const fs = require('fs');
const path = require('path');

const PS = path.resolve(process.argv[3] || 'showdown/pokemon-showdown');
const {Dex, Teams, TeamValidator} = require(path.join(PS, 'dist', 'sim'));
const GenMod = require(path.join(PS, 'dist', 'data', 'random-battles', 'champions', 'teams'));
const Gen = GenMod.default || GenMod.RandomChampionsTeams;

const META = JSON.parse(fs.readFileSync(path.resolve('data', 'processed', 'champions', 'meta.json'), 'utf8'));
const FORMAT = META.formatId;                                  // 예: gen9championsbssregmd
const REG = (META.format.match(/Reg ([A-Z])-([A-Z])/) || []).slice(1).join('').toLowerCase();   // 예: md
const OUT_DIR = path.resolve('data', 'teams', `reg${REG}`);
const EXTRA = path.join(OUT_DIR, 'extra_sets.json');
const extraSets = fs.existsSync(EXTRA) ? JSON.parse(fs.readFileSync(EXTRA, 'utf8')) : {};
const dex = Dex.mod('champions');
const validator = TeamValidator.get(FORMAT);
const ITEM_POOL = ['Life Orb', 'Focus Sash', 'Sitrus Berry', 'Leftovers', 'Lum Berry', 'Rocky Helmet', 'Expert Belt',
	'Shell Bell', 'Quick Claw', 'Mental Herb', 'White Herb', 'Kings Rock', 'Bright Powder', 'Scope Lens']
	.filter(i => dex.items.get(i).exists && !dex.items.get(i).isNonstandard);

function fix(team) {
	const used = new Set();
	for (const s of team) {
		// 색·무늬만 다른 폼(Vivillon-Ocean, Florges-White 등)은 기본 폼으로 (학습 데이터에는 기본 폼만 있음)
		if (dex.species.get(s.species).isCosmeticForme) s.species = dex.species.get(s.species).baseSpecies;
		const sp = dex.species.get(s.species);
		const item = dex.items.get(s.item);
		// 도구 없는 포켓몬은 poke-env가 팀 텍스트를 잘못 읽으므로("Emolga (F)" → emolgaf) 항상 도구를 채운다
		if (item.exists && (item.megaStone || !used.has(item.id))) {
			used.add(item.id);
		} else {
			const free = ITEM_POOL.filter(i => !used.has(dex.items.get(i).id));
			s.item = free[Math.floor(Math.random() * free.length)] || '';
			used.add(dex.items.get(s.item).id);
		}
		const phys = s.moves.filter(m => dex.moves.get(m).category === 'Physical').length;
		const spec = s.moves.filter(m => dex.moves.get(m).category === 'Special').length;
		const main = phys >= spec ? 'atk' : 'spa';
		const bs = sp.baseStats;
		const bulky = Math.max(bs.atk, bs.spa) < 95 && bs.hp + bs.def + bs.spd > 270;
		s.evs = {hp: 0, atk: 0, def: 0, spa: 0, spd: 0, spe: 0};
		if (bulky) {
			const d = bs.def >= bs.spd ? 'spd' : 'def';
			s.evs.hp = 32; s.evs[d] = 32; s.evs[main] = 2;
			s.nature = d === 'def' ? (main === 'atk' ? 'Impish' : 'Bold') : (main === 'atk' ? 'Careful' : 'Calm');
		} else {
			s.evs[main] = 32; s.evs.spe = 32; s.evs.hp = 2;
			s.nature = main === 'atk' ? (Math.random() < 0.5 ? 'Adamant' : 'Jolly') : (Math.random() < 0.5 ? 'Modest' : 'Timid');
		}
		s.level = 50; s.shiny = false;
		s.ivs = {hp: 31, atk: 31, def: 31, spa: 31, spd: 31, spe: 31};
	}
	return team;
}

const N = Number(process.argv[2] || 2000);
const pool = [];
let tries = 0;
while (pool.length < N && tries < N * 3) {
	tries++;
	// 시드를 직접 넣어 매번 다른 팀을 만든다 (gen5 형식 시드는 어떤 환경에서도 동작)
	const seed = 'gen5,' + Array.from({length: 4}, () => Math.floor(Math.random() * 0x10000).toString(16).padStart(4, '0')).join('');
	const gen = new Gen('gen9championsrandombattle', seed);
	if (Object.keys(extraSets).length) gen.randomSets = {...gen.randomSets, ...extraSets};
	const team = fix(gen.getTeam());
	if (!validator.validateTeam(team)) pool.push(Teams.export(team));
}
pool.sort(() => Math.random() - 0.5);
const cut = Math.floor(pool.length * 0.9);
const out = OUT_DIR;
fs.mkdirSync(out, {recursive: true});
fs.writeFileSync(path.join(out, 'pool_train.json'), JSON.stringify(pool.slice(0, cut)));
fs.writeFileSync(path.join(out, 'pool_eval.json'), JSON.stringify(pool.slice(cut)));
console.log(`[${META.format}] 팀 ${pool.length}개 생성 (시도 ${tries}) → 학습 ${cut} / 평가 ${pool.length - cut} → ${out}`);
