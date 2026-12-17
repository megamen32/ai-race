"""Independent deterministic Decimal reference; no native imports."""
from decimal import Decimal,localcontext
import json,random
def generate():
    rng=random.Random(20261217);cases=[]
    with localcontext() as ctx:
        ctx.prec=120
        for i in range(96):
            n=4 if i%2==0 else 20
            raw=[Decimal.from_float(rng.uniform(.5,1))*(Decimal(2)**rng.randrange(-6000,1)) for _ in range(n)]
            raw[i%n]=Decimal.from_float(rng.uniform(.5,1))
            total=sum(raw);controls=[]
            for x in raw:
                x/=total
                e=int((x.ln()/Decimal(2).ln()).to_integral_value(rounding='ROUND_FLOOR'))+1
                m=float(x/(Decimal(2)**e))
                if m==1:m=.5;e+=1
                controls.append(dict(Mantissa=m,Exponent=e))
            controls.append(dict(Mantissa=0.,Exponent=0))
            values=[Decimal.from_float(c['Mantissa'])*(Decimal(2)**c['Exponent']) for c in controls]
            returns=[rng.uniform(-15000,15000) for _ in range(n)]+[0.]
            rate=[0.,.05,.3,.7][i%4]
            scores=[Decimal.from_float(rate)*Decimal.from_float(r) for r in returns]
            shift=max(score for score,c in zip(scores,values) if c)
            products=[c*(score-shift).exp() if c else Decimal(0) for c,score in zip(values,scores)]
            denominator=sum(products);mass=sum(values)
            expected=[str(mass*w/denominator) for w in products]
            cases.append(dict(ID=i,Controls=controls,Returns=returns,Rate=rate,Expected=expected))
    return dict(schema='ai-race-v11/decimal-selection-audit/1',seed=20261217,
        decimal_precision=120,relative_tolerance=2e-11,case_count=96,cases=cases)
if __name__=='__main__':print(json.dumps(generate(),separators=(',',':')))
