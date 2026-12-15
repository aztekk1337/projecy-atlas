"""BLOODHUNT: public, read-only DEX pool research; no wallet or signing."""
import json
import math
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.parse import quote

NETWORKS = {"solana":"solana", "eth":"ethereum", "base":"base"}
API = "https://api.geckoterminal.com/api/v2"
DEX = "https://api.dexscreener.com/latest/dex/pairs"
MAX_REQUESTS = 8

def number(value):
    try:
        v = float(value)
        return v if math.isfinite(v) else None
    except (ValueError, TypeError, OverflowError):
        return None

def get(url, timeout=12):
    req = Request(url, headers={"Accept":"application/json", "User-Agent":"AtlasBloodhunt/1.0"})
    with urlopen(req, timeout=timeout) as response:
        return json.loads(response.read(2_000_000))

def address_equal(network, a, b):
    if not isinstance(a,str) or not isinstance(b,str):
        return False
    return a == b if network == "solana" else a.lower() == b.lower()

def normalize(pool, now):
    a = pool["attributes"]
    network = pool["id"].split("_",1)[0]
    if network not in NETWORKS:
        return None
    address = a["address"]
    token = pool["relationships"]["base_token"]["data"]["id"].split("_",1)[1]
    if not address or not token:
        return None
    created = datetime.fromisoformat(a["pool_created_at"].replace("Z","+00:00"))
    age = (now-created).total_seconds()/60
    tx = a.get("transactions",{}).get("h1",{})
    return {"id":network+":"+address,"network":network,"address":address,"token":token,
            "name":str(a.get("name","Unknown"))[:100],"age_minutes":age,
            "price":number(a.get("base_token_price_usd")),"liquidity":number(a.get("reserve_in_usd")),
            "volume":number(a.get("volume_usd",{}).get("h1")),
            "momentum":number(a.get("price_change_percentage",{}).get("h1")),
            "buys":number(tx.get("buys")),"sells":number(tx.get("sells")),
            "observed":now.isoformat()}

def discovery():
    now = datetime.now(timezone.utc)
    pools = {}
    errors = []
    for endpoint in ("new_pools","trending_pools"):
        try:
            data = get(API+"/networks/"+endpoint).get("data",[])
            for row in data:
                try:
                    p = normalize(row,now)
                    if p:
                        pools[p["id"]]=p
                except (KeyError, ValueError, TypeError, AttributeError, IndexError):
                    continue
        except Exception as exc:
            errors.append(endpoint+": "+type(exc).__name__)
    return sorted(pools.values(),key=lambda p: p["liquidity"] or 0,reverse=True), errors

def dex_quote(pool, *, timeout=12):
    """Check identity, USD price and liquidity using a second public provider."""
    try:
        network = pool["network"]
        address = pool["address"]
        response = get(DEX+"/"+NETWORKS[network]+"/"+quote(address,safe=""), timeout=timeout)
        for p in response.get("pairs") or []:
            if p.get("chainId") != NETWORKS[network] or not address_equal(network,p.get("pairAddress"),address):
                continue
            if not address_equal(network,p.get("baseToken",{}).get("address"),pool["token"]):
                continue
            price = number(p.get("priceUsd"))
            liquidity = number((p.get("liquidity") or {}).get("usd"))
            sells = number((p.get("txns") or {}).get("h1",{}).get("sells"))
            if price is None or price <= 0 or liquidity is None or liquidity < 0:
                return None
            return {"price":price,"liquidity":liquidity,"sells":sells,
                    "sells_m5":number(((p.get("txns") or {}).get("m5") or {}).get("sells")),
                    "move_m5":number((p.get("priceChange") or {}).get("m5")),
                    "observed":datetime.now(timezone.utc).isoformat()}
    except Exception:
        pass
    return None
