/* Isolated, browser-local simulation. No real orders or credentials. */
const paperStates = new WeakMap();
const PAPER_KEY = "atlas-oracle-paper-v1";
const PAPER_START = 100000; // integer cents
const PAPER_MAX = 1000;
const paperMoney = cents => new Intl.NumberFormat("en-US", {style:"currency", currency:"USD"}).format(cents / 100);
const paperCents = p => Number.isFinite(p) ? (p * 100).toFixed(1) + "¢" : "—";
const paperFee = (p, qty) => Math.ceil(7 * qty * p * (1-p) - 1e-9);
const paperCost = (p, qty) => Math.ceil(p * qty * 100 - 1e-9) + paperFee(p, qty);
const paperProceeds = (p, qty) => Math.floor(p * qty * 100 + 1e-9) - paperFee(p, qty);
const freshAccount = () => ({version:1, cash:PAPER_START, trades:[]});

function paperFresh(info, side, kind, now=Date.now()/1000) {
    if (!info || info.quote_status !== "Live" || !info.ticker || !info.contract_close ||
        !(Date.parse(info.contract_close)/1000 > now) ||
        !Number.isFinite(info.quote_time) || !Number.isFinite(info.quote_received) ||
        !(now-3 <= info.quote_time && info.quote_time <= info.quote_received && info.quote_received <= now)) return null;
    const p = info[side.toLowerCase() + "_" + kind];
    return Number.isFinite(p) && p > 0 && p < 1 ? p : null;
}

function paperBuy(account, info, side, qty, now=Date.now()/1000, mode="manual", rules=null) {
    if (!["YES","NO"].includes(side)) return "Invalid side.";
    if (!Number.isFinite(info?.strike) || !Number.isFinite(Date.parse(info?.contract_open))) return "Verified contract terms unavailable.";
    const ask = paperFresh(info, side, "ask", now);
    if (ask === null) return "Live ask unavailable or stale.";
    if (!["YES","NO"].includes(side) || !Number.isInteger(qty) || qty < 1 || qty > 100) return "Choose 1–100 contracts.";
    if (account.trades.length >= PAPER_MAX) return "History limit reached. Export then reset if desired.";
    const open = account.trades.filter(x=>x.status==="open");
    if (open.length >= 32 || new Set([...open.map(x=>x.ticker),info.ticker]).size > 16) return "Open-position limit reached.";
    const cost = paperCost(ask, qty);
    if (account.cash < cost) return "Insufficient simulated cash.";
    account.trades.push({id:globalThis.crypto?.randomUUID?.() || String(now)+"-"+Math.random(), ticker:info.ticker,
        asset:info.asset, target:info.strike, close:info.contract_close, open:info.contract_open,
        side, qty, entry:ask, entry_fee:paperFee(ask,qty), cost, at:new Date(now*1000).toISOString(),
        quote_at:new Date(info.quote_time*1000).toISOString(), probability_yes:info.probability_yes,
        oracle_call:info.confirmed?.side || info.confirmed?.label || "WAITING", model_lean:info.live_lean,
        mode, auto_rules:mode==="auto"?{...rules}:null, oracle_locked_at:info.confirmed?.recorded_at||null,
        oracle_locked_confidence:info.confirmed?.confidence??null, oracle_locked_edge:info.confirmed?.edge??null,
        status:"open"});
    account.cash -= cost;
    return null;
}

function paperSell(account, trade, info, now=Date.now()/1000, reason="manual") {
    if (!trade || trade.status !== "open" || info?.ticker !== trade.ticker) return "Only an active matching contract can be sold.";
    const bid = paperFresh(info, trade.side, "bid", now);
    if (bid === null) return "Live bid unavailable or stale.";
    const proceeds = paperProceeds(bid, trade.qty);
    if (proceeds < 0 && account.cash < -proceeds) return "Insufficient simulated cash for estimated exit fee.";
    trade.status="sold"; trade.exit_reason=reason; trade.exit=bid; trade.exit_fee=paperFee(bid,trade.qty);
    trade.pnl=proceeds-trade.cost; trade.exit_at=new Date(now*1000).toISOString();
    account.cash+=proceeds;
    return null;
}

function paperSettle(account, results) {
    let changed=false;
    for (const trade of account.trades) {
        if (trade.status !== "open") continue;
        const result = results?.[trade.ticker];
        if (!result || result.source !== "Kalshi finalized market REST" || result.ticker !== trade.ticker ||
            result.asset !== trade.asset || Date.parse(result.close) !== Date.parse(trade.close) ||
            Date.parse(result.open) !== Date.parse(trade.open) || Number(result.target) !== trade.target ||
            !["yes","no"].includes(result.result) || !Number.isFinite(Date.parse(result.settled_at)) ||
            Date.parse(result.settled_at) < Date.parse(trade.close) || Date.parse(trade.close) > Date.now()) continue;
        const payout=trade.side.toLowerCase()===result.result ? 100*trade.qty : 0;
        trade.status="settled"; trade.exit_reason="official settlement"; trade.result=result.result.toUpperCase(); trade.exit=payout?1:0;
        trade.exit_fee=0; trade.exit_at=result.settled_at; trade.pnl=payout-trade.cost;
        account.cash+=payout; changed=true;
    }
    return changed;
}

function readPaper(state) {
    try {
        const raw=window.localStorage.getItem(PAPER_KEY);
        if (raw) {
            const saved=JSON.parse(raw);
            if (saved.version!==1 || !Number.isSafeInteger(saved.cash) || saved.cash<0 ||
                !Array.isArray(saved.trades) || saved.trades.length>PAPER_MAX) throw new Error("Invalid paper account");
            state.account=saved;
        }
        else state.account=freshAccount();
        state.persistent=true;
    } catch {
        state.persistent=false;
        if (!state.account) state.account=freshAccount();
    }
}

function savePaper(state) {
    try {
        window.localStorage.setItem(PAPER_KEY,JSON.stringify(state.account));
        state.persistent=true;
    } catch { state.persistent=false; }
}

function paperExport(account) {
    const fields=["ticker","asset","side","qty","at","quote_at","entry","entry_fee","cost","probability_yes","oracle_call",
        "model_lean","mode","oracle_locked_at","oracle_locked_confidence","oracle_locked_edge","auto_rules","status","exit_reason","exit_at","exit","exit_fee","result","pnl"];
    const csv = [fields.join(","),...account.trades.map(row=>fields.map(key=> {
        const value=key==="auto_rules"&&row[key]?JSON.stringify(row[key]):String(row[key]??"");
        // Also guard against spreadsheet formula interpretation.
        return '"'+(/^[=+@]/.test(value)||(/^-/ .test(value)&&!Number.isFinite(Number(value)))?"'":"")+value.replaceAll('"','""')+'"';
    }).join(","))].join("\n");
    const url=URL.createObjectURL(new Blob([csv],{type:"text/csv;charset=utf-8"}));
    const a=document.createElement("a"); a.href=url; a.download="atlas-paper-trades.csv";
    a.click(); setTimeout(()=>URL.revokeObjectURL(url),1000);
}

function paperRender(state) {
    const {panel, account, component}=state;
    const info=component.data.summary;
    const el=key=>panel.querySelector('[data-paper="'+key+'"]');
    const put=(key,value)=>{el(key).textContent=value;};
    const qty=Number(panel.querySelector(".paper-qty input").value);
    const yes=paperFresh(info,"YES","ask"), no=paperFresh(info,"NO","ask");
    const open=account.trades.filter(t=>t.status==="open");
    const closed=account.trades.filter(t=>t.status!=="open");
    const pnl=closed.reduce((sum,t)=>sum+t.pnl,0);
    put("cash",paperMoney(account.cash)); put("pnl",paperMoney(pnl));
    el("pnl").className=pnl>=0?"positive":"negative";
    put("market",info?.ticker||"Waiting for market");
    put("call",info?.confirmed?.side ? "Oracle "+info.confirmed.side : info?.confirmed?.label||"Waiting");
    put("yes",paperCents(yes)); put("no",paperCents(no));
    const quantityOk=Number.isInteger(qty)&&qty>=1&&qty<=100;
    for(const button of panel.querySelectorAll("[data-buy]")) {
        const price=button.dataset.buy==="YES"?yes:no;
        button.disabled=!quantityOk||price===null||account.cash<paperCost(price,qty);
    }
    put("cost",quantityOk&&(yes!==null||no!==null)?
        "Est. cost incl. fee · YES "+(yes===null?"—":paperMoney(paperCost(yes,qty)))+
        " / NO "+(no===null?"—":paperMoney(paperCost(no,qty))):
        "Waiting for a fresh quote · quantity 1–100");
    put("count",String(open.length));
    put("wins",closed.length?closed.filter(t=>t.pnl>0).length+"/"+closed.length+" profitable":"—");
    put("storage",state.persistent?"Saved in this browser":"Memory only · export before leaving");
    const positions=panel.querySelector(".paper-positions"), history=panel.querySelector(".paper-history");
    positions.replaceChildren(); history.replaceChildren();
    function empty(host,message){const node=document.createElement("div");node.className="paper-empty";node.textContent=message;host.append(node);}
    if(!open.length)empty(positions,"No open paper positions.");
    for (const trade of open) {
        const row=document.createElement("div");row.className="paper-row";
        const detail=document.createElement("div"), title=document.createElement("strong"), meta=document.createElement("small");
        title.textContent=(trade.mode==="auto"?"AUTO · ":"")+trade.asset+" "+trade.side+" × "+trade.qty+" @ "+paperCents(trade.entry);
        meta.textContent=trade.ticker;
        detail.append(title,meta);
        const btn=document.createElement("button");
        const ended=Date.parse(trade.close)<=Date.now();
        const bid=info?.ticker===trade.ticker?paperFresh(info,trade.side,"bid"):null;
        if(bid!==null){const net=paperProceeds(bid,trade.qty)-trade.cost;meta.textContent+=" · Est. net "+paperMoney(net)+" ("+(net/trade.cost*100).toFixed(1)+"%)";}
        btn.textContent=ended?"Pending result":bid===null?"Sell unavailable":"Sell "+paperCents(bid);
        btn.disabled=ended||bid===null;
        btn.onclick=()=>{if(state.persistent)readPaper(state);const current=state.account.trades.find(x=>x.id===trade.id);
            const err=paperSell(state.account,current,state.component.data.summary);
            message(state,err||"Simulated position sold.");if(!err)savePaper(state);paperRender(state);};
        row.append(detail,btn);positions.append(row);
    }
    if(!closed.length)empty(history,"Official results appear after settlement.");
    for(const trade of closed.slice(-6).reverse()) {
        const row=document.createElement("div");row.className="paper-row";
        const detail=document.createElement("div"),title=document.createElement("strong"),meta=document.createElement("small"),amount=document.createElement("strong");
        title.textContent=(trade.mode==="auto"?"AUTO · ":"")+trade.asset+" "+trade.side+" × "+trade.qty;
        meta.textContent=(trade.status==="settled"?"Official "+trade.result:trade.exit_reason||"Paper sell")+" · Oracle "+trade.oracle_call;
        detail.append(title,meta);amount.className=trade.pnl>=0?"positive":"negative";amount.textContent=paperMoney(trade.pnl);
        row.append(detail,amount);history.append(row);
    }
}

function message(state,text) { state.panel.querySelector(".paper-message").textContent=text; }


// Paper-only rules. All thresholds are experimental, not a validated trading strategy.
function autoEntry(account, info, auto, now) {
    const call=info?.confirmed;
    if(info?.asset!=="BTC")return "Switch to BTC to follow confirmed calls.";
    if(!call||!["YES","NO"].includes(call.side)||call.ticker!==info.ticker)return "Waiting for a new confirmed call.";
    const lockedAt=Date.parse(call.recorded_at)/1000;
    if(!Number.isFinite(lockedAt)||lockedAt<auto.armedAt||lockedAt>now||now-lockedAt>30)
        return "Call is older than this auto session or entry window.";
    if(Date.parse(info.contract_close)/1000-now<300)return "Entry window closed.";
    if(account.trades.some(t=>t.ticker===info.ticker))return "Already traded this contract.";
    const ask=paperFresh(info,call.side,"ask",now);
    const bid=paperFresh(info,call.side,"bid",now);
    if(ask===null||bid===null||ask<bid||ask-bid>.10+1e-9)return "Waiting for a fresh, narrow quote.";
    if(!Number.isFinite(call.entry)||ask>call.entry+.02+1e-9)return "Skipped: ask above locked price tolerance.";
    if(!Number.isFinite(call.confidence)||call.confidence<.65||call.confidence>1||
       call.confidence-paperCost(ask,auto.rules.qty)/(100*auto.rules.qty)<.03-1e-9)
        return "Skipped: estimated edge insufficient after fees.";
    const error=paperBuy(account,info,call.side,auto.rules.qty,now,"auto",auto.rules);
    return error||null;
}

function autoExit(trade, info, auto, now) {
    if(trade.mode!=="auto"||trade.status!=="open"||trade.ticker!==info?.ticker||!trade.auto_rules)return null;
    const rules=trade.auto_rules, bid=paperFresh(info,trade.side,"bid",now);
    if(bid===null){auto.reversals.delete(trade.id);return null;}
    const gain=(paperProceeds(bid,trade.qty)-trade.cost)/trade.cost;
    if(gain>=rules.tp/100)return "take profit";
    if(gain<=-rules.sl/100)return "stop loss";
    if(rules.time&&Date.parse(trade.close)/1000-now<=60)return "60s pre-close";
    const p=info.probability_yes, at=info.forecast_time, received=info.forecast_received;
    const against=Number.isFinite(p)&&p>=0&&p<=1&&(trade.side==="YES"?p:1-p)<=.40;
    if(!rules.reversal||!against||!Number.isFinite(at)||!Number.isFinite(received)||
       !(now-3<=at&&at<=received&&received<=now)){auto.reversals.delete(trade.id);return null;}
    const previous=auto.reversals.get(trade.id);
    if(!previous||at<previous.last||at-previous.last>3){auto.reversals.set(trade.id,{first:at,last:at,count:1});return null;}
    if(at>previous.last){previous.last=at;previous.count++;}
    if(previous.last-previous.first>=5&&previous.count>=3)return "sustained forecast reversal";
    return null;
}

function autoCycle(account, info, auto, now=Date.now()/1000) {
    if(!auto.enabled)return {changed:false,status:"OFF"};
    let changed=false, status="";
    for(const trade of account.trades){
        const reason=autoExit(trade,info,auto,now);
        if(reason){
            const error=paperSell(account,trade,info,now,reason);
            if(!error){changed=true;status="Auto exit · "+reason;auto.reversals.delete(trade.id);}
            else status=error;
        }
    }
    const entry=autoEntry(account,info,auto,now);
    if(entry===null){changed=true;status="Auto entry · "+info.confirmed.side+" × "+auto.rules.qty;}
    return {changed,status:status||entry};
}

function autoUi(state) {
    const button=state.panel.querySelector(".paper-auto-toggle"), fab=state.panel.parentElement.querySelector(".paper-fab");
    button.textContent=state.auto.enabled?"Stop auto":"Start auto";
    button.setAttribute("aria-pressed",String(state.auto.enabled));
    fab.dataset.auto=String(state.auto.enabled);
    fab.querySelector('[data-paper="launcher"]').textContent=state.auto.enabled?"Auto ON":"Paper";
    for(const input of state.panel.querySelectorAll(".paper-auto input"))input.disabled=state.auto.enabled;
    const label=state.panel.querySelector('[data-paper="auto-status"]');
    label.textContent=state.auto.status;label.classList.toggle("armed",state.auto.enabled);
}

function disarmAuto(state, reason) {
    state.auto.enabled=false;state.auto.status=reason;state.auto.reversals.clear();autoUi(state);
}

function autoTick(state) {
    if(!state.auto.enabled||state.autoBusy)return;
    if(document.hidden){disarmAuto(state,"OFF · Tab hidden. Re-enable when ready.");return;}
    if(state.component.data.summary?.asset!=="BTC"){disarmAuto(state,"OFF · Return to BTC to re-enable.");return;}
    if(!state.persistent||!navigator.locks?.request){disarmAuto(state,"OFF · Persistent browser storage and locking required.");return;}
    state.autoBusy=true;
    navigator.locks.request("atlas-paper-auto", {ifAvailable:true}, lock=>{
        if(!lock||!state.auto.enabled||document.hidden)return;
        readPaper(state);
        if(!state.persistent){disarmAuto(state,"OFF · Browser storage unavailable.");return;}
        const update=autoCycle(state.account,state.component.data.summary,state.auto);
        if(update.changed){savePaper(state);message(state,update.status);}
        if(!state.persistent){disarmAuto(state,"OFF · Unable to save paper account.");return;}
        state.auto.status=update.status;
        autoUi(state);
        if(update.changed&&!state.panel.hidden)paperRender(state);
    }).catch(()=>disarmAuto(state,"OFF · Auto execution unavailable.")).finally(()=>{state.autoBusy=false;});
}

function renderPaper(shell, component) {
    const root=shell.querySelector(".atlas-paper");
    if(!root)return;
    root.hidden=!(component.data.summary && component.data.chart_type==="index");
    if(root.hidden)return;
    let state=paperStates.get(root);
    if(!state) {
        const panel=root.querySelector(".paper-pop"), fab=root.querySelector(".paper-fab");
        state={panel,component,persistent:true,account:null,pendingKey:null,resetAt:0,autoBusy:false,
            auto:{enabled:false,armedAt:0,rules:null,reversals:new Map(),status:"OFF · Enable while the chart is open."}};
        readPaper(state);
        paperStates.set(root,state);
        const toggle=open=>{panel.hidden=!open;fab.setAttribute("aria-expanded",String(open));if(open)paperRender(state);};
        fab.onclick=()=>toggle(panel.hidden);
        panel.querySelector(".paper-close").onclick=()=>toggle(false);
        panel.querySelector(".paper-qty input").oninput=()=>paperRender(state);
        for(const button of panel.querySelectorAll("[data-buy]"))button.onclick=()=>{
            if(state.persistent)readPaper(state);
            const qty=Number(panel.querySelector(".paper-qty input").value);
            const error=paperBuy(state.account,state.component.data.summary,button.dataset.buy,qty);
            message(state,error||"Simulated position opened.");if(!error)savePaper(state);paperRender(state);
        };
        panel.querySelector(".paper-auto-toggle").onclick=()=>{
            if(state.auto.enabled){disarmAuto(state,"OFF · Open trades may be sold manually or settle.");return;}
            if(state.component.data.summary?.asset!=="BTC"){disarmAuto(state,"OFF · Auto paper is available on BTC.");return;}
            if(!state.persistent||!navigator.locks?.request||document.hidden){disarmAuto(state,"OFF · Visible tab, persistent storage and browser locking required.");return;}
            const value=cls=>Number(panel.querySelector(cls).value);
            const qty=value(".paper-auto-qty"),tp=value(".paper-auto-tp"),sl=value(".paper-auto-sl");
            if(!Number.isInteger(qty)||qty<1||qty>100||!Number.isFinite(tp)||tp<1||tp>500||
               !Number.isFinite(sl)||sl<1||sl>100){message(state,"Check auto quantity and profit/loss percentages.");return;}
            state.auto={enabled:true,armedAt:Date.now()/1000,rules:{qty,tp,sl,
                reversal:panel.querySelector(".paper-auto-reversal").checked,
                time:panel.querySelector(".paper-auto-time").checked},reversals:new Map(),status:"ARMED · Waiting for a new confirmed BTC call."};
            autoUi(state);message(state,"Auto paper armed. No real orders.");
        };
        document.addEventListener("visibilitychange",function onVisibility(){
            if(!root.isConnected){document.removeEventListener("visibilitychange",onVisibility);return;}
            if(document.hidden&&state.auto.enabled)disarmAuto(state,"OFF · Tab hidden. Re-enable when ready.");
        });
        panel.querySelector(".paper-export").onclick=()=>paperExport(state.account);
        panel.querySelector(".paper-reset").onclick=()=>{
            if(Date.now()-state.resetAt>5000){state.resetAt=Date.now();message(state,"Tap Reset again within 5 seconds to clear this browser’s paper history.");return;}
            disarmAuto(state,"OFF · Account reset.");state.account=freshAccount();state.resetAt=0;savePaper(state);message(state,"Paper account reset.");paperRender(state);
        };
    }
    state.component=component;
    if(state.persistent)readPaper(state);
    if(paperSettle(state.account,component.data.paper_results)){savePaper(state);message(state,"Official result verified; paper account updated.");}
    const pending=[...new Set(state.account.trades.filter(t=>t.status==="open"&&Date.parse(t.close)<=Date.now())
        .map(t=>t.ticker))].sort().slice(0,16);
    const key=JSON.stringify(pending);
    if(key!==state.pendingKey){state.pendingKey=key;if(pending.length||key!=="[]"||state.sentPending)component.setStateValue("paper_pending",pending);state.sentPending=Boolean(pending.length);}
    autoTick(state);
    if(!state.panel.hidden)paperRender(state);
}
