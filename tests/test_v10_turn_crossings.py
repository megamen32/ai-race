import unittest
import numpy as np
from scripts.v10_turn_crossings import boundary_indices, compare_boundaries


class TurnCrossingTests(unittest.TestCase):
    def test_schedule_has_initial_course_and_last_year(self):
        course=np.tile([0,0,1,0,1,0],(32,1))
        self.assertEqual(boundary_indices(course),[1,3,5])

    def test_loss_is_not_called_reversal_without_initial_advantage(self):
        course=np.tile([0,0,1,0,1,0],(32,1))
        gdp=np.ones((3,32,6))*100
        gdp[1]=90
        result=compare_boundaries(gdp,course)
        row=result['first_losses']['T-D']
        self.assertEqual(row['first_confirmed_loss_turn'],0)
        self.assertFalse(row['confirmed_earlier_advantage'])

    def test_confirmed_reversal(self):
        course=np.tile([0,0,1,0,1,0],(32,1))
        gdp=np.ones((3,32,6))*100
        gdp[1,:,:2]=110
        gdp[1,:,2:]=90
        result=compare_boundaries(gdp,course)
        row=result['first_losses']['T-D']
        self.assertEqual(row['first_confirmed_loss_turn'],1)
        self.assertTrue(row['confirmed_earlier_advantage'])

    def test_requires_common_exogenous_schedule(self):
        course=np.zeros((32,6));course[0,2]=1
        with self.assertRaises(ValueError):boundary_indices(course)


if __name__=='__main__':unittest.main()
