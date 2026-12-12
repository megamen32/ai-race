import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { localVeto, weightedDecision } from '../site/math.mjs';

const data = JSON.parse(fs.readFileSync(new URL('../site/data/research.json', import.meta.url), 'utf8'));
const greater = (a, b) => BigInt(a.numerator) * BigInt(b.denominator) > BigInt(b.numerator) * BigInt(a.denominator);

test('a reader ballot fixes the first speaker while the continuation remains strategically optimal', () => {
  const boundary = localVeto(data, 1).threshold;
  for (const lambda of [0, 0.86, boundary, 0.87, 1, 2]) {
    const full = localVeto(data, lambda);
    let best = null;
    for (let action = 0; action < 4; action += 1) {
      const branch = localVeto(data, lambda, { firstAction: action });
      const [a, b, c] = branch.speakingOrder;
      assert.equal(branch.votes[a], action);
      assert.deepEqual(branch.privateGains, full.privateGains, 'choosing a ballot cannot change payoffs');
      const required = data.veto.requiredVotes ?? data.veto.veto_groups[0].required_units;
      // Independent explicit enumeration of the two remaining speakers.
      let bestB = null;
      for (let voteB = 0; voteB < 4; voteB += 1) {
        let bestC = null;
        for (let voteC = 0; voteC < 4; voteC += 1) {
          const votes = [0, 0, 0]; votes[a] = action; votes[b] = voteB; votes[c] = voteC;
          const outcome = weightedDecision(data.veto.control, votes, required).outcome;
          if (bestC === null || greater(branch.exactPrivateGains[outcome][c], branch.exactPrivateGains[bestC.outcome][c])) bestC = { votes, outcome };
        }
        if (bestB === null || greater(branch.exactPrivateGains[bestC.outcome][b], branch.exactPrivateGains[bestB.outcome][b])) bestB = bestC;
      }
      assert.equal(branch.outcome, bestB.outcome);
      assert.deepEqual(branch.votes, bestB.votes);
      if (best === null || greater(branch.exactPrivateGains[branch.outcome][a], branch.exactPrivateGains[best.outcome][a])) best = branch;
    }
    assert.equal(full.outcome, best.outcome);
    assert.deepEqual(full.votes, best.votes, 'unconstrained result must remain the best first action, with original ties');
  }
});

test('money and control decomposition preserves the existing utility table', () => {
  for (const lambda of [0, 0.5, 1, 2]) {
    const result = localVeto(data, lambda);
    result.privateGains.forEach((row, outcome) => row.forEach((value, player) => {
      assert.ok(Math.abs(value - result.moneyGains[outcome][player] - lambda * result.powerGains[outcome][player]) < 1e-12);
    }));
  }
  assert.throws(() => localVeto(data, 1, { firstAction: 4 }), RangeError);
  assert.throws(() => localVeto(data, 1, { firstAction: -1 }), RangeError);
  assert.throws(() => localVeto(data, 1, { firstAction: 0.5 }), RangeError);
});
