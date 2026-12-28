/**
 * Small, pure explanations of the published model. No browser APIs or packages.
 * localVeto changes only influence in one frozen coefficient table.
 * budgetFlow and frontier are teaching calculations, not a new v9 simulation.
 */

export const OUTCOME_NAMES = Object.freeze(['distributed', 'compensated', 'central', 'pause']);

function finiteNonnegative(value, name) {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) {
    throw new RangeError(`${name} must be a finite nonnegative number`);
  }
  return value;
}

function controlUnits(units, integer = true) {
  if (!Array.isArray(units) || units.length === 0 || units.some(value =>
    typeof value !== 'number' || !Number.isFinite(value) || value <= 0 ||
    (integer && !Number.isSafeInteger(value)))) {
    throw new RangeError('Control units must be a nonempty array of positive safe integers');
  }
  const total = units.reduce((a, b) => a + b, 0);
  if (!Number.isFinite(total) || (integer && !Number.isSafeInteger(total))) {
    throw new RangeError('Control total is outside the supported numeric range');
  }
  return total;
}

function votingInputs(units, requiredVotes) {
  const total = controlUnits(units);
  if (!Number.isSafeInteger(requiredVotes) || requiredVotes < 1 || requiredVotes > total) {
    throw new RangeError('Required votes must be an integer between one and total control');
  }
  return total;
}

export function bottleneck(money, chips, power) {
  const capacities = { money, chips, power };
  for (const [name, value] of Object.entries(capacities)) finiteNonnegative(value, name);
  const capacity = Math.min(money, chips, power);
  return { capacity, limiting: Object.keys(capacities).filter(key => capacities[key] === capacity) };
}

export function concentration(units) {
  const total = controlUnits(units, false);
  const shares = units.map(value => value / total);
  return { shares, hhi: shares.reduce((sum, share) => sum + share * share, 0) };
}

export function transferControl(units, donor, recipient) {
  controlUnits(units);
  for (const index of [donor, recipient]) {
    if (!Number.isInteger(index) || index < 0 || index >= units.length) {
      throw new RangeError('Donor and recipient must identify existing groups');
    }
  }
  const next = units.slice();
  const changed = donor !== recipient && next[donor] > 1;
  if (changed) { next[donor] -= 1; next[recipient] += 1; }
  return { units: next, changed, beforeHhi: concentration(units).hhi, afterHhi: concentration(next).hhi };
}

export function vetoPlayers(units, requiredVotes) {
  const total = votingInputs(units, requiredVotes);
  return units.flatMap((weight, player) => total - weight < requiredVotes ? [player] : []);
}

function decisionUnchecked(units, votes, requiredVotes) {
  const totals = [0, 0, 0, 0];
  votes.forEach((vote, player) => { totals[vote] += units[player]; });
  let winner = 0;
  for (let action = 1; action < 4; action += 1) {
    if (totals[action] > totals[winner]) winner = action;
  }
  const hasQuorum = totals[winner] >= requiredVotes;
  return { outcome: hasQuorum ? winner : 3, totals, hasQuorum };
}

export function weightedDecision(units, votes, requiredVotes) {
  votingInputs(units, requiredVotes);
  if (!Array.isArray(votes) || votes.length !== units.length || votes.some(vote =>
    !Number.isInteger(vote) || vote < 0 || vote > 3)) {
    throw new RangeError('Each group must cast one action from zero through three');
  }
  return decisionUnchecked(units, votes, requiredVotes);
}

function validateGame(units, requiredVotes, utilities, order, validateUtility) {
  votingInputs(units, requiredVotes);
  if (units.length !== 3 || !Array.isArray(order) || order.length !== 3 ||
      new Set(order).size !== 3 || order.some(player => !Number.isInteger(player) || player < 0 || player > 2)) {
    throw new RangeError('The game requires three players and a speaking-order permutation');
  }
  if (!Array.isArray(utilities) || utilities.length !== 4 || utilities.some(row =>
    !Array.isArray(row) || row.length !== 3 || row.some(value => !validateUtility(value)))) {
    throw new RangeError('Utilities must be a four-outcome by three-player table');
  }
}

function backwardInduction(units, requiredVotes, utilities, order, greater, firstAction = null) {
  function choose(level, votes) {
    if (level === 3) return { outcome: decisionUnchecked(units, votes, requiredVotes).outcome, votes };
    const player = order[level];
    let best = null;
    const actions = level === 0 && firstAction !== null ? [firstAction] : [0, 1, 2, 3];
    for (const action of actions) {
      const next = votes.slice(); next[player] = action;
      const candidate = choose(level + 1, next);
      if (best === null || greater(utilities[candidate.outcome][player], utilities[best.outcome][player])) {
        best = candidate;
      }
    }
    return best;
  }
  return choose(0, [0, 0, 0]);
}

/** Complete 64-leaf game; exact ties retain the lowest action at each node. */
export function solveSequential(units, requiredVotes, utilities, order = [0, 1, 2]) {
  validateGame(units, requiredVotes, utilities, order, value => typeof value === 'number' && Number.isFinite(value));
  const result = backwardInduction(units, requiredVotes, utilities, order, (a, b) => a > b);
  return { ...result, utilities: utilities[result.outcome].slice() };
}

function gcd(a, b) {
  a = a < 0n ? -a : a; b = b < 0n ? -b : b;
  while (b !== 0n) { const next = a % b; a = b; b = next; }
  return a;
}

function fraction(n, d = 1n) {
  if (d === 0n) throw new RangeError('A rational denominator cannot be zero');
  if (d < 0n) { n = -n; d = -d; }
  const divisor = gcd(n, d);
  return { n: n / divisor, d: d / divisor };
}

// Number inputs preserve the exact IEEE-754 value, like Python Fraction.from_float.
function numberFraction(value) {
  if (!Number.isFinite(value)) throw new RangeError('A finite number is required');
  if (value === 0) return fraction(0n);
  const bytes = new DataView(new ArrayBuffer(8)); bytes.setFloat64(0, value);
  const bits = bytes.getBigUint64(0);
  const exponent = Number((bits >> 52n) & 0x7ffn);
  let mantissa = bits & ((1n << 52n) - 1n);
  if (exponent !== 0) mantissa += 1n << 52n;
  if (bits >> 63n) mantissa = -mantissa;
  const shift = (exponent === 0 ? -1022 : exponent - 1023) - 52;
  return shift >= 0 ? fraction(mantissa << BigInt(shift)) : fraction(mantissa, 1n << BigInt(-shift));
}

function asFraction(value) {
  if (typeof value === 'number') return numberFraction(value);
  if (value && typeof value === 'object' && 'numerator' in value && 'denominator' in value) {
    return fraction(BigInt(value.numerator), BigInt(value.denominator));
  }
  if (typeof value === 'string') {
    const text = value.trim();
    const ratio = /^([+-]?\d+)\/([+-]?\d+)$/.exec(text);
    if (ratio) return fraction(BigInt(ratio[1]), BigInt(ratio[2]));
    const decimal = /^([+-]?)(\d+)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(text);
    if (decimal) {
      const decimals = decimal[3] || '';
      const exponent = Number(decimal[4] || 0) - decimals.length;
      if (!Number.isSafeInteger(exponent) || Math.abs(exponent) > 400) throw new RangeError('Decimal exponent is too large');
      const n = BigInt(`${decimal[1]}${decimal[2]}${decimals}`);
      return exponent >= 0 ? fraction(n * 10n ** BigInt(exponent)) : fraction(n, 10n ** BigInt(-exponent));
    }
  }
  throw new TypeError('Expected a finite number, decimal string, or numerator/denominator fraction');
}

const add = (a, b) => fraction(a.n * b.d + b.n * a.d, a.d * b.d);
const subtract = (a, b) => fraction(a.n * b.d - b.n * a.d, a.d * b.d);
const multiply = (a, b) => fraction(a.n * b.n, a.d * b.d);
const greaterFraction = (a, b) => a.n * b.d > b.n * a.d;

function fractionNumber(value) {
  const n = Number(value.n); const d = Number(value.d);
  if (Number.isFinite(n) && Number.isFinite(d)) return n / d;
  const ns = (value.n < 0n ? -value.n : value.n).toString(); const ds = value.d.toString();
  const np = ns.slice(0, 17); const dp = ds.slice(0, 17);
  return (value.n < 0n ? -1 : 1) * (Number(np) / Number(dp)) * 10 ** ((ns.length - np.length) - (ds.length - dp.length));
}

function encodedFraction(value) {
  return { numerator: String(value.n), denominator: String(value.d), decimal: fractionNumber(value) };
}

/**
 * Frozen published case only: lambda changes, money/power/control do not.
 * Accepts research.json or research.veto, retaining exact fraction coefficients.
 * A fraction lambda can represent an indifference boundary exactly; a Number
 * near that boundary is evaluated at its own exact binary value, without epsilon.
 * firstAction, when supplied, fixes only the first speaker's ballot. The two
 * remaining players still optimize by exact backward induction. This explores
 * a subgame of the same frozen case, not a new macroeconomic forecast.
 */
export function localVeto(data, lambda, { firstAction = null } = {}) {
  const item = data?.veto || data;
  const rawMoney = item?.partition?.money || item?.money;
  const rawPower = item?.partition?.power || item?.power;
  if (!rawMoney || !rawPower) throw new TypeError('Frozen money and power coefficient tables are required');
  const money = rawMoney.map(row => row.map(asFraction));
  const power = rawPower.map(row => row.map(asFraction));
  const lam = asFraction(lambda);
  if (lam.n < 0n) throw new RangeError('Influence must be nonnegative');
  const units = item.control;
  const requiredVotes = item.requiredVotes ?? item.veto_groups?.[0]?.required_units ??
    Math.ceil((item.constitution?.quorum ?? item.quorum) * units.reduce((a, b) => a + b, 0) - 1e-10);
  const rotation = item.rotation || 0;
  const order = item.speaking_order || item.speakingOrder || [0, 1, 2].map(player => (rotation + player) % 3);
  if (firstAction !== null && (!Number.isInteger(firstAction) || firstAction < 0 || firstAction > 3)) {
    throw new RangeError('First action must be null or an integer from zero through three');
  }
  validateGame(units, requiredVotes, money, order, value => value && typeof value.n === 'bigint');
  validateGame(units, requiredVotes, power, order, value => value && typeof value.n === 'bigint');
  const utilities = money.map((row, outcome) => row.map((cash, player) => add(cash, multiply(lam, power[outcome][player]))));
  const result = backwardInduction(units, requiredVotes, utilities, order, greaterFraction, firstAction);
  const gains = utilities.map(row => row.map((value, player) => subtract(value, utilities[3][player])));
  const privateGains = gains.map(row => row.map(fractionNumber));
  const moneyGains = money.map(row => row.map((value, player) => fractionNumber(subtract(value, money[3][player]))));
  const powerGains = power.map(row => row.map((value, player) => fractionNumber(subtract(value, power[3][player]))));
  const rawPublic = item.cash_per_fund || item.publicValues;
  // National gains exclude influence utility; compensation is zero-sum cash.
  const publicValues = rawPublic ? rawPublic.map(asFraction) : money.map(row => row.reduce(add, fraction(0n)));
  const nationalGains = publicValues.map(value => fractionNumber(subtract(value, publicValues[3])));
  const rawThreshold = item.threshold || item.veto_groups?.[0]?.weakly_prefers_pause_region?.lower;
  const threshold = rawThreshold ? encodedFraction(asFraction(rawThreshold)) : null;
  return {
    lambda: fractionNumber(lam), exactLambda: encodedFraction(lam), privateGains, nationalGains,
    moneyGains, powerGains, firstPlayer: order[0], speakingOrder: order.slice(), forcedFirstAction: firstAction,
    nationalGain: nationalGains[result.outcome], outcome: result.outcome, outcomeName: OUTCOME_NAMES[result.outcome],
    votes: result.votes, threshold, exactPrivateGains: gains.map(row => row.map(encodedFraction)),
  };
}

/**
 * One-period teaching ledger, NOT v9's coupled forecast or debt/market model.
 * credit/debt-service/overhead ratios multiply B0; compensationRatio multiplies
 * B after debt service. Requested overhead and compensation are capped by cash.
 * Debt service exceeding B0+issued credit is rejected, not silently forgiven.
 */
export function budgetFlow({ gdp, fundShare, creditRatio, debtServiceRatio, overheadRatio, compensationRatio, outcome }) {
  for (const [name, value] of Object.entries({ gdp, fundShare, creditRatio, debtServiceRatio, overheadRatio, compensationRatio })) {
    finiteNonnegative(value, name);
  }
  if (fundShare > 1) throw new RangeError('Fund share cannot exceed total GDP');
  if (!['pause', 'rejected', 'accepted', 'failed', 'executed'].includes(outcome)) throw new RangeError('Unknown funding outcome');
  const executed = outcome === 'executed';
  const accepted = ['accepted', 'failed', 'executed'].includes(outcome);
  const B0 = fundShare * gdp;
  const credit = executed ? creditRatio * B0 : 0;
  const debtService = debtServiceRatio * B0;
  const B = B0 + credit - debtService;
  if (!Number.isFinite(B) || B < 0) throw new RangeError('Debt service exceeds the available funding');
  const overhead = outcome === 'pause' ? 0 : Math.min(B, overheadRatio * B0);
  const compensation = accepted ? Math.min(B - overhead, compensationRatio * B) : 0;
  const remaining = Math.max(0, B - overhead - compensation);
  const J = executed ? remaining : 0;
  const refund = remaining - J;
  return { B0, credit, debtService, B, overhead, compensation, J, refund, outcome, accepted, executed };
}

/** Potential frontier, not realized adoption/GDP. Input is research / scale. */
export function frontier(researchScaled, jumps = [0.25, 0.5, 1]) {
  finiteNonnegative(researchScaled, 'researchScaled');
  if (!Array.isArray(jumps)) throw new TypeError('Jumps must be an array');
  jumps.forEach((jump, index) => finiteNonnegative(jump, `jump ${index}`));
  const intelligence = Math.log1p(researchScaled);
  let productivity = 1 + 0.1 * intelligence;
  let nextThreshold = null;
  let milestonesReached = 0;
  jumps.forEach((jump, index) => {
    const level = index + 1;
    if (intelligence >= level) { productivity += jump; milestonesReached += 1; }
    else if (nextThreshold === null) {
      const needed = Math.expm1(level);
      nextThreshold = { level, researchScaled: needed, remaining: Math.max(0, needed - researchScaled), jump };
    }
  });
  return { intelligence, productivity, nextThreshold, milestonesReached };
}
