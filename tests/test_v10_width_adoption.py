"""Bounded native regressions for persistent choices across office changes.

The probe calls only the adoption/state functions. It does not evaluate an
economic trajectory or search for institutional policies.
"""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import numpy as np


ROOT = Path(__file__).resolve().parents[1]


class IncumbentAdoption(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        directory = Path(cls.temporary.name)
        probe = directory / "adoption.cpp"
        probe.write_text(
            '#include ' + json.dumps(str(ROOT / 'versions/v10_width/kernel.cpp')) + '\n' + r'''
extern "C" void adoption_probe(double persistence, int reset_year,
 const double* initial, const double* later, double* output) {
 width::WidthConfig natural{}, forced{};
 natural.persistence=persistence;natural.correlation=.35;
 natural.leader_perfect_country=0;forced=natural;forced.leader_perfect=true;
 width::State plain, perfect;
 double weights[4]={.25,.25,.25,.25},parameters[width::COMP_ENABLED+1]{};
 width::initialize(plain,4,weights,initial,natural,.5,0);
 width::initialize(perfect,4,weights,initial,forced,.5,0);
 for(int year=0;year<6;++year){
  if(year){
   width::replace(plain,year%4,parameters);
   width::replace(perfect,year%4,parameters);
   for(int actor=0;actor<4;++actor)plain.trust[actor]=perfect.trust[actor]=later[actor];
  }
  bool reset=year==0||year==reset_year;
  width::update_adoption(plain,731,0,year,0,reset);
  width::update_adoption(perfect,731,0,year,0,reset);
  for(int actor=0;actor<4;++actor){
   output[year*10+actor]=plain.adopt[actor];
   output[year*10+4+actor]=perfect.adopt[actor];
  }
  output[year*10+8]=plain.proposal_oracle;
  output[year*10+9]=perfect.proposal_oracle;
 }
}
''')
        library = directory / "adoption.so"
        subprocess.run([os.environ.get('CXX', 'g++'), '-O2', '-std=c++17',
                        '-fPIC', '-shared', '-ffp-contract=off', '-fopenmp',
                        str(probe), '-o', str(library)], check=True,
                       capture_output=True, text=True)
        cls.library = ctypes.CDLL(str(library))
        array = np.ctypeslib.ndpointer(dtype=np.float64, flags='C_CONTIGUOUS')
        cls.library.adoption_probe.argtypes = [ctypes.c_double, ctypes.c_int, array, array, array]
        cls.library.adoption_probe.restype = None

    def probe(self, initial, later, persistence=1., reset_year=-1):
        observed = np.empty((6, 10), dtype=np.float64)
        self.library.adoption_probe(persistence, reset_year,
                                    np.asarray(initial, dtype=np.float64),
                                    np.asarray(later, dtype=np.float64), observed)
        return observed[:, :4], observed[:, 4:8], observed[:, 8:]

    def assert_only_current_office_changes_choice(self, plain, perfect, proposals):
        expected = plain.copy()
        expected[np.arange(6), np.arange(6) % 4] = 1.
        np.testing.assert_array_equal(perfect, expected)
        np.testing.assert_array_equal(proposals[:, 1], 1.)

    def test_former_incumbent_does_not_keep_forced_adoption_with_full_persistence(self):
        plain, perfect, proposals = self.probe([0.] * 4, [0.] * 4)
        np.testing.assert_array_equal(plain, 0.)
        self.assert_only_current_office_changes_choice(plain, perfect, proposals)

    def test_office_override_preserves_natural_persistent_choices(self):
        # Types change while in office, but persistence preserves the original
        # natural choice. Clearing former leaders or redrawing on exit is wrong.
        initial = [0., 1., 0., 1.]
        plain, perfect, proposals = self.probe(initial, [1., 0., 1., 0.])
        np.testing.assert_array_equal(plain, np.broadcast_to(initial, plain.shape))
        self.assert_only_current_office_changes_choice(plain, perfect, proposals)

    def test_course_reset_redraws_natural_choices_without_retaining_old_override(self):
        plain, perfect, proposals = self.probe([0.] * 4, [1.] * 4, reset_year=3)
        np.testing.assert_array_equal(plain[:3], 0.)
        np.testing.assert_array_equal(plain[3:], 1.)
        self.assert_only_current_office_changes_choice(plain, perfect, proposals)

    def test_nonpersistent_effective_choices_match_unforced_random_draws(self):
        self.assert_only_current_office_changes_choice(*self.probe(
            [.2, .4, .6, .8], [.8, .6, .4, .2], persistence=0.))


if __name__ == '__main__':
    unittest.main()
