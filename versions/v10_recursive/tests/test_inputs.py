"""Empirical conservation, canonical IDs, and reproducible input freeze checks."""
from collections import Counter
from decimal import Decimal, localcontext
import hashlib
import json
import math
from pathlib import Path
import runpy
from statistics import NormalDist
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ROOT / "inputs"


def load(name):
    return json.loads((INPUTS / name).read_text(encoding="utf-8"))


class FrozenInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load("empirical.json")
        cls.rules = load("rules.json")
        cls.source_forbes = load("source/forbes_2026.json")
        cls.source_gdp = load("source/gdp_2024.json")

    def test_all_forbes_actors_keep_continuous_resource_and_voting_weight(self):
        expected = dict(USA=992, CHN=539, DEU=212, JPN=44, IND=229, RUS=149)
        ids = []
        for iso, n in expected.items():
            country = self.data["forbes"][iso]
            self.assertEqual(country["n"], n)
            self.assertEqual(len(country["q"]), n)
            self.assertEqual(len(country["vote_q"]), n)
            self.assertEqual(country["q"], country["vote_q"])
            self.assertAlmostEqual(math.fsum(country["q"]), 1, places=14)
            self.assertGreater(min(country["q"]), 0)
            self.assertLess(min(country["q"]), .1)
            ids.extend(country["actor_ids"])
            with localcontext() as ctx:
                ctx.prec = 60
                wealth = [Decimal(r["wealth_usd_billion"]) for r in self.source_forbes["countries"][iso]["rows"]]
                total = sum(wealth)
                self.assertEqual(country["q"], [float(w / total) for w in wealth])
                self.assertEqual(country["wealth"], [float(w) for w in wealth])
        self.assertEqual(len(ids), 2165)
        self.assertEqual(len(set(ids)), 2165)

    def test_coverage_is_only_partition_not_voter_deletion_or_renormalization(self):
        expected = dict(USA=(40, 301, 515), CHN=(68, 251, 369), DEU=(32, 95, 141),
                        JPN=(3, 15, 26), IND=(25, 105, 152), RUS=(18, 60, 97))
        for iso, counts in expected.items():
            country = self.data["forbes"][iso]
            for percent, count in zip((50, 80, 90), counts):
                part = country["coverage"][str(percent)]
                self.assertEqual(part["n_explicit"], count)
                self.assertEqual(part["n_explicit"] + part["n_rest"], country["n"])
                self.assertAlmostEqual(part["mass_explicit"] + part["mass_rest"], 1, places=15)
                self.assertGreater(part["mass_explicit"], percent / 100)
                self.assertLessEqual(math.fsum(country["q"][:count - 1]), percent / 100)
                self.assertAlmostEqual(math.fsum(country["q"][count:]), part["mass_rest"], places=14)

    def test_world_denominator_full_residual_and_missing_are_separate(self):
        self.assertEqual(self.data["country_order"], ["USA", "CHN", "DEU", "JPN", "IND", "RUS"])
        for scenario, n, official in (("nominal", 200, "111669432109121"),
                                      ("ppp", 195, "199814055759344")):
            gdp = self.data["gdp"][scenario]
            self.assertEqual(gdp["official_world_total_exact"], official)
            self.assertEqual(gdp["n_observed"], n)
            self.assertEqual(gdp["rest"]["n"], n - 6)
            self.assertEqual(len(gdp["all_observed"]["iso3"]), n)
            self.assertFalse(set(self.data["country_order"]) & set(gdp["rest"]["iso3"]))
            self.assertEqual(set(gdp["all_observed"]["iso3"]),
                             set(self.data["country_order"]) | set(gdp["rest"]["iso3"]))
            self.assertAlmostEqual(math.fsum(gdp["q_six"] + gdp["rest"]["q"] + [gdp["missing_q"]]), 1, places=14)
            self.assertGreater(gdp["missing_q"], 0)
            self.assertFalse(gdp["missing_component"]["observed"])
            self.assertFalse(gdp["missing_component"]["political_weights_observed"])
            self.assertEqual(gdp["rest"]["q"], gdp["rest"]["vote_q"])
            source = self.source_gdp["datasets"][f"world_{scenario}_2024"]
            self.assertEqual([x["iso3"] for x in source["rows"]], gdp["all_observed"]["iso3"])
            with localcontext() as ctx:
                ctx.prec = 60
                vals = [Decimal(x["gdp"]) for x in source["rows"]]
                denominator = Decimal(official)
                self.assertEqual([float(v / denominator) for v in vals], gdp["all_observed"]["q"])
                self.assertEqual(float((denominator - sum(vals)) / denominator), gdp["missing_q"])

    def test_nominal_ppp_observation_differences_are_declared(self):
        c = self.data["coverage_comparison"]
        self.assertTrue(c["identical_explicit_countries"])
        self.assertFalse(c["same_observed_country_set"])
        self.assertEqual(c["common_observed_count"], 195)
        self.assertEqual(c["nominal_only"], ["LIE", "MCO", "NCL", "PYF", "VEN"])
        self.assertEqual(c["ppp_only"], [])

    def test_fixed_gdp_law_preserves_population_order_missing_mass_and_total(self):
        for scenario in ("nominal", "ppp"):
            gdp = self.data["gdp"][scenario]
            self.assertEqual(set(gdp["alternative_q"]), {"lognormal"})
            q = gdp["alternative_q"]["lognormal"]
            ranks = gdp["rank_six"] + gdp["rest"]["source_rank"]
            self.assertEqual(len(q), gdp["n_observed"])
            self.assertTrue(all(math.isfinite(x) and x > 0 for x in q))
            self.assertAlmostEqual(math.fsum(q), gdp["observed_q"], places=14)
            self.assertAlmostEqual(math.fsum(q) + gdp["missing_q"], 1, places=14)
            by_rank = [x for _,x in sorted(zip(ranks, q))]
            self.assertEqual(by_rank, sorted(q, reverse=True))
            self.assertNotEqual(q, gdp["q_six"] + gdp["rest"]["q"])

    def test_fixed_forbes_laws_keep_all_actors_and_japan_boundary(self):
        n_all = 0
        for iso, country in self.data["forbes"].items():
            n_all += country["n"]
            self.assertEqual(set(country["alternative_q"]), {"pareto", "gpd", "lognormal"})
            for law, q in country["alternative_q"].items():
                self.assertEqual(len(q), len(country["actor_ids"]))
                self.assertTrue(all(math.isfinite(x) and x > 0 for x in q))
                self.assertEqual(q, sorted(q, reverse=True))
                self.assertAlmostEqual(math.fsum(q), 1, places=14)
                self.assertNotEqual(q, country["q"])
            fits = {x["model"]:x for x in self.data["fit_scenarios"]["forbes"]["countries"][iso]["fits"]}
            beta = fits["pareto"]["params"]["survival_beta"]
            ratio = country["alternative_q"]["pareto"][0]/country["alternative_q"]["pareto"][-1]
            self.assertAlmostEqual(math.log(ratio), math.log(2*country["n"]-1)/beta, places=12)
        self.assertEqual(n_all, 2165)
        japan = self.data["forbes"]["JPN"]["alternative_q"]
        self.assertEqual(japan["pareto"], japan["lognormal"])
        generation = self.data["fit_scenarios"]["synthetic_generation"]
        self.assertEqual(generation["draws_per_path"], 0)
        self.assertFalse(generation["refitting"])

    def test_decimal_normal_quantiles_have_verified_precision(self):
        converter = runpy.run_path(str(ROOT/"scripts/prepare_inputs.py"), run_name="quantile_check")
        with localcontext() as ctx:
            ctx.prec = 60
            cdf, ppf = converter["decimal_normal_cdf"], converter["decimal_normal_ppf"]
            expected = Decimal("0.841344746068542948585232545632037922477912966726604390987394")
            self.assertLess(abs(cdf(Decimal(1))-expected), Decimal("1e-54"))
            for value in (".000001", ".005", ".1", ".499", ".5", ".8", ".999992"):
                p = Decimal(value)
                z = ppf(p)
                self.assertLess(abs(cdf(z)-p), Decimal("1e-51"))
                self.assertAlmostEqual(float(z), NormalDist().inv_cdf(float(p)), places=10)

    def test_rules_and_fixed_transfer_ids_match_legacy_catalogue(self):
        self.assertEqual(len(self.rules), 2640)
        self.assertEqual([r["id"] for r in self.rules], list(range(2640)))
        self.assertEqual(Counter(r["family"] for r in self.rules), dict(D=18, T=96, H=2526))
        columns = ("s", "purge", "r", "te", "se", "tau", "trigger")
        keys = [tuple(row[k] for k in columns) for row in self.rules]
        self.assertEqual(keys, sorted(set(keys)))
        expected = {0: (.3, False, 0., 0, 0., 0, "donor_largest"),
                    75: (.4, False, 0., 12, .3, 0, "near_threshold"),
                    563: (.5, False, .51, 4, 0., 0, "donor_largest")}
        for ident, vector in expected.items():
            self.assertEqual(keys[ident], vector)
        for r in self.rules:
            if not r["se"]:
                self.assertEqual((r["tau"], r["trigger"]), (0, "donor_largest"))
            else:
                self.assertLess(r["se"], r["s"])

    def test_all_original_fits_and_parameter_conventions_survive(self):
        fits = self.data["fit_scenarios"]
        self.assertTrue(fits["no_refitting_performed"])
        self.assertEqual(sum(len(rows) for rows in fits["gdp"]["datasets"].values()), 14)
        self.assertEqual(sum(len(country["fits"]) for country in fits["forbes"]["countries"].values()), 42)
        self.assertEqual(fits["gdp"]["parameter_order"]["lognormal"], ["shape_sigma", "loc", "scale_exp_mu"])
        self.assertIn("wealth-xmin", fits["forbes"]["parameter_conventions"]["generalized_pareto"])
        japan = {f["model"]: f for f in fits["forbes"]["countries"]["JPN"]["fits"]}
        self.assertIsNone(japan["truncated_lognormal"]["params"]["mu"])
        self.assertIsNone(japan["truncated_lognormal"]["params"]["sigma"])

    def test_hashed_snapshots_and_proxy_scope_are_explicit(self):
        manifest = load("manifest.json")
        for name, metadata in manifest["files"].items():
            payload = (INPUTS / name).read_bytes()
            self.assertEqual(len(payload), metadata["bytes"])
            self.assertEqual(hashlib.sha256(payload).hexdigest(), metadata["sha256"])
        self.assertEqual(hashlib.sha256((ROOT / "scripts" / "prepare_inputs.py").read_bytes()).hexdigest(),
                         manifest["preparation_script_sha256"])
        proxy = self.data["proxy_scenario"]
        self.assertEqual(proxy["minimum_share"], 0)
        self.assertEqual(proxy["leader_extra_owned_resource"], 0)
        self.assertEqual(proxy["leader_extra_votes"], 0)
        self.assertTrue(proxy["all_actors_retain_rights_at_all_coverages"])

    def test_rebuild_is_byte_identical_and_requires_no_solver_dependencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run([sys.executable, "-S", str(ROOT / "scripts" / "prepare_inputs.py"),
                                   "--source", str(INPUTS / "source"), "--output", tmp],
                                  text=True, capture_output=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            for name in ("empirical.json", "rules.json", "protocol.json", "manifest.json", "README.md"):
                self.assertEqual((Path(tmp) / name).read_bytes(), (INPUTS / name).read_bytes(), name)


if __name__ == "__main__":
    unittest.main()
