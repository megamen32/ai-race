"""F1 protocol tests; no simulation or subprocess is launched."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import f1_audit


class F1Harness(unittest.TestCase):
    def test_metadata_only_checkout_revision_preserves_epoch(self):
        pins=dict(actual_checkout_revision="first-doc-commit",binary_sha256="binary",engine_source_sha256="engine",audit_sources={"audit.py":"abc"})
        other=dict(pins,actual_checkout_revision="later-doc-commit")
        first=f1_audit.f1_epoch_id(pins,"harness",{"paths":32})
        self.assertEqual(first,f1_audit.f1_epoch_id(other,"harness",{"paths":32}))
        self.assertNotEqual(first,f1_audit.f1_epoch_id(dict(other,binary_sha256="changed"),"harness",{"paths":32}))
        self.assertNotEqual(first,f1_audit.f1_epoch_id(other,"harness",{"paths":64}))

    def args(self,*extra):
        args=f1_audit.parser().parse_args(list(extra))
        args.measure=args.measure or ["nominal"]
        return args

    def test_computational_arms_preserve_the_same_game(self):
        cases=f1_audit.manifest_cases(self.args("--suite","exact-small"))
        for item in cases:
            ref=item["arms"]["exact"]["changes"]
            block=item["arms"]["block64"]["changes"]
            self.assertEqual({k:v for k,v in ref.items() if k!="block_size"},
                             {k:v for k,v in block.items() if k!="block_size"})
            self.assertEqual(ref,item["arms"]["worker_replay"]["changes"])
            self.assertTrue(ref["trace_state_digest"])
            self.assertEqual(item["error_scope"],"small_reference_only")

    def test_real_target_refines_all_requested_political_controls(self):
        item=f1_audit.manifest_cases(self.args("--suite","large-d1"))[0]
        self.assertEqual(item["case"]["small_actors"],0)
        refined=item["arms"]["refined512"]["changes"]
        self.assertEqual((refined["pivotal_samples"],refined["action_candidates"],refined["coup_grid"]),(512,32,33))
        self.assertGreaterEqual(item["paths"],128)

    def test_noise_is_never_an_approximation_allowance(self):
        item=f1_audit.manifest_cases(self.args("--suite","noise"))[0]
        self.assertEqual(item["kind"],"model_sensitivity")
        self.assertEqual(item["error_scope"],"not_a_numerical_error_allowance")

    def test_deterministic_check_only_ignores_runtime_and_split(self):
        row=dict(profile_id="P",seed=1,path=0,split="first",elapsed_ms=1,gdp=[1.],hit_year=[3])
        other=copy.deepcopy(row);other.update(split="replay",elapsed_ms=99)
        self.assertTrue(f1_audit.semantic_record_differences([row],[other])["exact_output_agreement"])
        other["hit_year"]=[4]
        result=f1_audit.semantic_record_differences([row],[other])
        self.assertFalse(result["exact_output_agreement"])
        self.assertEqual(result["different_fields"],{"hit_year":1})


if __name__=="__main__":
    unittest.main()
