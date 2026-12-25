import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {buildCoalitionArticle} from '../scripts/build_coalition_article.mjs';
import {articleData, summaryMarkup, countryMarkup} from '../article-site/coalition-article-view.mjs';

const root=path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const require=createRequire(path.join(root,'article-site/package.json'));
let marked;
try {({marked}=await import(require.resolve('marked')));}
catch(error){
  if(!process.env.CODEX_PRIMARY_RUNTIME_NODE_MODULES)throw error;
  ({marked}=await import(pathToFileURL(path.join(process.env.CODEX_PRIMARY_RUNTIME_NODE_MODULES,'marked/lib/marked.esm.js'))));
}
const interval={estimate:2,lower:1,upper:3};
const fixtureRegime=(family,objective)=>({
  growth:{D:3,T:4,H:5}[family],mean_gdp:{D:100,T:110,H:120}[family],
  p5_gdp:objective==='p5'?70:60,W:.7,win_probability:objective==='race'?.25:.1,
  catastrophe:{estimate:0,lower:0,upper:.01},
  rule:{s:family==='H'?.4:.5,te:family==='H'?12:4,r:family==='H'?0:.51,
    purge:false,se:family==='H'?.3:0,tau:0,trigger:'near_threshold'},
});
const fixtureObjective=objective=>{
  const difference=objective==='catastrophe'?{estimate:0,lower:0,upper:0}:interval;
  return {regimes:Object.fromEntries(['D','T','H'].map(f=>[f,fixtureRegime(f,objective)])),
    H_minus:{D:difference,T:difference},hybrid_wins_pointwise:objective!=='catastrophe',
    hybrid_wins_familywise:objective==='p5'?null:objective!=='catastrophe'};
};
const caseData={id:'baseline',paths:{final:4096},objectives:Object.fromEntries(['gdp','race','p5','catastrophe'].map(o=>[o,fixtureObjective(o)]))};
const pairNames=[['USA','EU'],['USA','RUS'],['USA','CHN'],['EU','RUS'],['EU','CHN'],['RUS','CHN']];
const comparisons=pairNames.flatMap(([a,b])=>[true,false].map(on=>({a,b,suite:'main',compensation_enabled:on,
  a_summary:{mean_growth_multiple:on?4:3,mean_W:on?.7:.5},
  b_summary:{mean_growth_multiple:on?3.5:2.5,mean_W:on?.6:.4},
  a_minus_b:{gdp:{...interval,simultaneous:interval}},
})));
const fixture={schema:'ai-race.coalition-web.v1',source:'v10_coalition',baseline:'baseline',
  catalog:2640,completed:1,expected:144,cells:[caseData],countries:{paths:1024,family_size:3488,
    cases:[{case:{id:'primary',primary:true},comparisons,result_sha256:'a'.repeat(64)}]}};
const reduced=articleData(fixture);
assert.match(summaryMarkup(reduced),/бессрочно/,'zero emergency term must mean indefinite');
assert.match(summaryMarkup(reduced,'race'),/25%/,'race uses independently selected objective data');
const riskMarkup=summaryMarkup(reduced,'catastrophe');
assert.match(riskMarkup,/Верхняя граница Уилсона: 1%/,'zero events retain Wilson uncertainty');
assert.match(riskMarkup,/Наблюдаемая разность 0 п\. п\./,'a degenerate interval retains the empirical difference');
assert.match(riskMarkup,/Парный t-интервал вырожден: неопределённость редкого риска не оценена\./,'a degenerate t interval must not imply precise risk equality');
assert.doesNotMatch(riskMarkup,/\[0; 0\]/,'zero-width risk intervals are not displayed as population uncertainty');
const variableRisk=structuredClone(reduced);
variableRisk.baseline.objectives.catastrophe.H_minus.D={estimate:0,lower:-.01,upper:.01};
assert.match(summaryMarkup(variableRisk,'catastrophe'),/0 \[-1; \+1\] п\. п\./,'nondegenerate paired risk intervals remain visible');
assert.notEqual(countryMarkup(reduced,'USA-EU','on'),countryMarkup(reduced,'USA-EU','off'),'compensation views must differ');
assert.match(countryMarkup(reduced,'USA-EU','off'),/отключена у обеих сторон/,'switch scope must include both sides');
assert.throws(()=>articleData({...fixture,source:'v9'}),/never legacy/);
assert.throws(()=>articleData({...fixture,countries:{...fixture.countries,cases:[]}}),/primary/);
assert.throws(()=>summaryMarkup(reduced,'unknown'),/Unknown/);

const sourceText=await fs.readFile(path.join(root,'article.md'),'utf8');
const turns=[5,10].flatMap(count=>['D','T','H'].map((family,i)=>({turns:count,family,gdp:100000+i*10000-count*1000,W:.5+i*.1})));
const options={sourceText,marked,base:'https://github.com/megamen32/ai-race/blob/'+'a'.repeat(40)+'/',revision:'a'.repeat(40),turns,
  visuals:{hero:'<div class="hero-art">Тезис</div>',resources:'<section id="resource-experiment">Учебный опыт</section>',countries:'<section id="countries-figure">Страны</section>'}};
const built=buildCoalitionArticle(options);
assert.equal(built.nav.length,15,'published article has fifteen chapters');
assert.equal((built.html.match(/<h2 id="section-/g)||[]).length,15);
assert.match(built.html,/data-article-model="v10-published"/);
assert.equal(built.nav[0].text,'Кассандра: Оракул, который не умеет убеждать','headings read as published');
assert.equal(built.nav[9].short,'Этажи','recursive bridge has its own chapter navigation');
assert.equal(built.nav[14].text,'Главный тест','closing argument remains the final chapter');
assert.match(built.html,/<h2 id="section-10">Что наверху, то и внизу<\/h2>/);
assert.match(built.html,/<h2 id="shoulders">На чьих плечах<\/h2>/,'related work stays as end matter');
assert.match(built.html,/<h2 id="sources">Откуда цифры<\/h2>/,'sources anchor stays reachable from the header');
assert.match(built.html,/<nav class="toplinks"[^>]*>[\s\S]*?href="v10\/recursive\/"[\s\S]*?<\/nav>/,'recursive route is reachable from the header');
assert.match(built.html,/<nav class="toplinks"[^>]*>[\s\S]*?href="lab\/"[\s\S]*?<\/nav>/,'laboratory stays linked from the header');
assert.match(built.html,/<footer class="endnote">[\s\S]*?href="v10\/recursive\/"[\s\S]*?<\/footer>/,'recursive route is reachable from the footer');
assert.match(built.html,/href="https:\/\/github\.com\/megamen32\/ai-race\/blob\/a{40}\/docs\/v10-results.md"/,'turns figure cites its pinned source');
assert.doesNotMatch(built.html,/href="docs\//,'source Markdown links must not 404 on Pages');
for(const id of ['resource-experiment','will-figure','thresholds-figure','turns-figure','width-figure','countries-figure'])assert.match(built.html,new RegExp('id="'+id+'"'),id+' is placed');
assert.equal((built.html.match(/class="pub-bar" data-family/g)||[]).length,6+14,'turns and width bars');
assert.match(built.html,/<details class="pub-details" id="programmes"><summary>Все 37 программ: план, факт, W и источники<\/summary>/,'programme tables are collapsed under their published title');
assert.doesNotMatch(built.html,/\*Image\*|&amp;#91;|\[image|Diagram:|Chart:/,'no export placeholders leak');
assert.doesNotMatch(built.html,/id="coalition-summary"|id="coalition-countries"|coalition-article-data/,'coalition widgets left with their chapter');
assert.doesNotMatch(built.html,/id="article-chart-data"|id="rules-figure"|id="veto-experiment"/,'legacy numerical widgets stay out of new article');
assert.throws(()=>buildCoalitionArticle({...options,sourceText:sourceText.replace('<!-- interactive:countries -->','')}),/required/);
assert.throws(()=>buildCoalitionArticle({...options,sourceText:sourceText.replace('<!-- interactive:countries -->','<!-- interactive:resources -->')}),/repeated/);
assert.throws(()=>buildCoalitionArticle({...options,turns:turns.slice(1)}),/turns figure/);
// Compile the actual CDP expression after template-literal evaluation. Outer
// node --check alone cannot detect an escaped slash lost in the inner script.
const checker=await fs.readFile(path.join(root,'scripts/check_article_site.mjs'),'utf8');
const checkTemplate=[...checker.matchAll(/evaluate\(`([^`]+)`\)/g)]
  .map(match=>match[1]).find(text=>text.startsWith("Array.from(document.querySelectorAll('.coalition-prose a"));
assert.ok(checkTemplate,'source-link browser assertion is present');
const evaluatedExpression=new Function('return `'+checkTemplate+'`;')();
const linksCheck=new Function('document','return ('+evaluatedExpression+');');
const mockDocument=href=>({querySelectorAll:()=>[{getAttribute:()=>href}],querySelector:()=>({})});
assert.equal(linksCheck(mockDocument('https://github.com/megamen32/ai-race/blob/main/docs/v10-results.md')),true);
assert.equal(linksCheck(mockDocument('docs/v10-results.md')),false,'broken Pages source link still fails the check');

// Exercise the real copied-output postprocessor without loading unrelated
// legacy experiment archives required by the complete site build.
const builder=await fs.readFile(path.join(root,'scripts/build_article_site.mjs'),'utf8');
const postprocessStart=builder.indexOf('const versionedDependencies=new Map();');
const postprocessEnd=builder.indexOf('\nawait versionBrowserOutput(outputDir);',postprocessStart);
assert.ok(postprocessStart>=0&&postprocessEnd>postprocessStart,'shared browser postprocessor is present');
const AsyncFunction=Object.getPrototypeOf(async function(){}).constructor;
const postprocess=new AsyncFunction('fs','path','outputDir','v10Output','revision',
  builder.slice(postprocessStart,postprocessEnd)+'\nawait versionBrowserOutput(outputDir);');
const temporaryOutput=await fs.mkdtemp(path.join(os.tmpdir(),'ai-race-evidence-'));
try{
  const copiedV10=path.join(temporaryOutput,'v10');
  const project='https://github.com/megamen32/ai-race';
  const buildRevision='1'.repeat(40),existingRevision='b'.repeat(40);
  const retainedLinks=[`${project}/blob/${existingRevision}/docs/frozen.md`,
    'https://github.com/another/project/blob/main/docs/model.md','../','data.json?lang=ru#series'];
  const extraHTML=retainedLinks.map(href=>`<a href="${href}">Link</a>`).join('')+
    `<a href="${project}/blob/main/docs/model.md?plain=1#details">Anchored evidence</a>`;
  const legacyHTML=`<a href="${project}/blob/main/article.md">Legacy source</a>`;
  await fs.mkdir(path.join(copiedV10,'coalition'),{recursive:true});
  await fs.mkdir(path.join(temporaryOutput,'lab'));
  await fs.writeFile(path.join(temporaryOutput,'index.html'),legacyHTML);
  await fs.writeFile(path.join(temporaryOutput,'lab','index.html'),legacyHTML);
  for(const page of ['index.html','coalition/index.html']){
    const source=await fs.readFile(path.join(root,'v10-site',page),'utf8');
    await fs.writeFile(path.join(copiedV10,page),source+extraHTML);
  }
  await postprocess(fs,path,temporaryOutput,copiedV10,buildRevision);
  for(const page of ['index.html','coalition/index.html']){
    const output=await fs.readFile(path.join(copiedV10,page),'utf8');
    assert.doesNotMatch(output,/https:\/\/github\.com\/megamen32\/ai-race\/(?:blob|tree)\/main\//,'copied v10 evidence cannot point at unmerged main');
    const source=await fs.readFile(path.join(root,'v10-site',page),'utf8');
    const evidence=[...source.matchAll(/https:\/\/github\.com\/megamen32\/ai-race\/(blob|tree)\/main\/[^"']+/g)];
    assert.ok(evidence.length>=3,'real v10 pages exercise file and directory evidence');
    for(const [url] of evidence)assert.ok(output.includes(url.replace('/main/','/'+buildRevision+'/')),'each actual v10 evidence link uses the build revision');
    assert.ok(output.includes(`${project}/blob/${buildRevision}/docs/model.md?plain=1#details`),'pinning preserves query and fragment');
    for(const href of retainedLinks.slice(0,3))assert.ok(output.includes(`href="${href}"`),'unrelated, explicit-revision, and navigation links stay unchanged');
    assert.ok(output.includes(`href="data.json?lang=ru&v=${buildRevision}#series"`),'existing local-asset versioning remains active');
  }
  assert.equal(await fs.readFile(path.join(temporaryOutput,'index.html'),'utf8'),legacyHTML,'legacy article evidence behavior stays unchanged');
  assert.equal(await fs.readFile(path.join(temporaryOutput,'lab','index.html'),'utf8'),legacyHTML,'legacy lab evidence behavior stays unchanged');
}finally{
  await fs.rm(temporaryOutput,{recursive:true,force:true});
}
console.log('Article contracts passed: coalition view data, published chapters, figure markers and revision-pinned evidence.');
