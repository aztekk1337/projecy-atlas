import unittest
from datetime import datetime,timezone,timedelta
from bloodhunt_engine import fresh,screen,step,estimated_equity
from bloodhunt_data import normalize,address_equal

NOW=datetime(2026,1,1,tzinfo=timezone.utc)
def p(id="solana:a",**kwargs):
    out=dict(id=id,network="solana",address=id.split(":")[1],token=id,name="TEST",price=1.,liquidity=100000.,volume=20000.,momentum=5.,age_minutes=45.,buys=30.,sells=20.)
    out.update(kwargs)
    return out
def q(price=1.,liquidity=100000.,sells=20.):
    return dict(price=price,liquidity=liquidity,sells=sells,observed=NOW.isoformat())
class BloodhuntTests(unittest.TestCase):
    def test_limits(self):
        s=fresh(); step(s,[p("solana:a"),p("solana:b"),p("solana:c")],lambda x:q(),NOW)
        self.assertEqual(s["cash"],40);self.assertEqual(len(s["positions"]),2)
        self.assertLess(estimated_equity(s),50)
    def test_filter(self):
        for k,v in [("liquidity",1),("sells",0),("age_minutes",1),("momentum",float("nan")),("price",0)]:
            self.assertNotEqual(screen(p(**{k:v})),"Candidate")
    def test_crosscheck(self):
        s=fresh();step(s,[p()],lambda x:q(price=3.),NOW);self.assertEqual(s["cash"],50)
    def test_duplicate(self):
        s=fresh();step(s,[p()],lambda x:q(),NOW);step(s,[p("solana:b")],lambda x:q(),NOW)
        self.assertEqual(len(s["history"]),1)
    def test_sell(self):
        s=fresh();step(s,[p()],lambda x:q(),NOW);step(s,[],lambda x:q(price=1.5),NOW+timedelta(minutes=3))
        self.assertFalse(s["positions"]);self.assertGreater(s["cash"],50)
    def test_no_fake_exit(self):
        s=fresh();step(s,[p()],lambda x:q(),NOW);step(s,[],lambda x:q(price=.1,liquidity=0),NOW+timedelta(minutes=3))
        self.assertTrue(s["positions"]);self.assertEqual(s["cash"],45)
    def test_identity(self):
        self.assertFalse(address_equal("solana","Ab","ab"));self.assertTrue(address_equal("eth","Ab","ab"))
    def test_same_token(self):
        s=fresh();step(s,[p("solana:a",token="abc"),p("solana:b",token="abc")],lambda x:q(),NOW);self.assertEqual(len(s["positions"]),1)
    def test_normalize(self):
        pool={"id":"solana_abc","attributes":{"address":"abc","pool_created_at":"2025-12-31T23:00:00Z","base_token_price_usd":"0.01","reserve_in_usd":"100000","volume_usd":{"h1":"20000"},"price_change_percentage":{"h1":"5"},"transactions":{"h1":{"buys":30,"sells":20}}},"relationships":{"base_token":{"data":{"id":"solana_token"}}}}
        self.assertEqual(screen(normalize(pool,NOW)),"Candidate")
if __name__=="__main__":
    unittest.main()
