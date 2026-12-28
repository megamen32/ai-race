"""Known eight-year paths exercise the independent course/annual audit."""
import copy
import unittest

from audit_observables import validate_observables,summarize_observables
from audit_results import analyze_records


def example():
    initial=dict(course_id=0,start_year=0,end_year=4,years=4,initial=True,end_reason="oracle_change",
                 lag80_eligible=False,lag80_event=False,lag80_censored=False,lag80_years=0,
                 d4_eligible=True,d4_success=True,d4_censored=False)
    changed=dict(course_id=1,start_year=4,end_year=8,years=4,initial=False,end_reason="horizon",
                 lag80_eligible=True,lag80_event=True,lag80_censored=False,lag80_years=4,
                 d4_eligible=True,d4_success=True,d4_censored=False)
    metric=dict(lag80_events=1,lag80_censored=0,lag80_observed_years=4,lag80_event_years=4,
                d4_eligible=2,d4_success=2,d4_censored=0,episodes=None)
    metrics=[copy.deepcopy(metric) for _ in range(6)];metrics[0]["episodes"]=[initial,changed]
    actual=[.25,.5,.75,1,.25,.5,.75,.9]
    return dict(case_id="case",profile_id="D",split="final",seed=1,path=0,focal="USA",rule_ids=[563],years=8,
                gdp=[107.]*6,gdp_ratio=[1.07]*6,hit_year=[9]*6,race=[0.]*6,catastrophe=[0]*6,will=[sum(actual)/8]*6,
                course_metrics=metrics,annual_focal_gdp=[100.+i for i in range(8)],annual_actual=actual,
                annual_plan=[1.]*8,annual_readiness=list(actual),annual_r_by_level=[[i/10] for i in range(8)],
                path_accounting_w=sum(actual)/8)


class Observables(unittest.TestCase):
    def test_complete_reconstruction_and_public_summary(self):
        row=example()
        self.assertTrue(validate_observables(row,required=True)["annual_present"])
        result=analyze_records([row],receipt=dict(years=8,observables_schema="course-r-v1"))
        saved=result["summaries"][0]["observables"]
        self.assertEqual(saved["focal_course"]["lag80_completed_event_mean_years"],4)
        self.assertEqual(saved["focal_course"]["d4_pooled_success_fraction"],1)
        self.assertEqual(saved["annual_r_by_level_mean"],row["annual_r_by_level"])

    def test_old_schema_optional_new_marker_mandatory(self):
        row=example()
        for key in list(row):
            if key.startswith("annual_") or key=="course_metrics":row.pop(key)
        self.assertFalse(validate_observables(row)["present"])
        analyze_records([row])
        with self.assertRaises(ValueError):
            analyze_records([row],receipt=dict(years=8,observables_schema="course-r-v1"))

    def test_search_counters_do_not_invent_zero_traces(self):
        row=example();row["split"]="search"
        for key in list(row):
            if key.startswith("annual_"):row.pop(key)
        row["course_metrics"][0]["episodes"]=None
        validate_observables(row,required=True)
        summary=summarize_observables([row])
        self.assertEqual(summary["annual_trace_paths"],0)
        self.assertNotIn("annual_r_by_level_mean",summary)

    def test_right_censor_is_not_a_completed_event(self):
        row=example();row["annual_readiness"][-1]=.79
        for metric in row["course_metrics"]:
            metric.update(lag80_events=0,lag80_censored=1,lag80_event_years=0)
        row["course_metrics"][0]["episodes"][1].update(lag80_event=False,lag80_censored=True)
        validate_observables(row)
        summary=summarize_observables([row])
        self.assertIsNone(summary["focal_course"]["lag80_completed_event_mean_years"])
        self.assertEqual(summary["focal_lag80_censors_by_duration"],{"4":1})

    def test_malformed_observations_rejected(self):
        mutations=[lambda r:r["annual_actual"].__setitem__(0,0),
                   lambda r:r["annual_readiness"].__setitem__(4,.8),
                   lambda r:r["annual_focal_gdp"].__setitem__(-1,200),
                   lambda r:r["annual_r_by_level"].__setitem__(0,[1.5]),
                   lambda r:r["course_metrics"][0]["episodes"][1].__setitem__("start_year",5),
                   lambda r:r["course_metrics"][1].__setitem__("d4_eligible",1)]
        for mutate in mutations:
            row=example();mutate(row)
            with self.assertRaises(ValueError):validate_observables(row)

    def test_short_final_episode_is_outside_d4_denominator(self):
        row=example()
        for metric in row["course_metrics"]:
            metric.update(lag80_observed_years=3,lag80_event_years=3,d4_eligible=1,d4_success=1,d4_censored=1)
        first,last=row["course_metrics"][0]["episodes"]
        first.update(end_year=5,years=5)
        last.update(start_year=5,years=3,lag80_years=3,d4_eligible=False,d4_success=False,d4_censored=True)
        validate_observables(row)
        self.assertEqual(summarize_observables([row])["focal_course"]["d4_eligible"],1)

    def test_hegemon_requires_world_r_under_new_receipt(self):
        row=example();receipt=dict(years=8,observables_schema="course-r-v1",case={"world":"hegemon"})
        with self.assertRaises(ValueError):analyze_records([row],receipt=receipt)
        row["annual_world_r"]=[.2]*8
        analyze_records([row],receipt=receipt)


if __name__=="__main__":
    unittest.main()
