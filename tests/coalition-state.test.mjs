import test from 'node:test';
import assert from 'node:assert/strict';
import {
  coalitionSummary, createControlState, applyControlTransfer, undoControlTransfer,
  createResourceState, upgradeResource, setResourceSupport, resourceSummary, attemptResourceLaunch, undoResource,
  createReformState, setReformQuorum, setReformSupport, voteReform, undoReform, reformAttemptSummary,
} from '../site/coalition-state.mjs';

test('the same transfer removes veto at 6 and creates another veto at 7', () => {
  for (const [quorum, expected] of [[6, []], [7, [0, 1]], [10, [0, 1, 2]]]) {
    const initial = createControlState(quorum);
    const changed = applyControlTransfer(initial, 0, 1);
    assert.deepEqual(changed.units, [4, 4, 2]);
    assert.deepEqual(coalitionSummary(changed.units, quorum).veto, expected);
    assert.equal(changed.units.reduce((a, b) => a + b), 10);
    assert.deepEqual(undoControlTransfer(changed), initial);
  }
});

test('control transfers cannot delete a group or change total control', () => {
  let state = createControlState();
  for (let n = 0; n < 20; n++) state = applyControlTransfer(state, 0, 1);
  assert.deepEqual(state.units, [1, 7, 2]);
  assert.equal(state.history.length, 4);
  assert.strictEqual(applyControlTransfer(state, 1, 1), state);
  for (let n = 0; n < 4; n++) state = undoControlTransfer(state);
  assert.deepEqual(state.units, [5, 3, 2]);
});

test('four upgrades can reach nine centres but resources alone do not launch', () => {
  let state = createResourceState();
  for (const resource of [2, 2, 2, 1]) state = upgradeResource(state, resource);
  assert.equal(resourceSummary(state).capacity, 9);
  assert.equal(state.credits, 0);
  state = attemptResourceLaunch(state);
  assert.equal(state.launched, false);
  assert.equal(state.lastAttempt.hasResources, true);
  assert.equal(state.lastAttempt.passes, false);
  state = setResourceSupport(state, 0, true);
  state = attemptResourceLaunch(state);
  assert.equal(state.launched, true);
  assert.equal(state.lastAttempt.success, true);
  assert.strictEqual(upgradeResource(state, 0), state);
  state = undoResource(state);
  assert.equal(state.launched, false);
  assert.deepEqual(state.capacities, [10, 10, 9]);
});

test('votes alone do not launch; a wasted upgrade consumes the limited stock', () => {
  let state = setResourceSupport(createResourceState(), 0, true);
  state = attemptResourceLaunch(state);
  assert.equal(state.launched, false);
  assert.equal(state.lastAttempt.passes, true);
  assert.equal(state.lastAttempt.hasResources, false);
  for (let n = 0; n < 4; n++) state = upgradeResource(state, 0);
  assert.equal(state.credits, 0);
  assert.equal(resourceSummary(state).capacity, 3);
  assert.strictEqual(upgradeResource(state, 2), state);
  state = undoResource(state);
  assert.equal(state.credits, 1);
  assert.deepEqual(state.capacities, [16, 8, 3]);
});

test('first reform changes the second: same votes pass at 6 and stop at 7', () => {
  for (const quorum of [6, 7]) {
    let state = voteReform(createReformState(quorum));
    assert.deepEqual(state.units, [4, 4, 2]);
    assert.equal(state.stage, 1);
    assert.equal(state.locked, true);
    assert.deepEqual(state.support, [true, false, true]);
    state = voteReform(state);
    assert.equal(state.history.at(-1).votes, 6);
    assert.equal(state.history.at(-1).passes, quorum === 6);
    assert.deepEqual(state.units, quorum === 6 ? [4, 3, 3] : [4, 4, 2]);
    assert.equal(state.stage, quorum === 6 ? 2 : 1);
    assert.equal(state.units.reduce((a, b) => a + b), 10);
  }
});

test('the second refusal can be overcome by changing manual support', () => {
  let state = voteReform(voteReform(createReformState(7)));
  state = setReformSupport(state, 1, true);
  state = voteReform(state);
  assert.equal(state.stage, 2);
  assert.deepEqual(state.units, [4, 3, 3]);
  assert.equal(state.history.at(-1).votes, 10);
  assert.strictEqual(voteReform(state), state);
});

test('rule is fixed after voting, and undo restores exact preceding state', () => {
  const initial = createReformState(7);
  const first = voteReform(initial);
  assert.throws(() => setReformQuorum(first, 6), /fixed/);
  const second = voteReform(first);
  assert.deepEqual(undoReform(second), first);
  assert.deepEqual(undoReform(first), initial);
  assert.equal(setReformQuorum(undoReform(first), 6).quorum, 6);
  const rejected = voteReform(createReformState(10));
  assert.equal(rejected.stage, 0);
  assert.equal(rejected.locked, true);
  assert.throws(() => setReformQuorum(rejected, 6), /fixed/);
});

test('saved attempts keep their own state while the next attempt changes', () => {
  const state = voteReform(voteReform(createReformState(6)));
  const saved = reformAttemptSummary(state);
  saved.units[0] = 100;
  saved.history[0].before.units[0] = 100;
  saved.history[0].support[0] = false;
  assert.deepEqual(state.units, [4, 3, 3]);
  assert.deepEqual(state.history[0].before.units, [5, 3, 2]);
  assert.deepEqual(state.history[0].support, [true, true, false]);
});
