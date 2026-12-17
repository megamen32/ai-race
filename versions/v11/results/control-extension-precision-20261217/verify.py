"""Read-only numerical reference and preserved-result verification."""
from pathlib import Path
from decimal import Decimal,localcontext
import gzip,hashlib,json
from generate_reference import generate
BASE=Path(__file__).resolve().parent
def read(name):
    p=BASE/name;raw=p.read_bytes()
    return json.loads(gzip.decompress(raw) if p.suffix=='.gz' else raw)
def verify():
    manifest=read('manifest.json')
    for item in manifest['files']:
        if hashlib.sha256((BASE/item['path']).read_bytes()).hexdigest()!=item['sha256']:
            raise ValueError('Changed evidence: '+item['path'])
    fixture=read('fixture.json.gz')
    if fixture!=generate():raise ValueError('Reference differs from independent regeneration')
    actual=read('actual.json.gz')
    if len(actual)!=96 or len(fixture['cases'])!=96:raise ValueError('Changed configuration denominator')
    worst=0.;owners=0
    with localcontext() as ctx:
        ctx.prec=120
        for want,got in zip(fixture['cases'],actual):
            if want['ID']!=got['ID'] or got['Error']:raise ValueError('Changed or failed input case')
            if len(want['Expected'])!=len(got['Values']):raise ValueError('Lost owner')
            for expected,value in zip(want['Expected'],got['Values']):
                exact=Decimal(expected)
                estimate=Decimal.from_float(value['Mantissa'])*(Decimal(2)**value['Exponent'])
                if exact:
                    error=float(abs(estimate/exact-1));worst=max(worst,error);owners+=1
                    if error>fixture['relative_tolerance']:raise ValueError('Control precision failed')
                elif estimate:raise ValueError('Structural zero changed')
            if got['MaxRelativeAllocationError']>1e-12 or got['MaxStockResidual']>1e-10:
                raise ValueError('Resource conservation failed')
    if owners!=1152:raise ValueError('Positive owner denominator changed')
    return dict(passed=True,cases=96,positive_owner_values=owners,
        maximum_relative_error=worst,scientific_valid=False)
if __name__=='__main__':print(json.dumps(verify(),indent=2))
