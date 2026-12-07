import unittest
from paper_engine import fresh, execute, evaluate, scan

def quote(price=100, fast=110, slow=100, date='2026-01-01'):
    return dict(price=price,fast=fast,slow=slow,date=date)

class PaperTests(unittest.TestCase):
    def test_entry(self):
        a=fresh(); evaluate(a,'SPY',quote()); self.assertEqual(a['cash'],40); self.assertAlmostEqual(a['positions']['SPY'],.1)
    def test_exit(self):
        a=fresh(); evaluate(a,'SPY',quote()); evaluate(a,'SPY',quote(120,90,100,'2026-01-02')); self.assertEqual(a['cash'],52); self.assertFalse(a['positions'])
    def test_duplicate(self):
        a=fresh(); evaluate(a,'SPY',quote()); evaluate(a,'SPY',quote()); self.assertEqual(len(a['history']),1)
    def test_old_bar(self):
        a=fresh(); evaluate(a,'SPY',quote()); evaluate(a,'SPY',quote(90,80,100,'2025-12-31')); self.assertEqual(len(a['history']),1)
    def test_bad_price(self):
        for p in [0,-1,float('nan'),float('inf')]:
            a=fresh(); evaluate(a,'SPY',quote(p)); self.assertEqual(a,fresh())
    def test_invalid_size(self):
        a=fresh(); execute(a,'SPY',quote(),'BUY',11); self.assertEqual(a,fresh())
    def test_one_position(self):
        a=fresh(); scan(a,{'SPY':quote(),'QQQ':quote()},['SPY','QQQ']); self.assertEqual(list(a['positions']),['SPY'])
    def test_cash_limit(self):
        a=fresh(); a['cash']=2; execute(a,'SPY',quote(),'BUY',3); self.assertEqual(a['cash'],2)
    def test_missing_signal(self):
        a=fresh(); evaluate(a,'SPY',None); self.assertEqual(a,fresh())
    def test_held_exit(self):
        a=fresh(); evaluate(a,'SPY',quote()); scan(a,{'SPY':quote(90,80,100,'2026-01-02'),'QQQ':quote()},['QQQ']); self.assertNotIn('SPY',a['positions']); self.assertIn('QQQ',a['positions'])
    def test_no_short(self):
        a=fresh(); execute(a,'SPY',quote(),'SELL'); self.assertEqual(a,fresh())

if __name__=='__main__': unittest.main()
