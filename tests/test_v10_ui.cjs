/* Data-contract arithmetic only. All fixtures below are synthetic. */
const assert = require('node:assert/strict');
const path = require('node:path');
const v = require(path.join(__dirname, '../v10-site/app.js'));
const r = {regimes:{D:{mean_gdp:100},T:{mean_gdp:101},H:{mean_gdp:102}},
  H_minus:{D:{lower:1,upper:3,estimate:2},T:{lower:.1,upper:2,estimate:1}}};
assert.equal(v.leader(r,'gdp'),'H');
assert.equal(v.confirmed(r),true);
r.H_minus.T.lower=0;
assert.equal(v.confirmed(r),false);
assert.equal(v.confirmed(r,true),false);
assert.equal(v.hybridVerdict(r),'Превосходство H не подтверждено');
r.H_minus.T.upper=-.1;r.H_minus.T.lower=-1;
assert.equal(v.hybridVerdict(r),'H уступает хотя бы одному полюсу');
assert.match(v.ruleKind({decision:'leader',te:4,qr:.51,a:0}),/^Единоличное решение/);
assert.doesNotMatch(v.ruleKind({decision:'leader',te:4,qr:.51,a:0}),/Временное/);
assert.equal(v.score({catastrophe:{estimate:.1}},'catastrophe'),-.1);
assert.equal(v.score({},'gdp'),null);
console.log('PASS: UI winner, interval, risk direction and H interpretation contracts');
