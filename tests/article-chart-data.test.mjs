import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {articleChartData, chartSources} from '../scripts/article_chart_data.mjs';
import {localVeto} from '../site/math.mjs';

const root=path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const read=async file=>JSON.parse(await fs.readFile(path.join(root,file),'utf8'));
const research=await read(chartSources.research), countries=await read(chartSources.countries);

test('corrected v9 article figures and embedded data use the stabilized saved results', async () => {
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'ai-race-article-data-'));
  try {
    const output=path.join(dir,'index.html');
    const revision='b'.repeat(40);
    const browserSources=['article-site/experiments.js','article-site/research.js','article-site/research-view.mjs','site/app.mjs','site/math.mjs','site/charts.mjs','site/coalition-state.mjs'];
    const originals=await Promise.all(browserSources.map(name=>fs.readFile(path.join(root,name),'utf8')));
    execFileSync(process.execPath,['scripts/build_article_site.mjs','--output',output],{cwd:root,env:{...process.env,GITHUB_SHA:revision}});
    const html=await fs.readFile(path.join(dir,'v9.html'),'utf8');
    assert.ok((await fs.readFile(output,'utf8')).includes('href="v9.html"'));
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
    assert.deepEqual(data.vetoGame,research.veto, 'reader decisions must use the exact published coefficient table');
    const game=localVeto(data.vetoGame,data.veto.reference);
    assert.equal(game.outcomeName,'pause');
    assert.equal([...html.matchAll(/data-first-action="[0-3]"/g)].length,4);
    for (const cell of data.cells) {
      const source=sourceCells.find(item=>item.horizon===cell.horizon&&item.fee===cell.fee);
      assert.deepEqual(cell.bestRule,source.bestRule);
      assert.deepEqual(cell.constantRule,source.constantRule);
    }
    const current=data.cells.find(cell=>cell.horizon===12&&cell.fee===0);
    assert.equal(current.label,'+3,567%');
    assert.equal(current.bestRule.feature,'donor_largest');
    assert.equal(current.bestRule.off.id,3);
    assert.equal(current.bestRule.on.id,2);
    assert.ok(html.includes('id="reform-experiment"'));
    assert.ok(!html.includes('2,065%'));
    assert.ok(html.includes('интервал 3,40–3,73%'));
    assert.ok(html.includes('<td>+3,874%</td>'), 'three-digit table rounds the full source value once');
    assert.ok(html.includes('>×4,174</span>'));
    assert.ok(html.includes(`https://github.com/megamen32/ai-race/blob/${revision}/${chartSources.countries}`));
    // Audit every copied module reference, rather than only the entry scripts.
    const outputFiles=[];
    const walk=async directory=>{
      for(const entry of await fs.readdir(directory,{withFileTypes:true})){
        const file=path.join(directory,entry.name);
        if(entry.isDirectory())await walk(file);else outputFiles.push(file);
      }
    };
    await walk(dir);
    const references=[];
    for(const file of outputFiles.filter(file=>/\.(?:html|m?js)$/.test(file))){
      const contents=await fs.readFile(file,'utf8');
      const matches=file.endsWith('.html')?[...contents.matchAll(/\b(?:src|href)\s*=\s*(['"])([^'"\s]+)\1/g)]:[...contents.matchAll(/(['"])(\.{1,2}\/[^'"\s]+)\1/g)];
      for(const match of matches){
        const reference=match[2];
        if(/^(?:[a-z][a-z\d+.-]*:|\/|#)/i.test(reference))continue;
        const pathname=reference.split(/[?#]/)[0];
        if(!/\.(?:m?js|css|json)$/.test(pathname))continue;
        const query=reference.split('#')[0].split('?')[1]??'';
        assert.equal(new URLSearchParams(query).get('v'),revision,`${path.relative(dir,file)} must version ${reference}`);
        const target=path.resolve(path.dirname(file),pathname);
        assert.ok(target.startsWith(dir+path.sep),'relative browser dependencies stay within the output');
        assert.ok((await fs.stat(target)).isFile(),`referenced dependency exists: ${reference}`);
        references.push([path.relative(dir,file),pathname]);
      }
    }
    for(const edge of [
      ['experiments.js','./lab/coalition-state.mjs'],['experiments.js','./lab/math.mjs'],
      ['research.js','./lab/math.mjs'],['research.js','./research-view.mjs'],
      ['lab/app.mjs','./math.mjs'],['lab/app.mjs','./charts.mjs'],
      ['lab/coalition-state.mjs','./math.mjs'],['lab/app.mjs','./data/research.json'],
      ['lab/index.html','./app.mjs'],['lab/index.html','./style.css'],['lab/index.html','./data/research.json'],
    ])assert.ok(references.some(actual=>actual[0]===edge[0]&&actual[1]===edge[1]),`dependency coverage includes ${edge.join(' → ')}`);
    assert.deepEqual(await Promise.all(browserSources.map(name=>fs.readFile(path.join(root,name),'utf8'))),originals,'build must not rewrite source imports');
    assert.deepEqual(await fs.readFile(path.join(dir,'lab/data/research.json')),await fs.readFile(path.join(root,'site/data/research.json')),'versioning must not modify saved research data');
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
