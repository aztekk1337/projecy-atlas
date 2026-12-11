import unittest
from dataclasses import replace
from oracle_cortex_research import (
    ProbabilityTick, probability_motion, sustained_flip, RecallExample,
    recall_flip,
)

def ticks(values, start=0):
    return [ProbabilityTick("A", start+i, p, "v1") for i,p in enumerate(values)]

def example(i, **kw):
    row=RecallExample(str(i),"BTC","v1","opposite55-3s","YES",10,120,
                      i*100, i*100+10, {"velocity":i%5}, i%2==0)
    return replace(row,**kw)

def recall(rows, **kw):
    args=dict(contract="new",asset="BTC",model="v1",event_definition="opposite55-3s",
              side="YES",horizon=10,seconds_remaining=120,asof=100000,
              features={"velocity":2},minimum=4,neighbors=100,max_distance=3)
    args.update(kw)
    return recall_flip(rows,**args)

class CortexTests(unittest.TestCase):
    def test_velocity(self):
        out=probability_motion(ticks([.8,.7,.6,.5,.4]),4,2,1)
        self.assertAlmostEqual(out["velocity"],-.1)
        self.assertAlmostEqual(out["acceleration"],0)
    def test_acceleration(self):
        out=probability_motion(ticks([.8,.79,.78,.6,.4]),4,2,1)
        self.assertLess(out["acceleration"],0)
    def test_stale(self):
        self.assertIsNone(probability_motion(ticks([.8]*5),6,2,1))
    def test_future(self):
        with self.assertRaises(ValueError):
            probability_motion(ticks([.8]*5),3,2,1)
    def test_gap(self):
        self.assertIsNone(probability_motion([t for t in ticks([.8]*7) if t.time!=3],6,3,1))
    def test_duplicate(self):
        with self.assertRaises(ValueError):
            probability_motion(ticks([.8]*5)+[ProbabilityTick("A",4,.7,"v1")],4,2,1)
    def test_mixed(self):
        a=ticks([.8]*5); a[-1]=replace(a[-1],contract="B")
        with self.assertRaises(ValueError):
            probability_motion(a,4,2,1)
    def test_sustained_yes_to_no(self):
        self.assertTrue(sustained_flip(ticks([.7,.4,.4,.4,.4]),0,4,"YES",expires=20))
    def test_sustained_no_to_yes(self):
        self.assertTrue(sustained_flip(ticks([.3,.6,.6,.6,.6]),0,4,"NO",expires=20))
    def test_symmetric_boundary(self):
        self.assertTrue(sustained_flip(ticks([.55,.45,.45,.45,.45]),0,4,"YES",expires=20))
        self.assertTrue(sustained_flip(ticks([.45,.55,.55,.55,.55]),0,4,"NO",expires=20))
    def test_transient(self):
        self.assertFalse(sustained_flip(ticks([.7,.4,.4,.6,.4]),0,4,"YES",expires=20))
    def test_censored(self):
        self.assertIsNone(sustained_flip(ticks([.7,.4,.4]),0,4,"YES",expires=20))
    def test_rollover(self):
        self.assertIsNone(sustained_flip(ticks([.7,.4,.4,.4,.4]),0,4,"YES",expires=4))
    def test_neutral_start(self):
        self.assertIsNone(sustained_flip(ticks([.5,.4,.4,.4,.4]),0,4,"YES",expires=20))
    def test_recall(self):
        r=recall([example(i) for i in range(10)])
        self.assertEqual(r["matched_contracts"],10)
        self.assertEqual(r["flip_frequency"],.5)
    def test_no_future_labels(self):
        rows=[example(i) for i in range(10)]+[example(99,label_available_at=100001)]
        self.assertEqual(recall(rows)["matched_contracts"],10)
    def test_dedupe_and_no_current(self):
        rows=[example(i) for i in range(10)]+[example(0),example(98,contract="new")]
        self.assertEqual(recall(rows)["matched_contracts"],10)
    def test_recall_wrong_version(self):
        self.assertIsNone(recall([example(i,model="v2") for i in range(10)]))
    def test_no_support(self):
        self.assertIsNone(recall([example(i) for i in range(10)],features={"velocity":99}))
    def test_recall_missing(self):
        self.assertIsNone(recall([example(i) for i in range(3)]))
