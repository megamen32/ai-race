"""Independent runner artifact checks. Uses only synthetic temporary files.

No physical engine, process, server or model simulation is launched.
"""
import copy
import gzip
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT / "scripts"))
import run_study as runner


def fake_row(profile,path,case="fixture",split="f1"):
    gdp=[100.+path]*6
    return dict(years=60,case_id=case,profile_id=profile["id"],split=split,seed=919,
                path=path,focal="USA",rule_ids=profile["rule_ids"],gdp=gdp,
                gdp_ratio=[x/100 for x in gdp],hit_year=[61]*6,race=[0.]*6,
                catastrophe=[0]*6,will=[.5]*6,world_gdp=sum(gdp)+10,
                gdp_all=gdp+[10.],hit_year_all=[61]*7,race_all=[0.]*7,
                path_accounting_w=.5,naive_product=.5,level_w=[.5],
                max_mass_error=0.,max_ledger_error=0.,max_chip_excess=0.,
                trade_net=0.,world_transfer_net=0.,trade_count=0,elapsed_ms=0.)


class RunnerIntegrity(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.epoch=Path(self.tmp.name)
        self.study=runner.Study.__new__(runner.Study)
        self.study.root=ROOT
        self.study.epoch=self.epoch
        self.study.epoch_id="synthetic-test-epoch"
        self.study.new_jobs=0
        self.study.args=SimpleNamespace(years=60,workers=1,max_new_jobs=0,
                                       data=self.epoch/"input.json",physical=self.epoch/"physical.json",
                                       binary=self.epoch/"not-a-model",bootstrap_repetitions=200,
                                       job_timeout_seconds=0)
        self.study.pins=dict(input_sha256="input-fixture",physical_sha256="physical-fixture")
        self.study.journal=lambda *args,**kwargs:None
        self.study.assert_sources_unchanged=lambda:None
        self.study.planned_comparisons=8
        self.study.catalog=runner.read_json(ROOT/"inputs/rules.json")
        self.case=runner.default_case(id="fixture")
        self.profiles=[runner.profile([563])]
        self.semantic=dict(stage="f1",case=self.case,profiles=self.profiles,paths=2,
                           years=60,split="f1",seed=919,workers=1,
                           execution_epoch=self.study.epoch_id,context={})
        self.ident=f"f1-fixture-{runner.fingerprint(self.semantic)[:20]}"
        self.directory=self.epoch/"jobs"/self.ident
        self.directory.mkdir(parents=True)
        self.spec=dict(case=self.case,profiles=self.profiles,paths=2,years=60,seed=919,
                       split="f1",workers=1,data="fixture",physical="fixture",
                       output=str(self.directory/"raw.attempt1.ndjson"))
        runner.atomic(self.directory/"job.attempt1.json",self.spec)
        self.receipt=dict(id=self.ident,status="prepared",attempt=1,semantic=self.semantic,
                          pid=2147483647,job_sha256=runner.sha(self.directory/"job.attempt1.json"))

    def write_engine_artifact(self):
        raw=Path(self.spec["output"])
        rows=[fake_row(self.profiles[0],i) for i in range(2)]
        raw.write_text("".join(json.dumps(x)+"\n" for x in rows))
        er={k:copy.deepcopy(self.spec[k]) for k in ("case","profiles","paths","years","seed","split","workers")}
        er.update(records=2,seconds=.1,input_sha256="input-fixture",physical_sha256="physical-fixture",output_sha256=runner.sha(raw))
        runner.atomic(Path(str(raw)+".receipt.json"),er)
        return rows,er

    def test_finalize_and_gzip_only_recovery(self):
        expected,_=self.write_engine_artifact()
        rows,receipt=self.study.finalize_job(self.directory,self.receipt,self.spec)
        self.assertEqual(rows,expected)
        self.assertFalse(Path(self.spec["output"]).exists())
        rows,recovered=self.study.finalize_job(self.directory,receipt,self.spec,recovered=True)
        self.assertEqual(rows,expected)
        self.assertTrue(recovered["recovered_without_engine_rerun"])

    def test_complete_engine_artifact_recovered_without_process(self):
        self.write_engine_artifact()
        self.receipt["status"]="running"
        runner.atomic(self.directory/"receipt.json",self.receipt)
        with patch.object(runner.subprocess,"Popen",side_effect=AssertionError("no process allowed")):
            rows,receipt=self.study.run_job("f1",self.case,self.profiles,2,"f1",919,label="fixture")
        self.assertEqual(len(rows),2)
        self.assertTrue(receipt["recovered_without_engine_rerun"])

    def test_corrupted_gzip_cannot_be_sealed(self):
        self.write_engine_artifact()
        _,receipt=self.study.finalize_job(self.directory,self.receipt,self.spec)
        with gzip.open(self.directory/receipt["raw_gzip"],"wt") as target:
            target.write(json.dumps(fake_row(self.profiles[0],0))+"\n")
        with self.assertRaises(ValueError):
            self.study.finalize_job(self.directory,receipt,self.spec,recovered=True)

    def test_changed_frozen_engine_receipt_rejected(self):
        _,er=self.write_engine_artifact()
        er["seed"]+=1
        runner.atomic(Path(self.spec["output"]+".receipt.json"),er)
        with self.assertRaises(ValueError):
            self.study.finalize_job(self.directory,self.receipt,self.spec)

    def test_duplicate_path_rejected(self):
        rows,er=self.write_engine_artifact()
        rows[1]=copy.deepcopy(rows[0])
        with self.assertRaises(ValueError):
            self.study.validate_rows(rows,self.spec,er)

    def test_failed_epoch_replay_blocked(self):
        self.receipt["status"]="failed"
        runner.atomic(self.directory/"receipt.json",self.receipt)
        with patch.object(runner.subprocess,"Popen",side_effect=AssertionError("no process allowed")):
            with self.assertRaisesRegex(RuntimeError,"failed jobs require"):
                self.study.run_job("f1",self.case,self.profiles,2,"f1",919,label="fixture")

    def test_unknown_return_code_replay_blocked(self):
        self.receipt["status"]="running"
        runner.atomic(self.directory/"receipt.json",self.receipt)
        with patch.object(runner.subprocess,"Popen",side_effect=AssertionError("no process allowed")):
            with self.assertRaisesRegex(RuntimeError,"return code is unknown"):
                self.study.run_job("f1",self.case,self.profiles,2,"f1",919,label="fixture")

    def selection(self):
        choices={family:runner.profile([rule])["id"] for family,rule in runner.TRANSFER.items()}
        return dict(selection_split="validation",evaluation_split="final",
                    by_case={"fixture":{goal:choices for goal in runner.OBJECTIVES}})

    def test_frozen_selection_cannot_change(self):
        directory=self.study.case_dir("f3","fixture")
        selection=self.selection()
        runner.atomic(directory/"selection.json",dict(selection,frozen_utc="past"))
        changed=copy.deepcopy(selection)
        changed["by_case"]["fixture"]["gdp"]["H"]="changed-policy"
        with self.assertRaisesRegex(ValueError,"frozen validation selection changed"):
            self.study.finish_case("f3",dict(id="fixture",case=self.case),changed,[])

    def test_partial_final_without_selection_blocks_reselection(self):
        prior=copy.deepcopy(self.receipt)
        prior["status"]="failed"
        prior["semantic"]["stage"]="f3"
        prior["semantic"]["split"]="final"
        runner.atomic(self.directory/"receipt.json",prior)
        self.study.run_job=lambda *args,**kwargs:self.fail("final run must not be reached")
        with self.assertRaises(RuntimeError):
            self.study.finish_case("f3",dict(id="fixture",case=self.case),self.selection(),[])

    def test_final_job_spec_without_receipt_blocks_reselection(self):
        prior=copy.deepcopy(self.spec)
        prior["split"]="final"
        runner.atomic(self.epoch/"jobs/f3-orphan-fixture/job.attempt1.json",prior)
        self.study.run_job=lambda *args,**kwargs:self.fail("final run must not be reached")
        with self.assertRaises(RuntimeError):
            self.study.finish_case("f3",dict(id="fixture",case=self.case),self.selection(),[])

    def test_finish_case_real_auditor_api_and_preexecution_freeze(self):
        item=dict(id="fixture",case=self.case)
        selection=self.selection()
        profiles=[runner.profile([rule]) for rule in runner.TRANSFER.values()]
        self.study.budget=lambda _:{"final":2}
        def fake_run(stage,case,profiles,paths,split,seed,**kwargs):
            frozen=self.study.case_dir(stage,case["id"])/"selection.json"
            self.assertTrue(frozen.exists())
            self.assertEqual(kwargs["context"]["selection_sha256"],runner.sha(frozen))
            rows=[fake_row(p,i,case=case["id"],split=split) for p in profiles for i in range(paths)]
            return rows,dict(id="fake-final",started_utc="later",engine_receipt=dict(years=60))
        def fake_precision(stage,item,finalists,selection):
            directory=self.study.case_dir(stage,item["id"])
            runner.atomic(directory/"approximation.json",{"synthetic":True})
            runner.atomic(directory/"approximation_allowances.json",{})
            return {}
        self.study.run_job=fake_run
        self.study.precision_audit=fake_precision
        self.study.finish_case("f3",item,selection,profiles)
        report=runner.read_json(self.study.case_dir("f3","fixture")/"audit.json")
        self.assertEqual(report["record_count"],6)
        self.assertTrue(report["all_actor_race_first_hit_audited"])
        self.assertTrue((self.study.case_dir("f3","fixture")/"complete.json").exists())


if __name__=="__main__":
    unittest.main()
