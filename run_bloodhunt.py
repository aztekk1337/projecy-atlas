import json
import os
from pathlib import Path
from bloodhunt_data import discovery,dex_quote
from bloodhunt_engine import fresh
from bloodhunt_telemetry import run_scan

def main():
    path=Path("ledger/bloodhunt.json")
    state=json.loads(path.read_text()) if path.exists() else fresh()
    pools,errors=discovery()
    result=run_scan(state,pools,errors,dex_quote)
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(state,indent=2,allow_nan=False)+"\n")
    os.replace(temp,path)
    print("Paper scan attempt:",result)

if __name__=="__main__":
    main()
