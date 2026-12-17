"""Independent exact-rational checks of extended control evidence."""
from copy import deepcopy
from fractions import Fraction
import unittest
from versions.v11 import control_width as width


def owner(i, value, wide=None, political=True):
    result = dict(owner_id=str(i), person_id=str(i), political=political, control=value)
    if wide is not None:
        result["extended_control"] = wide
    return result


class ExtendedControlEvidenceTests(unittest.TestCase):
    def test_underflow_is_positive_and_not_a_floor(self):
        tiny = dict(Mantissa=.75, Exponent=-2700)
        values = [owner(1, 0., tiny), owner(2, 1.), owner(3, 0., political=False)]
        result = width.measure_concentration(values, "political_holders")
        self.assertEqual(result["positive_holders"], 2)
        self.assertEqual(values[0]["control"], 0.)
        self.assertEqual(result["effective_width"], 1.)
        self.assertTrue(result["below_two"])

    def test_normalization_when_every_political_share_underflows(self):
        values = [owner(1, 0., dict(Mantissa=.51, Exponent=-2700)),
                  owner(2, 0., dict(Mantissa=.49*2, Exponent=-2701)),
                  owner(3, 1., political=False)]
        a, b = Fraction.from_float(.51), Fraction.from_float(.49)
        result = width.measure_concentration(values, "political_holders")
        self.assertEqual(result["hhi"], float((a*a+b*b)/(a+b)**2))
        self.assertEqual(result["positive_holders"], 2)
        self.assertTrue(result["below_two"])

    def test_extended_leader_and_tampered_projection(self):
        tiny = dict(Mantissa=.75, Exponent=-2700)
        values = [owner(1, 0., tiny), owner(2, 1.), owner(3, 0., political=False)]
        records = [dict(year=0, country=c, current_family="H", nominal_width=2,
                   leader_owner_id="1", leader_control=0., extended_leader_control=tiny,
                   owners=deepcopy(values),
                   political=width.measure_concentration(values, "political_holders"),
                   all_records=width.measure_concentration(values, "all_owner_records")) for c in range(3)]
        data = dict(schema=width.CONTROL_PATH_SCHEMA, contract=width.CONTROL_WIDTH_CONTRACT,
                    case_id="synthetic", world_id="synthetic", namespace="extended-control-unit",
                    path_id="0", initial_families=["H"]*3, initial_nominal_widths=[2]*3,
                    status="open", records=records)
        self.assertEqual(width.validate_control_path(data), data)
        altered = deepcopy(data)
        altered["records"][0]["extended_leader_control"]["Exponent"] += 1
        with self.assertRaises(ValueError):
            width.validate_control_path(altered)
        values[0]["extended_control"] = dict(Mantissa=.75, Exponent=0)
        with self.assertRaises(ValueError):
            width.measure_concentration(values, "political_holders")


if __name__ == "__main__":
    unittest.main()
