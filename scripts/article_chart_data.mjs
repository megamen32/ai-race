// One data boundary for the public article's numerical figures.
import fs from 'node:fs/promises';
import path from 'node:path';

export const chartSources = {
  research: 'site/data/research.json',
  countries: 'benchmarks/solver/country-baseline-1024/v7-3-growth/result.json',
};
export const ru = (n, digits=2) => n.toLocaleString('ru-RU', {
  minimumFractionDigits: digits, maximumFractionDigits: digits,
});
export const signed = (n, digits=2) => `${n >= 0 ? '+' : '−'}${ru(Math.abs(n), digits)}`;

export function articleChartData(research, countryResult) {
  const finite = value => {
    if (!Number.isFinite(value)) throw new Error('Article chart requires finite source values.');
    return value;
  };
  const v = research.veto;
  if (v.veto_groups.length !== 1) throw new Error('Review the article for multiple pivotal groups.');
  const group = v.veto_groups[0], player = group.player, mode = v.public_best_mode;
  const difference = key => finite(v.partition[key][mode][player].decimal - v.partition[key][3][player].decimal);
  const veto = {
    intercept: difference('money'), slope: difference('power'),
    threshold: finite(group.weakly_prefers_pause_region.lower.decimal),
    publicGain: finite(v.public_net_gain_per_fund), reference: finite(v.influence_reference),
  };
  if (veto.slope >= 0 || veto.threshold < 0 || veto.threshold > 2 ||
      Math.abs(veto.intercept + veto.slope * veto.threshold) > 1e-12) {
    throw new Error('The saved veto no longer fits the article figure; review its interpretation.');
  }
  const rules = research.sharedRules;
  const defaultCells = rules.cells.filter(cell => cell.n === 3 &&
    cell.horizon === rules.defaultHorizon && cell.fee === rules.defaultFee);
  if (defaultCells.length !== 1 || !defaultCells[0].bestRule) {
    throw new Error('Article delegation figure requires exactly one saved default rule.');
  }
  const winningRule = defaultCells[0].bestRule;
  if (typeof winningRule.feature !== 'string' || typeof winningRule.label !== 'string') {
    throw new Error('Article delegation figure is missing its saved rule trigger.');
  }
  for (const branch of ['off', 'on']) {
    const state = winningRule[branch];
    if (!state || !Number.isInteger(state.requiredVotes) || !Number.isInteger(state.totalVotes) ||
        state.requiredVotes < 1 || state.requiredVotes > state.totalVotes ||
        !Number.isFinite(state.quorum) || state.quorum <= 0 || state.quorum > 1 ||
        !Number.isFinite(state.authority) || state.authority < 0 || state.authority > 1) {
      throw new Error(`Article delegation figure is missing valid saved ${branch} rule fields.`);
    }
  }

  const cells = rules.horizons.flatMap(horizon => rules.fees.map(fee => {
    const matches = rules.cells.filter(cell => cell.n === 3 && cell.horizon === horizon && cell.fee === fee);
    if (matches.length !== 1) throw new Error(`Missing or duplicate article cell: ${horizon}/${fee}.`);
    const cell = matches[0];
    const digits = (horizon === rules.defaultHorizon && fee === rules.defaultFee) ||
      (cell.noise && !cell.selectedConstant) ? 3 : 2;
    const gainPercent = finite(cell.gainPercent);
    const ciPercent = cell.ciPercent.map(finite);
    if (ciPercent.length !== 2 || ciPercent[0] > ciPercent[1]) throw new Error('Invalid article confidence interval.');
    let note = `Оценка проекта: ${horizon} лет. Цена изменения: ${fee * 100}% бюджета. `;
    if (horizon === rules.defaultHorizon && fee === rules.defaultFee) {
      note += `На ${cell.heldoutPaths} новых траекториях: интервал ${ru(ciPercent[0])}–${ru(ciPercent[1])}%.`;
    } else if (cell.noise && !cell.selectedConstant) note += 'Разница неотличима от шума расчёта.';
    else if (cell.selectedConstant) note += 'Лучшим выбрано постоянное правило.';
    else if (horizon === rules.horizons[0] && fee > 0) note += 'Расход меняет поведение участников. Это не доказательство пользы лишних затрат.';
    else note += 'Условное общее правило сравнивается с лучшим постоянным.';
    return {horizon, fee, gainPercent, ciPercent, digits, note,
      // Keep the article's display precision; never round the underlying result.
      displayGain: Number(gainPercent.toFixed(digits)),
      label: gainPercent === 0 ? '0%' : `${signed(gainPercent, digits)}%`,
      noise: cell.noise, selectedConstant: cell.selectedConstant,
      heldoutPaths: cell.heldoutPaths, bestRule: cell.bestRule, constantRule: cell.constantRule,
      selectionPaths: cell.selectionPaths};
  }));
  if (cells.length !== 9) throw new Error('Review the article layout for the changed rule grid.');
  if (countryResult.version !== 'v7' || countryResult.countries.join(',') !== 'USA,CHN,RUS' || countryResult.years !== 60) {
    throw new Error('The article country source must be the saved three-country v7 experiment.');
  }
  const growth = countryResult.independent_validation.report.growth;
  if (growth.length !== 3) throw new Error('Expected three held-out country multipliers.');
  const countries = countryResult.countries.map((code, i) => ({
    code, label: research.metadata.countryLabels[code], multiple: finite(growth[i]),
  }));
  return {sources: chartSources, winningRule, veto, vetoGame: v, cells, countries,
    horizons: rules.horizons, fees: rules.fees,
    defaultHorizon: rules.defaultHorizon, defaultFee: rules.defaultFee,
    simulationYears: rules.simulationYears};
}

export async function readArticleChartData(root) {
  const [research, countries] = await Promise.all(Object.values(chartSources).map(async source =>
    JSON.parse(await fs.readFile(path.join(root, source), 'utf8'))));
  return articleChartData(research, countries);
}
