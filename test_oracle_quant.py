import math
import unittest
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from oracle_quant_math import *
from oracle_quant_adapter import shadow_forecast
from oracle_quant_validation import compare

class QuantTests(unittest.TestCase):
    def test_covariance(self):
        e=gaussian(100,100,60,sigma=2)
        self.assertAlmostEqual(e.sd**2,4*sum(i*i for i in range(1,61))/3600)
    def test_long_window(self):
        e=gaussian(100,100,900,sigma=2)
        self.assertAlmostEqual(e.sd**2,4*(841*60**2+sum(i*i for i in range(1,60)))/3600)
    def test_final_second(self):
        e=gaussian(100,100,1,59,5900,sigma=3)
        self.assertAlmostEqual(e.sd,.05)
        self.assertEqual(e.required_average,100)
    def test_partial_observations_change_odds(self):
        self.assertGreater(gaussian(100,100,15,45,4509,sigma=1).probability_yes,
                           gaussian(100,100,15,45,4491,sigma=1).probability_yes)
    def test_bad_window(self):
        with self.assertRaises(ValueError): gaussian(100,100,15,44,4400)
    def test_zero_vol(self):
        with self.assertRaises(ValueError): gaussian(100,100,60,sigma=0)
    def test_rounding(self):
        self.assertGreater(gaussian(100,100,60,sigma=1).probability_yes,.5)
    def test_mc_matches_gaussian(self):
        a=gaussian(100,101,90,sigma=1)
        b=monte_carlo(100,101,90,sigma=1,paths=12000)
        self.assertLess(abs(a.probability_yes-b["probability_yes"]),.025)
        self.assertLess(abs(a.sd-b["sd"]),.2)
    def test_t(self):
        r=monte_carlo(100,100,10,50,5000,paths=1000,df=5)
        self.assertTrue(0<=r["probability_yes"]<=1)
    def test_book(self):
        self.assertEqual(book_features(99,101,3,1)["weighted_mid"],100.5)
        self.assertEqual(order_flow((99,101,3,1),(99,101,4,1)),1)
        self.assertAlmostEqual(kalshi_mid(.45,.50)[0],.475)
    def test_cross(self):
        with self.assertRaises(ValueError): kalshi_mid(.7,.5)
    def test_vol(self):
        self.assertAlmostEqual(ewma_dollar_vol([100+i%2 for i in range(61)]),1)
    def fixture(self):
        close=datetime(2026,12,8,12,0,tzinfo=timezone.utc)
        now=close-timedelta(seconds=30)
        terms=SimpleNamespace(opened=close-timedelta(minutes=15),closes=close,target=100,precision=2,ticker="KXBTC15M-TEST")
        ticks=[{"source_ms":int((now-timedelta(seconds=60-i)).timestamp()*1000),
                "received":(now-timedelta(seconds=60-i)).timestamp(),
                "price":100+i%2} for i in range(61)]
        ticks[-1]["window"]={"window_size":30,"value":"100.5",
          "window_start_ts_ms":int((close-timedelta(seconds=60)).timestamp()*1000),
          "window_end_ts_exclusive":int(now.timestamp()*1000)}
        return terms,ticks,now
    def test_adapter(self):
        t,x,n=self.fixture()
        self.assertEqual(shadow_forecast(t,x,n)["status"],"research_only_unvalidated")
    def test_missing_tick(self):
        t,x,n=self.fixture(); x.pop(23)
        self.assertEqual(shadow_forecast(t,x,n)["status"],"unavailable")
    def test_bad_partial(self):
        t,x,n=self.fixture(); x[-1]["window"]["window_size"]=29
        self.assertEqual(shadow_forecast(t,x,n)["status"],"unavailable")
    def test_stale(self):
        t,x,n=self.fixture()
        self.assertEqual(shadow_forecast(t,x,n+timedelta(seconds=3))["status"],"unavailable")
    def test_future_arrival(self):
        t,x,n=self.fixture(); x[-1]["received"]=n.timestamp()+5
        self.assertEqual(shadow_forecast(t,x,n)["status"],"unavailable")
    def test_scores(self):
        rows=[dict(ticker=str(i),as_of=i*900,close=i*900+900,settled_at=i*900+910,
                   outcome=i%2,candidate=.8 if i%2 else .2,baseline=.5) for i in range(100)]
        r=compare(rows,bootstrap=100)
        self.assertAlmostEqual(r["candidate_brier"],.04)
        self.assertAlmostEqual(r["paired_brier_improvement"],.21)
        self.assertEqual(compare(rows[:10])["status"],"insufficient_sample")
        with self.assertRaises(ValueError): compare(rows+[rows[0]])

    def test_quote_model(self):
        from oracle_quant_quotes import evaluate
        rows=[]
        for i in range(200):
            t=i*900+10; sign=1 if i%2 else -1
            rows.append(dict(ticker=str(i),asset="BTC",as_of=t,received=t+.1,
                 close=t+880,future_as_of=t+30,future_received=t+30.1,
                 yes_bid=.49,no_bid=.49,future_yes_bid=.49+sign*.05,
                 future_no_bid=.49-sign*.05,shadow_probability=.5+sign*.1,
                 imbalance=sign*.5))
        report=evaluate(rows)
        self.assertLess(report["candidate_mae_cents"],report["no_change_mae_cents"])
        self.assertEqual(evaluate(rows[:10])["status"],"insufficient_sample")
        fixed = evaluate(rows, holdout_start=150*900)
        self.assertEqual(fixed["nested_challenger"]["inner_folds"], 3)
        self.assertEqual(fixed["test_contracts"], 50)
        self.assertLess(fixed["nested_challenger"]["mae_cents"], fixed["no_change_mae_cents"])
    def test_quote_expiry_rejected(self):
        from oracle_quant_quotes import evaluate
        r=dict(ticker="x",asset="BTC",as_of=10,received=10.1,close=40,
               future_as_of=40,future_received=40.1,yes_bid=.49,no_bid=.49,
               future_yes_bid=.49,future_no_bid=.49,shadow_probability=.5,imbalance=0)
        with self.assertRaises(ValueError): evaluate([r])
if __name__=="__main__": unittest.main()

