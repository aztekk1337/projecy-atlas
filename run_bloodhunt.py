import json
import os
from pathlib import Path
from bloodhunt_data import discovery,dex_quote
from bloodhunt_engine import fresh,step,screen

def main():
    path=Path("ledger/bloodhunt.json")
    state=json.loads(path.read_text()) if path.exists() else fresh()
    pools,errors=discovery()
    if not pools and not state["positions"]:
        raise RuntimeError("Discovery returned no pools: "+str(errors))
    step(state,pools,dex_quote)
    state["candidates"]=[{**p,"screen":screen(p)} for p in pools[:40]]
    state["feed_errors"]=errors
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(state,indent=2,allow_nan=False)+"\n")
    os.replace(temp,path)
    print("Completed paper scan; decisions:",state["decisions"])

if __name__=="__main__":
    main()
