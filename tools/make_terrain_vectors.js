/**
 * 필드(일렉트릭·그래스·사이코·미스트) 효과 데미지 검증용 정답 데이터를 Showdown 시뮬레이터로 만든다.
 * → tests/terrain_vectors.json (tests/test_champions_calc.py가 읽음)
 *
 * 사용 (project 폴더):
 *   node tools/make_terrain_vectors.js <showdown 폴더> [개수]
 * 땅에 있는 포켓몬/없는 포켓몬(비행·부유·풍선)을 섞어서, 필드마다 영향을 받는 타입의 기술로 데미지 16가지를 뽑는다.
 */
'use strict';
const path = require('path');
const fs = require('fs');

const PS = path.resolve(process.argv[2] || 'showdown/pokemon-showdown');
const N = parseInt(process.argv[3] || '400', 10);
const {Battle, Dex, Teams} = require(path.join(PS, 'dist', 'sim'));

const FORMAT = 'gen9championscustomgame';
const dex = Dex.forFormat(Dex.formats.get(FORMAT));
const TERRAINS = {
	electricterrain: ['Electric'], grassyterrain: ['Grass', 'GroundWeak'],
	psychicterrain: ['Psychic'], mistyterrain: ['Dragon'],
};
const STATS = ['hp', 'atk', 'def', 'spa', 'spd', 'spe'];
const NATURES = dex.natures.all().map(n => n.name);

let seed = 12345;
function rnd(n) { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return (seed >>> 8) % n; }
function pick(a) { return a[rnd(a.length)]; }

const CHAMP = new Set(Object.keys(JSON.parse(fs.readFileSync(path.resolve('data/processed/champions/species.json'), 'utf8'))));
const legal = dex.species.all().filter(s => CHAMP.has(s.id) && !s.isNonstandard && s.num > 0 && !s.battleOnly && !s.isMega && !s.cosmeticFormes?.includes?.(s.name));
function spread() {
	const sp = {};
	const a = pick(STATS); let b = pick(STATS); while (b === a) b = pick(STATS);
	sp[a] = 32; sp[b] = 32;
	const c = STATS.filter(x => x !== a && x !== b); sp[pick(c)] = 2;
	return sp;
}
function mkSet(species, item, ability, move) {
	const sp = spread();
	return {species: species.name, item, ability, moves: [move], nature: pick(NATURES), level: 50,
		evs: Object.fromEntries(STATS.map(s => [s, sp[s] || 0])), ivs: Object.fromEntries(STATS.map(s => [s, 31])), sp};
}
function movesOfType(species, types) {
	const pool = [...dex.species.getMovePool(species.id)].map(id => dex.moves.get(id))
		.filter(m => m.exists && m.category !== 'Status' && !m.damageCallback && !m.basePowerCallback && !m.ohko && m.basePower > 0 && !m.multihit && !['futuresight', 'doomdesire'].includes(m.id));
	const special = [...dex.species.getMovePool(species.id)].map(id => dex.moves.get(id)).filter(m => ['terrainpulse', 'risingvoltage', 'psyblade', 'mistyexplosion'].includes(m.id));
	if (special.length && rnd(2)) return special;
	return pool.filter(m => types.includes(m.type) || (types.includes('GroundWeak') && ['earthquake', 'bulldoze'].includes(m.id)));
}
function ungroundedVariant(species) {
	if (species.types.includes('Flying')) return {item: 'Leftovers', ability: species.abilities[0]};
	if (Object.values(species.abilities).includes('Levitate')) return {item: 'Leftovers', ability: 'Levitate'};
	return {item: 'Air Balloon', ability: species.abilities[0]};
}

const cases = [];
let tries = 0;
while (cases.length < N && tries < N * 30) {
	tries++;
	const terrain = pick(Object.keys(TERRAINS));
	const types = TERRAINS[terrain];
	const att = pick(legal); const def = pick(legal);
	const moves = movesOfType(att, types);
	if (!moves.length) continue;
	const move = pick(moves);
	const groundA = rnd(3) > 0; const groundD = rnd(3) > 0;
	const a = groundA ? {item: 'Leftovers', ability: att.abilities[0]} : ungroundedVariant(att);
	const d = groundD ? {item: 'Leftovers', ability: def.abilities[0]} : ungroundedVariant(def);
	if (groundA && att.types.includes('Flying')) continue;
	if (groundD && def.types.includes('Flying')) continue;
	if (groundA && a.ability === 'Levitate') a.ability = Object.values(att.abilities).find(x => x !== 'Levitate') || a.ability;
	if (groundD && d.ability === 'Levitate') d.ability = Object.values(def.abilities).find(x => x !== 'Levitate') || d.ability;
	if (groundA && a.ability === 'Levitate') continue;
	if (groundD && d.ability === 'Levitate') continue;
	const BAN = ['Rivalry', 'Mimicry', 'Quark Drive', 'Protosynthesis', 'Intimidate', 'Download', 'Forecast', 'Imposter', 'Trace', 'Illusion', 'Zero to Hero', 'Sand Stream', 'Drought', 'Drizzle', 'Snow Warning', 'Slow Start', 'Lightning Rod', 'Volt Absorb', 'Motor Drive', 'Sap Sipper', 'Electric Surge', 'Grassy Surge', 'Psychic Surge', 'Misty Surge', 'Seed Sower', 'Hadron Engine', 'Orichalcum Pulse', 'Stance Change'];
	if (BAN.includes(a.ability) || BAN.includes(d.ability)) continue;
	const setA = mkSet(att, a.item, a.ability, move.name);
	const setD = mkSet(def, d.item, d.ability, 'Tackle');
	let battle;
	try {
		battle = new Battle({formatid: FORMAT, seed: 'gen5,' + [1, 2, 3, 4].map(() => rnd(0xffff).toString(16).padStart(4, '0')).join('')});
		battle.setPlayer('p1', {name: 'a', team: Teams.pack([{...setA, sp: undefined}])});
		battle.setPlayer('p2', {name: 'b', team: Teams.pack([{...setD, sp: undefined}])});
		battle.makeChoices('team 1', 'team 1');
	} catch (e) { continue; }
	const A = battle.p1.active[0]; const D = battle.p2.active[0];
	if (!A || !D) continue;
	battle.field.setTerrain(terrain, A);
	A.clearBoosts(); D.clearBoosts();
	const rolls = [];
	let ok = true;
	for (let r = 0; r < 16; r++) {
		battle.random = (n) => (n === 16 ? r : 0);
		battle.randomChance = () => false;
		const m = battle.dex.getActiveMove(move.id);
		m.willCrit = false;
		if (m.id === 'terrainpulse') { m.onModifyType.call(battle, m, A); m.onModifyMove.call(battle, m, A, D); }
		const dmg = battle.actions.getDamage(A, D, m, true);
		if (typeof dmg !== 'number') { ok = false; break; }
		rolls.push(dmg);
	}
	if (!ok) continue;
	rolls.sort((x, y) => x - y);
	const nat = setA.nature.toLowerCase();
	cases.push({
		attacker: {species: att.name, sp: setA.sp, nature: nat, ability: a.ability, item: a.item.toLowerCase().replace(/[^a-z0-9]/g, '')},
		defender: {species: def.name, sp: setD.sp, nature: setD.nature.toLowerCase(), ability: d.ability, item: d.item.toLowerCase().replace(/[^a-z0-9]/g, '')},
		move: move.id, field: {terrain: terrain.replace('terrain', '')}, crit: false, expected: rolls,
	});
}
fs.writeFileSync(path.resolve('tests', 'terrain_vectors.json'), JSON.stringify({
	source: `Pokemon Showdown simulator (${FORMAT}, level 50) getDamage with terrain, 16 rolls`, cases,
}, null, 0));
console.log(`필드 데미지 정답 ${cases.length}건 → tests/terrain_vectors.json (시도 ${tries})`);
