import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  bottleneck, concentration, transferControl, vetoPlayers, weightedDecision,
  solveSequential, localVeto, budgetFlow, frontier,
} from '../site/math.mjs';

const readJSON = relative => JSON.parse(readFileSync(new URL(relative, import.meta.url), 'utf8'));
const fixture = readJSON('./fixtures/site-ballots.json');
const research = readJSON('../site/data/research.json');
const researchSource = research.metadata.researchSource || 'benchmarks/solver/project-valued-20261212';
const published = readJSON('../' + researchSource.replace(/\/$/, '') + '/local-veto.json');
const compareFractions = (a, b) => {
  const difference = BigInt(a.numerator) * BigInt(b.denominator) - BigInt(b.numerator) * BigInt(a.denominator);
  return difference < 0n ? -1 : difference > 0n ? 1 : 0;
};
const close = (actual, expected, tolerance = 1e-12) => {
  assert.ok(Math.abs(actual - expected) <= tolerance, `${actual} != ${expected} within ${tolerance}`);
};

test('bottleneck identifies all binding capacities, including ties and zero', () => {
  assert.deepEqual(bottleneck(10, 8, 3), { capacity: 3, limiting: ['power'] });
  assert.deepEqual(bottleneck(3, 8, 3), { capacity: 3, limiting: ['money', 'power'] });
  assert.deepEqual(bottleneck(0, 0, 0), { capacity: 0, limiting: ['money', 'chips', 'power'] });
  assert.throws(() => bottleneck(10, -1, 3), RangeError);
  assert.throws(() => bottleneck(Infinity, 8, 3), RangeError);
});

test('control transfers preserve total, minimum one, inputs and correct concentration', () => {
  const units = Object.freeze([5, 3, 2]);
  const result = transferControl(units, 0, 1);
  assert.deepEqual(result.units, [4, 4, 2]);
  assert.equal(result.changed, true);
  close(result.beforeHhi, .38); close(result.afterHhi, .36);
  assert.deepEqual(concentration(units).shares, [.5, .3, .2]);
  close(concentration([1, 1, 1]).hhi, 1 / 3);
  assert.deepEqual(transferControl([1, 4, 5], 0, 1).units, [1, 4, 5]);
  assert.equal(transferControl([1, 4, 5], 0, 1).changed, false);
  assert.equal(transferControl(units, 0, 0).changed, false);
  assert.throws(() => transferControl(units, 3, 0), RangeError);
  assert.throws(() => transferControl([0, 5, 5], 1, 2), RangeError);
  assert.throws(() => concentration([]), RangeError);
});

test('unilateral veto means the other holders cannot reach the required votes', () => {
  assert.deepEqual(vetoPlayers([5, 3, 2], 6), [0]);
  assert.deepEqual(vetoPlayers([4, 3, 3], 6), []);
  assert.deepEqual(vetoPlayers([5, 3, 2], 10), [0, 1, 2]);
  assert.throws(() => vetoPlayers([5, 3, 2], 11), RangeError);
});

test('weighted decisions match 1152 independently generated Python ballot leaves', () => {
  let count = 0;
  for (const sample of fixture.ballotCases) {
    for (const row of sample.rows) {
      assert.deepEqual(weightedDecision(sample.units, row.votes, sample.requiredVotes),
        { outcome: row.outcome, totals: row.totals, hasQuorum: row.hasQuorum });
      count += 1;
    }
  }
  assert.equal(count, 1152);
  // A pause that wins a quorum and a failure to reach quorum both yield pause.
  assert.equal(weightedDecision([5, 3, 2], [3, 3, 0], 6).hasQuorum, true);
  assert.equal(weightedDecision([5, 3, 2], [0, 1, 2], 6).hasQuorum, false);
});

test('backward induction matches Python sequential_outcome on diverse games and orders', () => {
  assert.equal(fixture.source.function, 'sequential_outcome');
  assert.equal(fixture.cases.length, 72);
  assert.equal(new Set(fixture.cases.map(item => item.order.join(','))).size, 6);
  for (const sample of fixture.cases) {
    const before = JSON.stringify(sample);
    const result = solveSequential(sample.units, sample.requiredVotes, sample.utilities, sample.order);
    assert.equal(result.outcome, sample.expected.outcome, sample.id);
    assert.deepEqual(result.votes, sample.expected.votes, sample.id);
    assert.deepEqual(result.utilities, sample.utilities[sample.expected.outcome], sample.id);
    assert.equal(JSON.stringify(sample), before, 'Inputs must not change');
  }
  assert.throws(() => solveSequential([5, 3, 2], 6, [[0, 0, 0]], [0, 1, 2]), RangeError);
  assert.throws(() => solveSequential([5, 3, 2], 6, Array.from({ length: 4 }, () => [0, 0, 0]), [0, 0, 2]), RangeError);
});

test('frozen veto follows every published exact boundary and open interval', () => {
  const before = JSON.stringify(published);
  for (const point of published.partition.points) {
    const result = localVeto(published, point.influence);
    assert.equal(result.outcome, point.outcome);
    assert.deepEqual(result.votes, point.votes);
  }
  for (const interval of published.partition.intervals) {
    const result = localVeto(published, interval.sample);
    assert.equal(result.outcome, interval.outcome);
    assert.deepEqual(result.votes, interval.votes);
  }
  assert.equal(JSON.stringify(published), before);
});

test('exact veto threshold is retained, with no epsilon band around it', () => {
  const holder = published.veto_groups.find(item => item.strictly_prefers_pause);
  const threshold = holder.weakly_prefers_pause_region.lower;
  const n = BigInt(threshold.numerator); const d = BigInt(threshold.denominator); const scale = 10n ** 30n;
  const below = { numerator: String(n * scale - d), denominator: String(d * scale) };
  const above = { numerator: String(n * scale + d), denominator: String(d * scale) };
  const point = published.partition.points.find(item => compareFractions(item.influence, threshold) === 0);
  const intervalAt = value => published.partition.intervals.find(item =>
    compareFractions(item.left, value) < 0 && (!item.right || compareFractions(value, item.right) < 0));
  const bindingMode = holder.binding_modes_at_lower_bound[0];
  const at = localVeto({ veto: published }, threshold);
  assert.equal(at.outcome, point.outcome);
  assert.equal(at.exactPrivateGains[bindingMode][holder.player].numerator, '0');
  const before = localVeto(published, below); const after = localVeto(published, above);
  assert.equal(before.outcome, intervalAt(below).outcome);
  assert.equal(after.outcome, intervalAt(above).outcome);
  assert.ok(BigInt(before.exactPrivateGains[bindingMode][holder.player].numerator) > 0n);
  assert.ok(BigInt(after.exactPrivateGains[bindingMode][holder.player].numerator) < 0n);
  assert.equal(localVeto(published, 0).outcome, published.vote_at_zero.outcome);
  const one = localVeto(published, 1);
  const mode = published.public_best_mode;
  assert.equal(published.influence_reference, 1);
  assert.equal(one.outcome, published.reference_vote.outcome);
  close(one.privateGains[mode][holder.player], published.private_utility_vs_pause_at_reference[mode][holder.player], 1e-14);
  close(one.nationalGains[mode], published.cash_per_fund[mode] - published.cash_per_fund[3], 1e-14);
  close(one.nationalGain, published.cash_per_fund[one.outcome] - published.cash_per_fund[3]);
  assert.deepEqual(localVeto(published, '1.0').nationalGains, one.nationalGains);
  assert.deepEqual(localVeto(published, 2).nationalGains, one.nationalGains);
  assert.throws(() => localVeto(published, -1), RangeError);
  assert.throws(() => localVeto(published, Infinity), RangeError);
});

test('public site data preserve the frozen coefficient tables', () => {
  const item = research.veto;
  assert.deepEqual(item.partition.money, published.partition.money);
  assert.deepEqual(item.partition.power, published.partition.power);
  assert.deepEqual(localVeto(research, 1), localVeto(published, 1));
});

const ledger = { gdp: 1000, fundShare: .02, creditRatio: 1, debtServiceRatio: .1,
  overheadRatio: .05, compensationRatio: .12 };

test('teaching ledger issues credit only on execution and conserves each available fund', () => {
  const expected = {
    pause: [0, 0, 0, 0, 18], rejected: [0, 1, 0, 0, 17],
    accepted: [0, 1, 2.16, 0, 14.84], failed: [0, 1, 2.16, 0, 14.84],
    executed: [20, 1, 4.56, 32.44, 0],
  };
  for (const outcome of Object.keys(expected)) {
    const r = budgetFlow({ ...ledger, outcome });
    close(r.B0, 20); close(r.debtService, 2);
    [r.credit, r.overhead, r.compensation, r.J, r.refund].forEach((value, i) => close(value, expected[outcome][i]));
    close(r.B, r.overhead + r.compensation + r.J + r.refund);
    assert.ok([r.B, r.overhead, r.compensation, r.J, r.refund].every(value => value >= 0));
  }
});

test('teaching ledger caps spending, rejects impossible debt, and handles a zero fund', () => {
  const r = budgetFlow({ ...ledger, outcome: 'executed', overheadRatio: 10 });
  assert.equal(r.overhead, r.B); assert.equal(r.J, 0); assert.equal(r.compensation, 0);
  const c = budgetFlow({ ...ledger, outcome: 'failed', compensationRatio: 10 });
  assert.equal(c.compensation, c.B - c.overhead); assert.equal(c.refund, 0);
  assert.throws(() => budgetFlow({ ...ledger, outcome: 'pause', debtServiceRatio: 2 }), RangeError);
  assert.throws(() => budgetFlow({ ...ledger, outcome: 'executed', fundShare: 2 }), RangeError);
  const z = budgetFlow({ ...ledger, gdp: 0, outcome: 'executed' });
  assert.equal(z.B, 0); assert.equal(z.J, 0); assert.equal(z.refund, 0);
});

test('logarithmic frontier has explicit milestones and does not claim realized GDP', () => {
  const start = frontier(0);
  assert.equal(start.intelligence, 0); assert.equal(start.productivity, 1);
  assert.equal(start.nextThreshold.level, 1);
  close(start.nextThreshold.researchScaled, Math.expm1(1));
  close(frontier(Math.expm1(1) - 1e-12).productivity, 1.1, 1e-12);
  close(frontier(Math.expm1(1)).productivity, 1.35);
  close(frontier(Math.expm1(2)).productivity, 1.95);
  const last = frontier(Math.expm1(3));
  close(last.productivity, 3.05); assert.equal(last.milestonesReached, 3);
  assert.equal(last.nextThreshold, null);
  close(frontier(Math.expm1(2), [0, 0, 0]).productivity, 1.2);
  assert.ok(frontier(2).intelligence - frontier(1).intelligence > frontier(11).intelligence - frontier(10).intelligence);
  assert.throws(() => frontier(-1), RangeError);
});
