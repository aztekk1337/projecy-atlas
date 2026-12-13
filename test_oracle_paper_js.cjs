const test=require("node:test"), assert=require("node:assert/strict"), fs=require("node:fs"), vm=require("node:vm");
const ctx=vm.createContext({console});
vm.runInContext(fs.readFileSync("static/oracle/paper.js","utf8"),ctx);
const run=code=>vm.runInContext(code,ctx);
test("paper entry deducts ask and estimated fee, and rejects stale or invalid entries",()=>{
    run(`var account=freshAccount(), now=Date.now()/1000;
    var info={asset:"BTC",ticker:"KXBTC15M-TEST",contract_open:new Date((now-100)*1000).toISOString(),
      contract_close:new Date((now+100)*1000).toISOString(),strike:50000,quote_status:"Live",
      quote_time:now-1,quote_received:now-.5,yes_ask:.60,yes_bid:.58,no_ask:.42,no_bid:.40,
      probability_yes:.75,confirmed:{side:"YES"},live_lean:"YES"};`);
    assert.equal(run('paperBuy(account,info,"YES",0,now)'),"Choose 1–100 contracts.");
    assert.equal(run('paperBuy(account,{...info,quote_time:now-8},"YES",2,now)'),"Live ask unavailable or stale.");
    assert.equal(run('paperBuy(account,info,"YES",2,now)'),null);
    assert.equal(run("account.cash"),100000-124);
    assert.equal(run("account.trades[0].oracle_call"),"YES");
    assert.equal(run('paperSell(account,account.trades[0],info,now)'),null);
    assert.equal(run("account.cash"),100000-124+112);
    assert.equal(run("account.trades[0].pnl"),-12);
    assert.equal(run('paperSell(account,account.trades[0],info,now)'),"Only an active matching contract can be sold.");
});
test("official matching result settles exactly once and rejects mismatched results",()=>{
    run(`var past=Date.now()/1000-200;
    var pastInfo={...info,quote_time:past-1,quote_received:past-.5,
      contract_open:new Date((past-100)*1000).toISOString(),contract_close:new Date((past+100)*1000).toISOString()};
    var other=freshAccount();
    paperBuy(other,pastInfo,"YES",3,past);
    var result={ticker:pastInfo.ticker,asset:"BTC",target:50000,open:pastInfo.contract_open,close:pastInfo.contract_close,
      source:"Kalshi finalized market REST",result:"yes",settled_at:new Date((past+101)*1000).toISOString()};`);
    assert.equal(run("paperSettle(other,{[result.ticker]:{...result,target:50001}})"),false);
    assert.equal(run("paperSettle(other,{[result.ticker]:result})"),true);
    assert.equal(run("other.cash"),100000-186+300);
    assert.equal(run("paperSettle(other,{[result.ticker]:result})"),false);
    assert.equal(run("other.cash"),100000-186+300);
});
