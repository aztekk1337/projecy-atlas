from datetime import datetime, timezone
from decimal import Decimal
from http.server import ThreadingHTTPServer
import json
from threading import Thread
from types import SimpleNamespace
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from atlas_hq_api import SnapshotStore, make_handler, wire_snapshot


class AtlasHQTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.
        self.store = SnapshotStore(lambda:self.now)
        self.token = "demo-for-testing-not-a-real-service-token"
        self.server = ThreadingHTTPServer(("127.0.0.1",0),make_handler(self.store,self.token))
        self.worker = Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.worker.join,2)
        self.addCleanup(self.server.shutdown)

    def request(self,path,token=True,method="GET"):
        req=Request("http://127.0.0.1:"+str(self.server.server_port)+path,method=method)
        if token:req.add_header("Authorization","Bearer "+self.token)
        try:r=urlopen(req,timeout=2)
        except HTTPError as e:r=e
        with r:return r.status,r.headers,r.read()

    def test_auth_and_read_only(self):
        self.assertEqual(json.loads(self.request("/healthz",False)[2]),{"status":"ok"})
        self.assertEqual(self.request("/v1/status",False)[0],401)
        self.assertEqual(self.request("/v1/oracle?asset=BTC",False)[0],401)
        url="http://127.0.0.1:"+str(self.server.server_port)+"/v1/status"
        with urlopen(Request(url,headers={"X-Atlas-HQ-Service-Token":self.token}),timeout=2) as response:
            self.assertEqual(response.status,200)
        self.assertEqual(self.request("/v1/status",True)[0],200)

        status,headers,body=self.request("/v1/status")
        self.assertEqual(status,200)
        self.assertEqual(headers["Cache-Control"],"private, no-store")
        self.assertTrue(json.loads(body)["read_only"])
        self.assertEqual(self.request("/v1/oracle?asset=BTC",True,"POST")[0],405)
        self.assertEqual(self.request("/v1/oracle?asset=invalid")[0],400)

    def test_snapshot_and_independent_freshness(self):
        now=datetime.fromtimestamp(100,timezone.utc)
        term=SimpleNamespace(opened=datetime.fromtimestamp(80,timezone.utc),as_record=lambda:{"index":"BRTI"})
        body=wire_snapshot("BTC",term,[{"source_ms":99000,"price":45000}],{"probability_yes":.63},now)
        self.store.put("BTC",body)
        self.assertEqual(json.loads(self.request("/v1/oracle?asset=BTC")[2])["experimental"]["yes"],.63)
        self.now=102.9
        stale=json.loads(self.request("/v1/oracle?asset=BTC")[2])
        self.assertIsNone(stale["experimental"]["yes"])
        self.assertIsNone(stale["index"]["value"])
        self.now=104.
        self.assertEqual(self.request("/v1/oracle?asset=BTC")[0],503)
