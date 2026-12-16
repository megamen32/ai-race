from pathlib import Path
from types import SimpleNamespace
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import run_v11_conditional_training as training
from versions.v11.engine import encoded,file_sha256

class FailedConditionalPrefixTests(unittest.TestCase):
    def test_zero_row_native_failure_keeps_its_real_reason(self):
        request=dict(CaseID="failed-before-first-row",WorldID="d006",PathID="0",
                     Split="fit1",Width=20,Widths=[20,4,4],Iteration=4)
        result=dict(request,Schema=training.SCHEMA,Scientific=False,PosteriorCalibrated=False,
                    FullSolverBenchmark=False,EffectiveWidths=request["Widths"],Status="failed",
                    Failure="balanced ownership donor is overdrawn",Rows=None,
                    BehavioralHorizon=24,CapturedByStage={})
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);binary=root/"native";binary.write_bytes(b"test-binary")
            native=SimpleNamespace(path=binary,sha256=file_sha256(binary))
            process=SimpleNamespace(returncode=1,stdout=encoded(result),stderr=result["Failure"].encode())
            with patch.object(training.subprocess,"run",return_value=process):
                receipt=training.run_case(request,native,root/"case","frozen-plan",30)
            self.assertEqual(receipt["status"],"failed")
            self.assertEqual(receipt["rows"],0)
            self.assertEqual(receipt["failure"],result["Failure"])
            self.assertEqual(json.loads((root/"case/receipt.json").read_bytes()),receipt)
            self.assertTrue((root/"case/result.json.gz").is_file())
