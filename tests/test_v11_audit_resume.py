import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from run_v11_numeric_pipeline import verified_prior_audits
from versions.v11.engine import object_sha256,file_sha256

class AuditResumeTests(unittest.TestCase):
    def fixture(self,root):
        folder=root/"iteration-01"
        case=folder/"cases"/"case"
        case.mkdir(parents=True)
        (case/"result.json.gz").write_bytes(b"immutable audit fixture")
        plan={"requests":[{"CaseID":"case"}],"native":{"native_sha256":"old-native"}}
        digest=object_sha256(plan)
        summary=dict(plan_sha256=digest,failed=0,finished=1,planned=1,scientific_valid=False)
        receipt=dict(case_id="case",status="complete",plan_sha256=digest,native_sha256="old-native",
                     gzip_sha256=file_sha256(case/"result.json.gz"))
        for path,data in [(folder/"plan.json",plan),(folder/"summary.json",summary),(case/"receipt.json",receipt)]:
            path.write_text(json.dumps(data))
        return folder,case

    def test_retains_old_native_identity(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);self.fixture(root)
            receipt=verified_prior_audits(root,2)
            self.assertEqual(receipt[0]["native_sha256"],"old-native")
            self.assertEqual(receipt[0]["finished"],1)

    def test_rejects_failed_denominator(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);folder,_=self.fixture(root)
            path=folder/"summary.json";data=json.loads(path.read_text());data["failed"]=1
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):verified_prior_audits(root,2)

    def test_rejects_changed_payload(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);_,case=self.fixture(root)
            (case/"result.json.gz").write_bytes(b"changed")
            with self.assertRaises(ValueError):verified_prior_audits(root,2)
