"""Rebuild the small, explicitly non-representative empirical evidence register.

This is a provenance register, not a country calibration. Missing yearly
baseline plans are not interpolated and no national W is estimated.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCES = {
    "us_vogtle": {
        "publisher": "U.S. Energy Information Administration",
        "title": "Plant Vogtle Unit 4 begins commercial operation",
        "published": "2024-05-01",
        "url": "https://www.eia.gov/todayinenergy/detail.php?id=61963",
        "facts": "Original commercial-operation targets: 2016 for unit 3, 2017 for unit 4; unit 3 entered commercial operation in July 2023; unit 4 in April 2024; unit 4 rated 1,114 MW.",
    },
    "us_watts_plan": {
        "publisher": "TVA Office of Inspector General / Oversight.gov",
        "title": "Watts Bar Nuclear Plant Unit 2 Project Set-Up and Management Issues Affected Cost and Schedule",
        "published": "2012-05-18",
        "url": "https://www.oversight.gov/reports/audit/watts-bar-nuclear-plant-unit-2-project-set-and-management-issues-affected-cost-and",
        "official_pdf_mirror": "https://www.tvaoig.gov/sites/default/files/reports/2026-02/2010-13088.pdf",
        "retrieval_note": "Search index returned the public audit summary; direct HTML open failed. Official PDF was opened successfully.",
        "facts": "Original completion target October 2012; 2012 revision September-December 2015.",
    },
    "us_watts_actual": {
        "publisher": "Tennessee Valley Authority",
        "title": "Watts Bar Unit 2 Timeline",
        "published": None,
        "url": "https://www.tva.com/newsroom/watts-bar-2-project/watts-bar-unit-2-timeline",
        "facts": "Commercial operation 19 October 2016. Revised April 2012 completion window September 2015-June 2016; planned output 1,150 MW.",
    },
    "us_watts_construction": {
        "publisher": "U.S. Energy Information Administration",
        "title": "First new U.S. nuclear reactor in almost two decades set to begin operating",
        "published": "2016",
        "url": "https://www.eia.gov/todayinenergy/detail.php?id=26652",
        "facts": "Construction was not completed until 2015; commercial operation is a later milestone.",
    },
    "us_jwst_plan": {
        "publisher": "U.S. Government Accountability Office",
        "title": "GAO-10-227SP: NASA, Assessments of Selected Large-Scale Projects",
        "published": "2010",
        "url": "https://www.gao.gov/assets/a300595.html",
        "facts": "FY2009 approved baseline launch readiness June 2014; NASA Goddard lead, Northrop Grumman major contractor.",
    },
    "us_jwst_replan": {
        "publisher": "U.S. Government Accountability Office",
        "title": "GAO-17-71: James Webb Space Telescope, Project Meeting Cost and Schedule Commitments",
        "published": "2016-12-07",
        "url": "https://www.gao.gov/products/gao-17-71",
        "facts": "The 2011 replan targeted October 2018. This is a revised, not original, baseline.",
    },
    "us_jwst_actual": {
        "publisher": "NASA",
        "title": "Webb: Launch",
        "published": None,
        "url": "https://science.nasa.gov/mission/webb/launch/",
        "facts": "Launch 25 December 2021.",
    },
    "us_sls_plan": {
        "publisher": "U.S. Government Accountability Office",
        "title": "GAO-14-631: Space Launch System, Resources Need to be Matched to Requirements",
        "published": "2014-07-23",
        "url": "https://www.gao.gov/products/gao-14-631",
        "facts": "December 2017 first-flight target was not supported by a 70% confidence business case; September 2014 baseline commitment moved first flight to November 2018.",
    },
    "us_sls_actual": {
        "publisher": "NASA",
        "title": "Artemis I press kit",
        "published": "2022",
        "url": "https://www.nasa.gov/artemis-i-press-kit/",
        "facts": "Launch 16 November 2022; splashdown 11 December 2022.",
    },
    "us_icesat_plan": {
        "publisher": "NASA",
        "title": "FY2014 Budget Estimates, ICESat-2 (ES-17/18)",
        "published": "2013",
        "url": "https://www.nasa.gov/wp-content/uploads/2018/02/750614main_NASA_FY_2014_Budget_Estimates-508.pdf",
        "facts": "Mission confirmation established launch readiness May 2017; launch schedule commitment May 2017.",
    },
    "us_icesat_actual": {
        "publisher": "NASA",
        "title": "ICESat-2",
        "published": None,
        "url": "https://science.nasa.gov/mission/icesat-2/",
        "facts": "Launch 15 September 2018.",
    },
    "us_mars_plan": {
        "publisher": "NASA",
        "title": "NASA Awards Launch Services Contract for Mars 2020 Rover Mission",
        "published": "2016-08-25",
        "url": "https://www.nasa.gov/news-release/nasa-awards-launch-services-contract-for-mars-2020-rover-mission/",
        "facts": "Contract announcement targeted launch in July 2020.",
    },
    "us_mars_actual": {
        "publisher": "NASA",
        "title": "NASA, ULA Launch Mars 2020 Perseverance Rover Mission to Red Planet",
        "published": "2020-07-30",
        "url": "https://www.nasa.gov/news-release/nasa-ula-launch-mars-2020-perseverance-rover-mission-to-red-planet/",
        "facts": "Launch 30 July 2020.",
    },
    "cn_power_plan": {
        "publisher": "National Energy Administration of China",
        "title": "Press conference on the Thirteenth Five-Year Electricity Plan",
        "published": "2016-11-07",
        "url": "https://www.nea.gov.cn/2016-11/07/c_135811109.htm",
        "facts": "Targets for 2020: nuclear 58 GW, wind at least 210 GW, solar at least 110 GW; these are total installed stocks.",
    },
    "cn_hydro_plan": {
        "publisher": "National Energy Administration of China",
        "title": "Thirteenth Five-Year Hydropower Plan (2016-2020), target table",
        "published": "2016-11-29",
        "url": "https://www.nea.gov.cn/135867663_14804701976251n.pdf",
        "facts": "2020 hydropower target 380 GW including 340 GW conventional and 40 GW pumped storage.",
    },
    "cn_power_actual": {
        "publisher": "National Energy Administration of China",
        "title": "National electricity industry statistics for 2020",
        "published": "2021-01-20",
        "url": "https://www.nea.gov.cn/2021-01/20/c_139683739.htm",
        "facts": "End-2020 installed capacity: nuclear 49.89 GW, wind 281.53 GW, solar 253.43 GW, hydropower 370.16 GW.",
    },
    "cn_transport_plan": {
        "publisher": "National Development and Reform Commission / State Council of China",
        "title": "Thirteenth Five-Year Modern Integrated Transport Plan, table 2",
        "published": "2017-05-09",
        "url": "https://www.ndrc.gov.cn/fggz/fzzlgh/gjjzxgh/201705/t20170509_1196743_ext.html",
        "facts": "2020 targets: railways 150,000 km, high-speed subset 30,000 km; both labelled anticipatory targets.",
    },
    "cn_transport_actual": {
        "publisher": "Ministry of Transport of China",
        "title": "Statistical Bulletin on the Development of the Transport Industry in 2020",
        "published": "2021-05-17",
        "url": "https://xxgk.mot.gov.cn/jigou/zhghs/202105/t20210517_3593412.html",
        "facts": "End-2020 railway length 146,000 km at the bulletin's precision; high-speed subset 38,000 km.",
    },
    "cn_beidou_plan": {
        "publisher": "State Council Information Office of China",
        "title": "China's BeiDou Navigation Satellite System (white paper)",
        "published": "2016-06-17",
        "url": "https://english.www.gov.cn/archive/white_paper/2016/06/17/content_281475373666770.htm",
        "facts": "Global services around 2020; plan mentioned deployment of 35 satellites.",
    },
    "cn_beidou_actual": {
        "publisher": "State Council Information Office of China",
        "title": "China's BeiDou in the New Era (white paper)",
        "published": "2022-11-04",
        "url": "https://www.ccdi.gov.cn/yaowenn/202211/t20221104_228724.html",
        "canonical_url": "https://www.gov.cn/zhengce/2022-11/04/content_5724523.htm",
        "retrieval_note": "Official full-text reprint of the State Council white paper. Canonical page was unavailable to direct open; official reprint and traditional-character government copy were retrieved by search.",
        "facts": "Global service opened July 2020; completed constellation described as 24 MEO + 3 GEO + 3 IGSO = 30 satellites. Do not equate this with the earlier 35-launch count.",
    },
    "cn_tiangong_plan": {
        "publisher": "China Manned Space Agency",
        "title": "China enters the space station era",
        "published": "2018-03-13",
        "url": "https://www.cmse.gov.cn/xwzx/yzjz/201803/t20180313_45102.html",
        "facts": "Assembly and operation of core module plus two laboratory modules planned around 2022.",
    },
    "cn_tiangong_actual": {
        "publisher": "China Manned Space Agency",
        "title": "Briefing on space applications and development, transcript",
        "published": "2023-08-19",
        "url": "https://www.cmse.gov.cn/xwzx/202308/t20230819_54187.html",
        "facts": "Agency reports completion of the space station by the end of 2022.",
    },
    "us_chips_registry": {
        "publisher": "U.S. Government Accountability Office",
        "title": "GAO-26-107882: Semiconductors, Information on Projects Funded to Strengthen U.S. Supply Chain",
        "published": "2025-12-11",
        "url": "https://www.gao.gov/products/gao-26-107882",
        "facts": "Registry source for candidate CHIPS projects; not an extracted physical-output time series.",
    },
    "us_btop_registry": {
        "publisher": "National Telecommunications and Information Administration",
        "title": "BTOP / SBI archived grant program",
        "published": None,
        "url": "https://www2.ntia.gov/",
        "facts": "Registry of infrastructure grants; candidate for extracting original award baselines and completion reports.",
    },
}


def record(ident, country, name, sector, cluster, plan_sources, actual_sources, **kw):
    return {
        "id": ident, "country": country, "program": name, "sector": sector,
        "correlation_cluster": cluster, "status": "verified_endpoint_only",
        "plan_sources": plan_sources, "actual_sources": actual_sources,
        "annual_plan": None, "annual_actual": None, "W": None,
        "W_identification": "missing_ex_ante_annual_physical_plan",
        "elite_loser_exposure": None,
        "elite_loser_evidence": "Not independently established; delay is not evidence of elite resistance.",
        "resource_control_mapping_status": "partial_organisations_only",
        **kw,
    }


records = [
    record("us_vogtle", "US", "Vogtle units 3 and 4", "energy", "us_new_nuclear",
           ["us_vogtle"], ["us_vogtle"], metric="new_reactors_in_commercial_operation",
           unit="reactors", target=2, actual_at_deadline=0, target_date="2017",
           target_date_precision="year", actual_completion="2024-04", actual_completed_units=2,
           plan_authority="Georgia Power and project co-owners",
           resource_controller="Georgia Power and three co-owning utilities",
           baseline_note="Unit 3 separately targeted 2016 and actually entered service July 2023. Unit 4 targeted 2017 and entered service April 2024. Source retrospectively describes the original plan; ex ante archived utility filing still needed.",
           original_plan_source_is_contemporaneous=False),
    record("us_watts_bar_2", "US", "Watts Bar unit 2 completion", "energy", "us_new_nuclear",
           ["us_watts_plan"], ["us_watts_actual", "us_watts_construction"], metric="reactor_construction_completion",
           unit="reactors", target=1, actual_at_deadline=0, target_date="2012-10",
           target_date_precision="month", actual_completion="2015",
           commercial_operation_date="2016-10-19",
           endpoint_comparability="construction completed in 2015; exact month not extracted; commercial-operation milestone separately recorded",
           plan_authority="TVA board", resource_controller="Tennessee Valley Authority",
           baseline_note="Use original October 2012 target, preserve revisions separately. EIA reports construction completion in 2015, TVA commercial operation in October 2016; no precise month-level same-milestone delay is computed.",
           original_plan_source_is_contemporaneous=False),
    record("us_jwst", "US", "James Webb Space Telescope", "space", "us_nasa_science",
           ["us_jwst_plan"], ["us_jwst_actual"], metric="launch_readiness_vs_launch",
           unit="missions", target=1, actual_at_deadline=0, target_date="2014-06",
           target_date_precision="month", actual_completion="2021-12-25",
           endpoint_comparability="launch readiness baseline compared with actual launch; not first science",
           plan_authority="NASA", resource_controller="NASA Goddard / Northrop Grumman contract chain",
           baseline_note="FY2009 approved baseline. The 2011 replan targeted October 2018 and must not overwrite it.",
           alternatives=[{"target_date":"2018-10", "source":"us_jwst_replan", "kind":"rebaseline"}],
           original_plan_source_is_contemporaneous=True),
    record("us_sls_artemis1", "US", "SLS first flight / Artemis I", "space", "us_nasa_exploration",
           ["us_sls_plan"], ["us_sls_actual"], metric="first_flight",
           unit="missions", target=1, actual_at_deadline=0, target_date="2018-11",
           target_date_precision="month", actual_completion="2022-11-16",
           plan_authority="NASA", resource_controller="NASA SLS / Orion / ground-system programme organisations",
           baseline_note="First formal 70%-confidence cost/schedule baseline, September 2014. Earlier December 2017 development-plan target is retained as a separate comparator.",
           alternatives=[{"target_date":"2017-12", "source":"us_sls_plan", "kind":"earlier_development_target"}],
           original_plan_source_is_contemporaneous=True),
    record("us_icesat2", "US", "ICESat-2", "space", "us_nasa_science",
           ["us_icesat_plan"], ["us_icesat_actual"], metric="launch_readiness_vs_launch",
           unit="missions", target=1, actual_at_deadline=0, target_date="2017-05",
           target_date_precision="month", actual_completion="2018-09-15",
           endpoint_comparability="launch readiness baseline compared with launch, not full science operations",
           plan_authority="NASA", resource_controller="NASA ICESat-2 programme",
           baseline_note="Mission-confirmation baseline, not the earlier pre-confirmation tentative 2015 date.",
           original_plan_source_is_contemporaneous=True),
    record("us_mars2020", "US", "Mars 2020 launch", "space", "us_nasa_science",
           ["us_mars_plan"], ["us_mars_actual"], metric="launch",
           unit="missions", target=1, actual_at_deadline=1, target_date="2020-07",
           target_date_precision="month", actual_completion="2020-07-30",
           plan_authority="NASA", resource_controller="NASA / United Launch Services launch contract",
           baseline_note="This verifies the launch milestone only; it does not assert on-time performance of all scientific objectives.",
           original_plan_source_is_contemporaneous=True),
]
for ident, name, target, actual, source in [
    ("cn_nuclear_2020", "Nuclear capacity, 13th Five-Year Plan", 58, 49.89, "cn_power_plan"),
    ("cn_wind_2020", "Wind capacity, 13th Five-Year Plan", 210, 281.53, "cn_power_plan"),
    ("cn_solar_2020", "Solar capacity, 13th Five-Year Plan", 110, 253.43, "cn_power_plan"),
    ("cn_hydro_2020", "Hydropower capacity including pumped storage, 13th Five-Year Plan", 380, 370.16, "cn_hydro_plan"),
]:
    records.append(record(ident,"CN",name,"energy","cn_energy_fyp13",
                          [source],["cn_power_actual"],metric="total_installed_capacity",
                          unit="GW",target=target,actual_at_deadline=actual,target_date="2020-12-31",
                          target_date_precision="year",plan_authority="NEA / NDRC",
                          resource_controller=None,resource_control_mapping_status="not_coded",
                          baseline_note="Total stock includes pre-programme installed capacity. Endpoint ratio cannot measure implementation of only the new additions. Other energy targets share the same planning environment.",
                          original_plan_source_is_contemporaneous=True))
for ident, name, target, actual, subset in [
    ("cn_rail_2020", "Rail network length, 13th Five-Year Plan",150000,146000,False),
    ("cn_hsr_2020", "High-speed rail subset, 13th Five-Year Plan",30000,38000,True),
]:
    records.append(record(ident,"CN",name,"infrastructure","cn_transport_fyp13",
                          ["cn_transport_plan"],["cn_transport_actual"],metric="operating_route_length",
                          unit="km",target=target,actual_at_deadline=actual,target_date="2020-12-31",
                          target_date_precision="year",plan_authority="State Council / NDRC",
                          resource_controller=None,resource_control_mapping_status="not_coded",
                          baseline_note="Actual values retain the rounded precision of the Ministry bulletin; high-speed routes are part of total rail and must not count as an independent programme.",
                          is_subset=subset,original_plan_source_is_contemporaneous=True))
records.extend([
    record("cn_beidou3", "CN", "BeiDou global service", "space", "cn_beidou",
           ["cn_beidou_plan"], ["cn_beidou_actual"], metric="global_navigation_service_open",
           unit="systems", target=1,actual_at_deadline=1,target_date="2020",
           target_date_precision="around_year",actual_completion="2020-07",
           plan_authority="BeiDou programme / State Council",resource_controller=None,
           resource_control_mapping_status="not_coded",
           baseline_note="Only global-service milestone is comparable. Earlier 35-satellite deployment figure and later 30-satellite operational constellation are different scopes; no 30/35 score is computed.",
           original_plan_source_is_contemporaneous=True),
    record("cn_tiangong", "CN", "Tiangong core plus two laboratory modules", "space", "cn_manned_space",
           ["cn_tiangong_plan"], ["cn_tiangong_actual"], metric="initial_station_assembled",
           unit="stations",target=1,actual_at_deadline=1,target_date="2022",
           target_date_precision="around_year",actual_completion="2022",
           plan_authority="China Manned Space Agency",resource_controller=None,
           resource_control_mapping_status="not_coded",
           baseline_note="Around 2022 is an approximate commitment. The record establishes completion within that year, not an exact delay or uninterrupted operation.",
           original_plan_source_is_contemporaneous=True),
])
for row in records:
    row["endpoint_score"] = min(row["actual_at_deadline"], row["target"]) / row["target"]
    row["endpoint_score_is_W"] = False
    row["retrieved_on"] = "2026-12-12"

# These are candidate sampling units, not extra verified observations.
pool = []
for row in records:
    if row["id"] == "cn_hsr_2020":
        continue  # nested outcome, not a second candidate programme
    pool.append({"country":row["country"],"id":row["id"],"program":row["program"],
                 "status":"verified_endpoint_only", "sector":row["sector"],
                 "next_evidence":"Ex ante annual physical plan, annual operating actuals, independent control/loss coding"})
unmeasured = {
    "US": [
        ("us_vc_summer","V.C. Summer units 2/3","energy"),
        ("us_commercial_crew","Commercial Crew (SpaceX and Boeing as nested contracts)","space"),
        ("us_jpss1","JPSS-1","space"),
        ("us_landsat9","Landsat 9","space"),
        ("us_europa_clipper","Europa Clipper","space"),
        ("us_psyche","Psyche","space"),
        ("us_california_hsr","California high-speed rail (subnational programme)","infrastructure"),
        ("us_nevi","NEVI public charging programme","infrastructure"),
        ("us_bead","BEAD broadband programme","infrastructure"),
        ("us_btop","BTOP infrastructure grants","infrastructure"),
        ("us_chips_tsmc","CHIPS-funded TSMC Arizona projects","chips"),
        ("us_chips_intel","CHIPS-funded Intel projects","chips"),
    ],
    "CN": [
        ("cn_uhv","13th Five-Year cross-region transmission","energy"),
        ("cn_biomass","13th Five-Year biomass power programme","energy"),
        ("cn_broadband","Broadband China strategy","infrastructure"),
        ("cn_airports","13th Five-Year civil transport airports","infrastructure"),
        ("cn_expressways","13th Five-Year expressway network","infrastructure"),
        ("cn_c919","C919 commercial aircraft programme","infrastructure"),
        ("cn_change5","Chang'e-5 lunar sample-return programme","space"),
        ("cn_baihetan","Baihetan hydropower project (nested energy case)","energy"),
        ("cn_coal_reduction","2016-2020 coal production-capacity reduction","energy"),
        ("cn_steel_reduction","2016-2020 steel production-capacity reduction","infrastructure"),
        ("cn_ic_fund","National integrated-circuit industry investment programme","chips"),
    ],
}
for country, rows in unmeasured.items():
    for ident,name,sector in rows:
        pool.append({"country":country,"id":ident,"program":name,"status":"candidate_not_measured",
                     "sector":sector,"next_evidence":"Archive original quantitative baseline and verify metric scope before extracting any result"})

assert len([r for r in pool if r["country"] == "US"]) == 18
assert len([r for r in pool if r["country"] == "CN"]) == 18
assert len(records) == 14
assert all(r["W"] is None and not r["endpoint_score_is_W"] for r in records)
assert all(0 <= r["endpoint_score"] <= 1 for r in records)
assert len({r["id"] for r in records}) == len(records)
for row in records:
    assert set(row["plan_sources"] + row["actual_sources"]) <= set(SOURCES)

manifest = {
    "schema_version":"1.0", "retrieved_on":"2026-12-12",
    "purpose":"Source-backed feasibility audit; not country W calibration",
    "sampling":"Purposive examples; no representative or random-sample claim",
    "country_W": {"US":None,"CN":None},
    "eligible_for_v10_parameter_calibration":False,
    "sources":SOURCES,"observations":records,
}
(HERE / "evidence.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n")
with (HERE / "candidate_programmes.csv").open("w",newline="") as handle:
    writer=csv.DictWriter(handle,fieldnames=list(pool[0]))
    writer.writeheader(); writer.writerows(pool)
with (HERE / "verified_endpoints.csv").open("w",newline="") as handle:
    fields=["id","country","program","unit","target","actual_at_deadline","target_date","endpoint_score","W"]
    writer=csv.DictWriter(handle,fieldnames=fields,extrasaction="ignore")
    writer.writeheader(); writer.writerows(records)
print(json.dumps({"verified_observations":len(records),"candidate_programmes":len(pool),"complete_annual_W_series":0}))
