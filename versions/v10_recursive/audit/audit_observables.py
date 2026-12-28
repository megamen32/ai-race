"""Independent annual/course-observable checks and descriptive aggregation.

No simulation import. No confidence interval treats episodes within one path
as independent. Missing old-schema data and absent search traces are not zeros.
"""
from __future__ import annotations

import math
from collections import Counter

SCHEMA="course-r-v1"
COUNTRIES=("USA","CHN","DEU","JPN","IND","RUS")
ANNUAL=("annual_focal_gdp","annual_actual","annual_plan","annual_readiness","annual_r_by_level")
COUNTS=("lag80_events","lag80_censored","lag80_observed_years","lag80_event_years",
        "d4_eligible","d4_success","d4_censored")


def focal_index(row,country_order):
    focal=row["focal"]
    return focal if type(focal) is int and 0<=focal<len(country_order) else list(country_order).index(focal)


def integer(value,name,minimum=0):
    if type(value) is not int or value<minimum:
        raise ValueError(f"{name}: integer >= {minimum} required")
    return value


def vector(value,name,size,unit=False):
    if not isinstance(value,list) or len(value)!=size:
        raise ValueError(f"{name}: expected {size} annual values")
    if any(type(x) not in (int,float) or not math.isfinite(x) or x<(-1e-12 if unit else 0) or (unit and x>1+1e-12) for x in value):
        raise ValueError(f"{name}: invalid annual value")


def close(a,b,name):
    if not math.isclose(a,b,rel_tol=1e-11,abs_tol=1e-10):
        raise ValueError(f"{name}: saved aggregate differs from annual observations")


def validate_observables(row,*,country_order=COUNTRIES,years=None,required=False):
    present="course_metrics" in row or any(key in row for key in (*ANNUAL,"annual_world_r"))
    if not present:
        if required:
            raise ValueError("course-r-v1 receipt requires course_metrics and split-appropriate annual observations")
        return {"present":False,"annual_present":False}
    horizon=integer(row.get("years",years),"observable years",1)
    focal=focal_index(row,country_order)
    metrics=row.get("course_metrics")
    if not isinstance(metrics,list) or len(metrics)!=len(country_order):
        raise ValueError("course_metrics must have one entry per explicit country")
    for metric in metrics:
        if not isinstance(metric,dict) or any(key not in metric for key in COUNTS):
            raise ValueError("course_metrics missing explicit event/denominator counters")
        for key in COUNTS:
            integer(metric[key],key)
        events,censors=metric["lag80_events"],metric["lag80_censored"]
        eligible,success,short=metric["d4_eligible"],metric["d4_success"],metric["d4_censored"]
        if success>eligible or eligible+short!=events+censors+1 or 4*eligible+short>horizon:
            raise ValueError("inconsistent D4 and course-episode denominators")
        if metric["lag80_event_years"]<events or (events==0 and metric["lag80_event_years"]!=0):
            raise ValueError("inconsistent completed Lag80 event durations")
        if not metric["lag80_event_years"]+censors<=metric["lag80_observed_years"]<=horizon-1:
            raise ValueError("inconsistent Lag80 event/censor exposure")
    # Oracle course boundaries are common to all countries; readiness differs.
    if len({(m["d4_eligible"],m["d4_censored"]) for m in metrics})!=1:
        raise ValueError("countries disagree on the common oracle episode boundaries")
    store_annual=row["split"] not in ("search","validation")
    for j,metric in enumerate(metrics):
        episodes=metric.get("episodes")
        if (j!=focal or not store_annual) and episodes not in (None,[]):
            raise ValueError("detailed course episodes belong only to the focal non-search trace")
    if not store_annual:
        if any(key in row for key in (*ANNUAL,"annual_world_r")):
            raise ValueError("search/validation must omit annual trace arrays under course-r-v1")
        return {"present":True,"annual_present":False,"schema":SCHEMA}
    if any(key not in row for key in ANNUAL):
        raise ValueError("non-search course-r-v1 record missing annual focal observations")
    for key in ANNUAL[:-1]:
        vector(row[key],key,horizon,unit=key=="annual_readiness")
    depth=len(row["rule_ids"])
    if not isinstance(row["annual_r_by_level"],list) or len(row["annual_r_by_level"])!=horizon:
        raise ValueError("annual_r_by_level must contain every simulated year")
    for values in row["annual_r_by_level"]:
        vector(values,"R by physical level",depth,unit=True)
    if "annual_world_r" in row:
        vector(row["annual_world_r"],"annual_world_r",horizon,unit=True)
    close(row["annual_focal_gdp"][-1],row["gdp"][focal],"final focal GDP")
    denominator=math.fsum(row["annual_plan"])
    numerator=math.fsum(min(a,p) for a,p in zip(row["annual_actual"],row["annual_plan"]))
    expected_w=numerator/denominator if denominator else 0.
    close(expected_w,row["will"][focal],"physical W")
    if "path_accounting_w" in row:
        close(expected_w,row["path_accounting_w"],"path-accounting W")
    metric=metrics[focal];episodes=metric.get("episodes")
    if not isinstance(episodes,list) or len(episodes)!=metric["d4_eligible"]+metric["d4_censored"]:
        raise ValueError("focal course episode history is incomplete")
    computed={key:0 for key in COUNTS};end=0;last_id=-1
    for index,episode in enumerate(episodes):
        start=integer(episode.get("start_year"),"episode start")
        next_end=integer(episode.get("end_year"),"episode end",1)
        duration=integer(episode.get("years"),"episode years",1)
        course_id=integer(episode.get("course_id"),"course id")
        if start!=end or next_end-start!=duration or next_end>horizon or course_id<=last_id:
            raise ValueError("course episodes do not form the chronological horizon")
        end=next_end;last_id=course_id;initial=index==0
        for key in ("initial","lag80_eligible","lag80_event","lag80_censored","d4_eligible","d4_success","d4_censored"):
            if type(episode.get(key)) is not bool:
                raise ValueError(f"episode {key} must be Boolean")
        if episode["initial"]!=initial or episode["lag80_eligible"]==initial or (initial and course_id!=0):
            raise ValueError("initial course was counted as a reorientation")
        expected_reason="horizon" if index==len(episodes)-1 else "oracle_change"
        if episode.get("end_reason")!=expected_reason:
            raise ValueError("episode end/censor reason disagrees with chronology")
        first=next((k+1 for k,x in enumerate(row["annual_readiness"][start:end]) if x>=.8),None)
        event=not initial and first is not None
        censored=not initial and not event
        lag=first if event else (duration if censored else 0)
        integer(episode.get("lag80_years"),"Lag80 elapsed years")
        if (episode["lag80_event"],episode["lag80_censored"],episode["lag80_years"])!=(event,censored,lag):
            raise ValueError("Lag80 event or censor differs from observed readiness")
        eligible=duration>=4
        # Actual is productive project funding times positive realized delivery.
        success=eligible and all(x>0 for x in row["annual_actual"][start:start+4])
        if (episode["d4_eligible"],episode["d4_success"],episode["d4_censored"])!=(eligible,success,not eligible):
            raise ValueError("D4 disagrees with first-four-year funded delivery or censoring")
        computed["lag80_events"]+=event;computed["lag80_censored"]+=censored
        computed["lag80_observed_years"]+=lag
        computed["lag80_event_years"]+=lag if event else 0
        computed["d4_eligible"]+=eligible;computed["d4_success"]+=success;computed["d4_censored"]+=not eligible
    if end!=horizon or any(computed[key]!=metric[key] for key in COUNTS):
        raise ValueError("course counters disagree with complete focal episode history")
    # The initial GDP is reconstructible from the final normalized outcome.
    # A boundary within floating-point tolerance is reported, not invented.
    boundary=False
    if row["gdp_ratio"][focal]>0:
        peak=row["gdp"][focal]/row["gdp_ratio"][focal];cat=False
        for value in row["annual_focal_gdp"]:
            threshold=.8*peak
            boundary|=math.isclose(value,threshold,rel_tol=1e-11,abs_tol=1e-10)
            cat|=value<threshold;peak=max(peak,value)
        if not boundary and int(cat)!=row["catastrophe"][focal]:
            raise ValueError("catastrophe indicator disagrees with annual realized GDP")
    return {"present":True,"annual_present":True,"schema":SCHEMA,"catastrophe_boundary_ambiguous":boundary}


def summarize_observables(rows,*,country_order=COUNTRIES):
    if not any("course_metrics" in r for r in rows):
        return None
    if not all("course_metrics" in r for r in rows):
        raise ValueError("one candidate sample mixes absent and present observables")
    focal=focal_index(rows[0],country_order)
    result=dict(schema=SCHEMA,paths=len(rows),focal=country_order[focal],countries=[],
        interval_status="not computed; any future intervals must resample complete paths, not correlated episodes",
        lag80_scope="initial course excluded; next oracle change and horizon right-censor; completed-event mean is conditional on observed events",
        d4_scope="stable episodes length>=4; all first four years have positive funded delivery; initial course may count; shorter episodes censored")
    for index,country in enumerate(country_order):
        metrics=[r["course_metrics"][index] for r in rows]
        item=dict(country=country,**{key:sum(m[key] for m in metrics) for key in COUNTS})
        eligible=item["lag80_events"]+item["lag80_censored"]
        item["lag80_eligible_episodes"]=eligible
        item["lag80_observed_event_fraction"]=item["lag80_events"]/eligible if eligible else None
        item["lag80_completed_event_mean_years"]=item["lag80_event_years"]/item["lag80_events"] if item["lag80_events"] else None
        item["d4_pooled_success_fraction"]=item["d4_success"]/item["d4_eligible"] if item["d4_eligible"] else None
        path_values=[m["d4_success"]/m["d4_eligible"] for m in metrics if m["d4_eligible"]]
        item["d4_path_mean_success_fraction"]=math.fsum(path_values)/len(path_values) if path_values else None
        item["d4_paths_with_eligible_episodes"]=len(path_values)
        result["countries"].append(item)
    result["focal_course"]=result["countries"][focal]
    traces=[r for r in rows if all(key in r for key in ANNUAL)]
    result["annual_trace_paths"]=len(traces)
    if traces:
        if len(traces)!=len(rows):
            raise ValueError("one candidate sample has inconsistent annual trace presence")
        horizons={len(r["annual_plan"]) for r in traces};depths={len(r["rule_ids"]) for r in traces}
        if len(horizons)!=1 or len(depths)!=1:
            raise ValueError("one candidate sample mixes horizons or physical depths")
        horizon=horizons.pop();depth=depths.pop();count=len(traces)
        for key in ANNUAL[:-1]:
            result[key+"_mean"]=[math.fsum(r[key][year] for r in traces)/count for year in range(horizon)]
        result["annual_r_by_level_mean"]=[[math.fsum(r["annual_r_by_level"][year][level] for r in traces)/count for level in range(depth)] for year in range(horizon)]
        world=[r for r in traces if "annual_world_r" in r]
        if world:
            if len(world)!=count:
                raise ValueError("one candidate sample mixes world-R trace presence")
            result["annual_world_r_mean"]=[math.fsum(r["annual_world_r"][year] for r in traces)/count for year in range(horizon)]
        events,censors=Counter(),Counter()
        for r in traces:
            for episode in r["course_metrics"][focal]["episodes"]:
                if episode["lag80_event"]:events[episode["lag80_years"]]+=1
                if episode["lag80_censored"]:censors[episode["lag80_years"]]+=1
        result["focal_lag80_events_by_duration"]={str(k):v for k,v in sorted(events.items())}
        result["focal_lag80_censors_by_duration"]={str(k):v for k,v in sorted(censors.items())}
    return result
