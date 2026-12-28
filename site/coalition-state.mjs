/**
 * Stateful teaching exercises built on the published voting arithmetic.
 * Manual support, reliable execution and upgrade packages are declared lesson
 * assumptions. These functions do not estimate incentives, GDP or ossification.
 */
import { bottleneck, concentration, transferControl, vetoPlayers, weightedDecision } from './math.mjs';

export const GROUPS = Object.freeze(['А', 'Б', 'В']);
export const INITIAL_CONTROL = Object.freeze([5, 3, 2]);
export const QUORUMS = Object.freeze([6, 7, 10]);
export const RESOURCE_INITIAL = Object.freeze([10, 8, 3]);
export const RESOURCE_TARGET = 9;
export const RESOURCE_CREDITS = 4;
export const REFORM_PROJECTS = Object.freeze([
  Object.freeze({ donor: 0, recipient: 1 }),
  Object.freeze({ donor: 1, recipient: 2 }),
]);

const validQuorum = quorum => {
  if (!QUORUMS.includes(quorum)) throw new RangeError('Choose quorum 6, 7 or 10');
  return quorum;
};
const validPlayer = player => {
  if (!Number.isInteger(player) || player < 0 || player > 2) throw new RangeError('Unknown group');
  return player;
};
const validSupport = support => {
  if (!Array.isArray(support) || support.length !== 3 || support.some(x => typeof x !== 'boolean')) {
    throw new RangeError('Support must contain three booleans');
  }
  return support;
};

export function coalitionSummary(units, quorum) {
  validQuorum(quorum);
  const veto = vetoPlayers(units, quorum);
  const coalitions = Array.from({ length: 7 }, (_, i) => i + 1).map(mask => {
    const players = GROUPS.flatMap((_, i) => mask & (1 << i) ? [i] : []);
    const votes = players.reduce((sum, i) => sum + units[i], 0);
    return { mask, players, votes, wins: votes >= quorum };
  });
  const minimal = coalitions.filter(c => c.wins && c.players.every(i => c.votes - units[i] < quorum));
  return { units: units.slice(), quorum, veto, minimal, hhi: concentration(units).hhi };
}

export function supportDecision(units, support, quorum) {
  validSupport(support);
  const game = weightedDecision(units, support.map(x => x ? 0 : 3), quorum);
  const votes = support.reduce((sum, yes, i) => sum + (yes ? units[i] : 0), 0);
  return { votes, quorum, passes: game.outcome === 0, shortfall: Math.max(0, quorum - votes) };
}

export function createResourceState() {
  return { capacities: RESOURCE_INITIAL.slice(), credits: RESOURCE_CREDITS, support: [false, true, true], launched: false, lastAttempt: null, history: [] };
}

export function resourceSummary(state) {
  const physical = bottleneck(...state.capacities);
  const vote = supportDecision(INITIAL_CONTROL, state.support, 6);
  return { ...physical, ...vote, hasResources: physical.capacity >= RESOURCE_TARGET, canLaunch: physical.capacity >= RESOURCE_TARGET && vote.passes };
}

const resourceSnapshot = state => ({ capacities: state.capacities.slice(), credits: state.credits, support: state.support.slice(), launched: state.launched, lastAttempt: state.lastAttempt ? { ...state.lastAttempt } : null });
const resourceAction = (state, kind, next) => ({ ...next, history: [...state.history, { kind, before: resourceSnapshot(state) }] });

export function upgradeResource(state, resource) {
  validPlayer(resource);
  if (state.launched || state.credits <= 0) return state;
  const next = resourceSnapshot(state);
  next.capacities[resource] += 2;
  next.credits -= 1;
  next.lastAttempt = null;
  return resourceAction(state, 'upgrade', next);
}

export function setResourceSupport(state, player, support) {
  validPlayer(player);
  if (typeof support !== 'boolean') throw new TypeError('Support must be boolean');
  if (state.launched || state.support[player] === support) return state;
  const next = resourceSnapshot(state);
  next.support[player] = support;
  next.lastAttempt = null;
  return resourceAction(state, 'support', next);
}

export function attemptResourceLaunch(state) {
  if (state.launched) return state;
  const result = resourceSummary(state);
  const next = resourceSnapshot(state);
  next.launched = result.canLaunch;
  next.lastAttempt = { capacity: result.capacity, votes: result.votes, hasResources: result.hasResources, passes: result.passes, success: result.canLaunch };
  return resourceAction(state, 'launch', next);
}

export function undoResource(state) {
  if (!state.history.length) return state;
  const previous = state.history.at(-1).before;
  return { ...resourceSnapshot(previous), history: state.history.slice(0, -1) };
}

export function createControlState(quorum = 6) {
  return { units: INITIAL_CONTROL.slice(), quorum: validQuorum(quorum), history: [] };
}

export function applyControlTransfer(state, donor, recipient) {
  const result = transferControl(state.units, donor, recipient);
  if (!result.changed) return state;
  return { ...state, units: result.units, history: [...state.history, { donor, recipient, before: state.units.slice(), after: result.units.slice(), quorum: state.quorum }] };
}

export function undoControlTransfer(state) {
  if (!state.history.length) return state;
  return { ...state, units: state.history.at(-1).before.slice(), history: state.history.slice(0, -1) };
}

export function createReformState(quorum = 6) {
  return { units: INITIAL_CONTROL.slice(), quorum: validQuorum(quorum), stage: 0, locked: false, support: [true, true, false], history: [] };
}

export function setReformQuorum(state, quorum) {
  validQuorum(quorum);
  if (state.locked && quorum !== state.quorum) throw new Error('The rule is fixed for this attempt');
  return { ...state, quorum };
}

export function setReformSupport(state, player, support) {
  validPlayer(player);
  if (typeof support !== 'boolean') throw new TypeError('Support must be boolean');
  if (state.stage >= REFORM_PROJECTS.length) return state;
  const votes = state.support.slice();
  votes[player] = support;
  return { ...state, support: votes };
}

const reformSnapshot = state => ({ units: state.units.slice(), quorum: state.quorum, stage: state.stage, locked: state.locked, support: state.support.slice() });

export function voteReform(state) {
  if (state.stage >= REFORM_PROJECTS.length) return state;
  const project = REFORM_PROJECTS[state.stage];
  const decision = supportDecision(state.units, state.support, state.quorum);
  const transfer = transferControl(state.units, project.donor, project.recipient);
  const passes = decision.passes && transfer.changed;
  const nextUnits = passes ? transfer.units : state.units.slice();
  const entry = {
    before: reformSnapshot(state), project: state.stage, donor: project.donor, recipient: project.recipient,
    votes: decision.votes, quorum: state.quorum, support: state.support.slice(), passes, after: nextUnits.slice(),
  };
  return {
    ...state, units: nextUnits, stage: state.stage + (passes ? 1 : 0), locked: true,
    support: passes && state.stage === 0 ? [true, false, true] : state.support.slice(),
    history: [...state.history, entry],
  };
}

export function undoReform(state) {
  if (!state.history.length) return state;
  return { ...reformSnapshot(state.history.at(-1).before), history: state.history.slice(0, -1) };
}

export function reformAttemptSummary(state) {
  return {
    quorum: state.quorum, completed: state.stage, units: state.units.slice(),
    veto: vetoPlayers(state.units, state.quorum),
    history: state.history.map(entry => ({ ...entry, before: reformSnapshot(entry.before), support: entry.support.slice(), after: entry.after.slice() })),
  };
}
