#!/usr/bin/env python3
"""Freeze inherited physical arrays separately from v11 rules and world priors."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def freeze(destination: Path, years: int=512) -> dict:
    from solvers.fast_country import CountryEvaluator
    ref=CountryEvaluator('v7',n=3,paths=1,years=years,workers=1,nominal=True,analytic=False)
    initial=dict(Stocks=[[float(row[2]),float(row[3]),float(row[4]),0.,1.,0.,0.]
                         for row in ref.country],Previous=[0,0,0])
    model=dict(N=3,Constants=ref.constants.tolist(),Country=ref.country.tolist(),
               Supply=ref.supply.tolist(),Growth=ref.growth.tolist(),
               GridCap=ref.gridcap.tolist(),Targets=ref.targets.tolist(),Discount=.97)
    raw=(json.dumps(dict(initial=initial,model=model),sort_keys=True,
                    ensure_ascii=True,separators=(',',':'),allow_nan=False)+'\n').encode()
    if destination.exists() and destination.read_bytes()!=raw:
        raise ValueError('existing frozen economic input differs; do not overwrite it')
    destination.parent.mkdir(parents=True,exist_ok=True)
    destination.write_bytes(raw)
    source_paths=['versions/v7/economy.py','solvers/fast_country.py',
                  'solvers/project_kernel.cpp','versions/v10_width/kernel.cpp',
                  'scripts/freeze_v11_economy.py']
    receipt=dict(schema='ai-race-v11-economic-freeze/1',
                 sha256=hashlib.sha256(raw).hexdigest(),years=years,
                 countries=['USA','CHN','RUS'],units='billion constant-2025 USD',
                 source_base_commit='6a8aa806a65a845f6b558f871a5f7991b0c99012',
                 source_sha256={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in source_paths},
                 nominal_prices=True,symmetric_countries=False,
                 initial_political_control=dict(leader_share=.25,residual_share=0.,
                     remaining='equal split across n-1 holders; inherited width4 equal reference'),
                 initial_direction_mix=[1/3]*3,
                 financing=dict(loan_request=1.,external_credit_share=0.,
                     source='v10_width/kernel.cpp: fixed domestic financing pol[j*8+4]=1'),
                 physical_configuration=ref.config)
    destination.with_suffix('.receipt.json').write_text(json.dumps(receipt,sort_keys=True,indent=2)+'\n')
    return receipt


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=ROOT/'versions/v11/inputs/economic-input.json')
    parser.add_argument('--years',type=int,default=512)
    a=parser.parse_args()
    if a.years<512:parser.error('preserve at least512 physical years for continuation audits')
    receipt=freeze(a.out,a.years)
    print(json.dumps({k:receipt[k] for k in ('schema','sha256','years','countries')}))


if __name__=='__main__':main()
