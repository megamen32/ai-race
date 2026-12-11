#!/usr/bin/env python3
"""Separate sensitivity: observed gross capital formation, not extra spending.
Use 2025 rounded estimates (US IMF ~21.6%, China IMF Article IV 38.8%,
Russia WDI 25.89%). Fixed for entire simulation as an explicit counterfactual.
Subtract strategic fund from total investment envelope, avoiding double counting.
"""
import country_model as m
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import itertools, json
rates=[.216,.388,.2589]
out=m.ROOT/"results"/"observed_investment";out.mkdir(parents=True,exist_ok=True)
jobs=[];labels=[]
for n in (2,3):
    for observed in (False,True):
        for fund in (.005,.02,.05):
            c=dict(fund=fund,ordinary=tuple(x-fund for x in rates[:n]) if observed else .20)
            for name,p in [("distributed",m.fixed(0,0)),("central",m.fixed(2,2)),("hybrid",m.fixed(1,2)),("hybrid_credit",m.fixed(1,2,1.))]:
                jobs.append(([p]*n,c,1024,11017,60,False))
                labels.append(dict(n=n,observed_rate=observed,fund=fund,policy=name))
with ProcessPoolExecutor(max_workers=2) as pool:
    rows=[]
    for label,r in zip(labels,pool.map(m.task,jobs,chunksize=1)):
        rows.append(dict(**label,result=r))
        m.atomic(out/"controls.json",rows)
print(json.dumps(dict(completed=len(rows),paths=1024,years=60,observed_gcf=rates,source=["https://app.indexbox.io/indicators/economy/national-accounts/investment/","https://www.elibrary.imf.org/view/journals/002/2026/044/article-A001-en.xml","https://data.worldbank.org/indicator/NE.GDI.TOTL.ZS"])),flush=True)
