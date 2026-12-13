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

function setupAuto(){
    run(`var book=freshAccount(), t=Date.now()/1000;
      var feed={asset:"BTC",ticker:"KXBTC15M-AUTO",contract_open:new Date((t-120)*1000).toISOString(),
        contract_close:new Date((t+600)*1000).toISOString(),strike:50000,quote_status:"Live",
        quote_time:t-1,quote_received:t-.5,yes_ask:.60,yes_bid:.58,no_ask:.42,no_bid:.40,
        probability_yes:.80,forecast_time:t-1,forecast_received:t-.5,
        confirmed:{side:"YES",ticker:"KXBTC15M-AUTO",recorded_at:new Date((t-1)*1000).toISOString(),entry:.60,confidence:.80,edge:.18}};
      var auto={enabled:true,armedAt:t-2,rules:{qty:10,tp:20,sl:20,reversal:true,time:true},reversals:new Map()};
      var tick=(offset=0,extra={})=>autoCycle(book,{...feed,quote_time:t+offset-1,quote_received:t+offset-.5,
        forecast_time:t+offset-1,forecast_received:t+offset-.5,...extra},auto,t+offset);`);
}
test("auto enters only a newly locked confirmed call and never repeats a ticker",()=>{
    setupAuto();
    assert.equal(run('auto.enabled=false;tick().changed'),false);
    assert.equal(run('auto.enabled=true;tick(0,{confirmed:null}).changed'),false);
    assert.equal(run('tick(0,{quote_time:t-8}).changed'),false);
    assert.equal(run('tick(0,{yes_ask:.65}).changed'),false);
    assert.equal(run('tick(0,{confirmed:{...feed.confirmed,confidence:.63}}).changed'),false);
    assert.equal(run('auto.armedAt=t;tick().changed'),false);
    assert.equal(run('auto.armedAt=t-2;tick().changed'),true);
    assert.equal(run('book.trades[0].mode'),"auto");
    assert.equal(run('book.trades[0].qty'),10);
    assert.equal(run('tick().changed'),false);
    assert.equal(run('tick(1,{yes_bid:.80,yes_ask:.81}).changed'),true);
    assert.equal(run('book.trades[0].exit_reason'),"take profit");
    assert.equal(run('tick(2).changed'),false);
    assert.equal(run('book.trades.length'),1);
});
test("auto exit honors fresh quotes, stop loss and time exit",()=>{
    setupAuto();
    assert.equal(run('tick().changed'),true);
    assert.equal(run('tick(1,{yes_bid:.40,quote_time:t-9}).changed'),false);
    assert.equal(run('tick(2,{yes_bid:.40}).changed'),true);
    assert.equal(run('book.trades[0].exit_reason'),"stop loss");
    setupAuto();
    assert.equal(run('tick().changed'),true);
    assert.equal(run('tick(541).changed'),true);
    assert.equal(run('book.trades[0].exit_reason'),"60s pre-close");
});
test("reversal requires fresh distinct observations over five seconds",()=>{
    setupAuto();
    assert.equal(run('tick().changed'),true);
    assert.equal(run('tick(1,{probability_yes:.35}).changed'),false);
    assert.equal(run('tick(2,{probability_yes:.35,forecast_time:t}).changed'),false);
    assert.equal(run('tick(3,{probability_yes:.35}).changed'),false);
    assert.equal(run('tick(4,{probability_yes:.35,forecast_time:t-10}).changed'),false);
    assert.equal(run('tick(5,{probability_yes:.35}).changed'),false);
    assert.equal(run('tick(7,{probability_yes:.35}).changed'),false);
    assert.equal(run('tick(10,{probability_yes:.35}).changed'),true);
    assert.equal(run('book.trades[0].exit_reason'),"sustained forecast reversal");
});
test("manual trades are not closed by auto rules",()=>{
    setupAuto();
    assert.equal(run('paperBuy(book,feed,"YES",10,t)'),null);
    assert.equal(run('tick(1,{yes_bid:.40}).changed'),false);
    assert.equal(run('book.trades[0].status'),"open");
});
