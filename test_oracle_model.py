import unittest
import math
import pandas as pd
from oracle_model import forecast,completed_closes,record,resolve,results,estimate

def sample():
    index=pd.date_range("2026-01-01",periods=5*24*60,freq="min",tz="UTC")
    values=[100+0.002*i+math.sin(i/11)+.2*math.sin(i/3) for i in range(len(index))]
    return pd.Series(values,index=index)

class OracleTests(unittest.TestCase):
    def test_model_and_stale(self):
        s=sample()
        now=s.index[-1]+pd.Timedelta(minutes=1)
        model,error=forecast(s,now)
        self.assertEqual(error,"")
        self.assertGreater(model["p_up"],0)
        self.assertLess(model["p_up"],1)
        self.assertGreaterEqual(model["holdout"],20)
        self.assertEqual(pd.Timestamp(model["target"])-pd.Timestamp(model["at"]),pd.Timedelta(minutes=15))
        self.assertIsNone(forecast(s,now+pd.Timedelta(minutes=4))[0])
    def test_future_bar_not_used(self):
        s=sample()
        now=s.index[-10]
        model,error=forecast(s,now)
        altered=s.copy()
        altered.loc[altered.index>=now]=999999
        self.assertEqual(model,forecast(altered,now)[0])
        self.assertEqual(completed_closes(s,now).index[-1],now)
    def test_record_and_exact_resolution(self):
        s=sample()
        now=s.index[-30]+pd.Timedelta(minutes=1)
        model,error=forecast(s,now)
        log=[]
        self.assertTrue(record(log,"BTC",model))
        self.assertFalse(record(log,"BTC",model))
        target=pd.Timestamp(model["target"])
        resolve(log,"BTC",s,target-pd.Timedelta(minutes=1))
        self.assertEqual(log[0]["status"],"pending")
        resolve(log,"BTC",s,target)
        self.assertEqual(log[0]["outcome"],int(s.loc[target-pd.Timedelta(minutes=1)]>model["reference"]))
        self.assertEqual(results(log)["count"],1)
        log=[]
        record(log,"BTC",model)
        resolve(log,"BTC",s.drop(target-pd.Timedelta(minutes=1)),target+pd.Timedelta(minutes=6))
        self.assertEqual(log[0]["status"],"missing reference")
    def test_prior(self):
        self.assertEqual(estimate([],"up"),(.5,0))

    def test_flat_missing_and_short_data(self):
        s=sample()
        now=s.index[-1]+pd.Timedelta(minutes=1)
        self.assertIsNone(forecast(s.tail(20),now)[0])
        self.assertIsNone(forecast(s*0+100,now)[0])
        self.assertIsNone(forecast(s.drop(s.index[-10]),now)[0])
        self.assertIsNone(forecast(s.tz_localize(None),now)[0])
    def test_many_forecasts_and_nonoverlap(self):
        s=sample()
        log=[]
        for n in range(360,0,-15):
            now=s.index[-n]+pd.Timedelta(minutes=1)
            model,error=forecast(s,now)
            self.assertEqual(error,"")
            self.assertTrue(record(log,"BTC",model))
            self.assertFalse(record(log,"BTC",model))
        resolve(log,"BTC",s,s.index[-1]+pd.Timedelta(minutes=1))
        self.assertEqual(len(log),24)
        self.assertEqual(results(log)["count"],23)
        self.assertTrue(0<=results(log)["brier"]<=1)
