import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {articleChartData, chartSources} from '../scripts/article_chart_data.mjs';

const root=path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const read=async file=>JSON.parse(await fs.readFile(path.join(root,file),'utf8'));
const research=await read(chartSources.research), countries=await read(chartSources.countries);

test('built article figures and embedded data use the saved results', async () => {
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'ai-race-article-data-'));
  try {
    const output=path.join(dir,'index.html');
    execFileSync(process.execPath,['scripts/build_article_site.mjs','--output',output],{cwd:root});
    const html=await fs.readFile(output,'utf8');
    const data=JSON.parse(html.match(/<script type="application\/json" id="article-chart-data">(.*?)<\/script>/s)[1]);
    assert.deepEqual(data,articleChartData(research,countries));
    const sourceCells=research.sharedRules.cells.filter(cell=>cell.n===3);
    const buttons=[...html.matchAll(/data-rule-gain="([^"]+)" data-horizon="([^"]+)" data-cost="([^"]+)"/g)];
    assert.equal(buttons.length,9);
    for (const [,gain,horizon,cost] of buttons) {
      const source=sourceCells.find(cell=>cell.horizon===Number(horizon)&&cell.fee*100===Number(cost));
      assert.equal(Number(gain),source.gainPercent);
      assert.deepEqual(data.cells.find(cell=>cell.horizon===Number(horizon)&&cell.fee*100===Number(cost)).ciPercent,source.ciPercent);
    }
    assert.deepEqual([...html.matchAll(/data-country-value="([^"]+)"/g)].map(match=>Number(match[1])),
      countries.independent_validation.report.growth);
    const [,left,right]=html.match(/class="chart-line" d="M55 ([^ ]+) L585 ([^"]+)"/);
    for (const [lambda,y] of [[0,Number(left)],[2,Number(right)]]) {
      const plottedGain=.5-(y-24)/200*1.2;
      assert.ok(Math.abs(plottedGain-(data.veto.intercept+lambda*data.veto.slope))<1e-14);
    }
    const current=data.cells.find(cell=>cell.horizon===12&&cell.fee===0);
    assert.equal(current.label,'+2,065%');
    assert.ok(html.includes('интервал 1,93–2,20%'));
    assert.ok(html.includes('<td>+7,152%</td>'), 'three-digit table rounds the full source value once');
    assert.ok(html.includes('>×4,174</span>'));
    const revision=/^[a-f0-9]{40}$/.test(process.env.GITHUB_SHA??'')?process.env.GITHUB_SHA:'main';
    assert.ok(html.includes(`https://github.com/megamen32/ai-race/blob/${revision}/${chartSources.countries}`));
  } finally { await fs.rm(dir,{recursive:true,force:true}); }
});

test('updated gains, confidence intervals and country results reach article labels', () => {
  const changed=structuredClone(research), updatedCountries=structuredClone(countries);
  const cell=changed.sharedRules.cells.find(cell=>cell.n===3&&cell.horizon===12&&cell.fee===0);
  cell.gainPercent=3.1234; cell.ciPercent=[2.5,3.8];
  cell.bestRule.on={id:1,quorum:0.51,authority:0.25,requiredVotes:6,totalVotes:10};
  updatedCountries.independent_validation.report.growth[0]=4.2;
  const data=articleChartData(changed,updatedCountries);
  const rendered=data.cells.find(cell=>cell.horizon===12&&cell.fee===0);
  assert.equal(rendered.label,'+3,123%');
  assert.deepEqual(data.winningRule,cell.bestRule);
  assert.ok(rendered.note.includes('интервал 2,50–3,80%'));
  assert.equal(data.countries[0].multiple,4.2);
  cell.gainPercent=NaN;
  assert.throws(()=>articleChartData(changed,updatedCountries),/finite/);
});


test('delegation figure refuses missing saved rule data', () => {
  const changed=structuredClone(research);
  const cell=changed.sharedRules.cells.find(cell=>cell.n===3&&cell.horizon===12&&cell.fee===0);
  delete cell.bestRule;
  assert.throws(()=>articleChartData(changed,countries),/saved default rule/);
});
