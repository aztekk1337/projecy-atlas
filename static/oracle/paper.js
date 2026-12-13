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

function paperBuy(account, info, side, qty, now=Date.now()/1000) {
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
        status:"open"});
    account.cash -= cost;
    return null;
}

function paperSell(account, trade, info, now=Date.now()/1000) {
    if (!trade || trade.status !== "open" || info?.ticker !== trade.ticker) return "Only an active matching contract can be sold.";
    const bid = paperFresh(info, trade.side, "bid", now);
    if (bid === null) return "Live bid unavailable or stale.";
    const proceeds = paperProceeds(bid, trade.qty);
    if (proceeds < 0 && account.cash < -proceeds) return "Insufficient simulated cash for estimated exit fee.";
    trade.status="sold"; trade.exit=bid; trade.exit_fee=paperFee(bid,trade.qty);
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
        trade.status="settled"; trade.result=result.result.toUpperCase(); trade.exit=payout?1:0;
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
        "model_lean","status","exit_at","exit","exit_fee","result","pnl"];
    const csv = [fields.join(","),...account.trades.map(row=>fields.map(key=> {
        const value=String(row[key]??"");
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
        title.textContent=trade.asset+" "+trade.side+" × "+trade.qty+" @ "+paperCents(trade.entry);
        meta.textContent=trade.ticker;
        detail.append(title,meta);
        const btn=document.createElement("button");
        const ended=Date.parse(trade.close)<=Date.now();
        const bid=info?.ticker===trade.ticker?paperFresh(info,trade.side,"bid"):null;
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
        title.textContent=trade.asset+" "+trade.side+" × "+trade.qty;
        meta.textContent=(trade.status==="settled"?"Official "+trade.result:"Paper sell")+" · Oracle "+trade.oracle_call;
        detail.append(title,meta);amount.className=trade.pnl>=0?"positive":"negative";amount.textContent=paperMoney(trade.pnl);
        row.append(detail,amount);history.append(row);
    }
}

function message(state,text) { state.panel.querySelector(".paper-message").textContent=text; }

function renderPaper(shell, component) {
    const root=shell.querySelector(".atlas-paper");
    if(!root)return;
    root.hidden=!(component.data.summary && component.data.chart_type==="index");
    if(root.hidden)return;
    let state=paperStates.get(root);
    if(!state) {
        const panel=root.querySelector(".paper-pop"), fab=root.querySelector(".paper-fab");
        state={panel,component,persistent:true,account:null,pendingKey:null,resetAt:0};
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
        panel.querySelector(".paper-export").onclick=()=>paperExport(state.account);
        panel.querySelector(".paper-reset").onclick=()=>{
            if(Date.now()-state.resetAt>5000){state.resetAt=Date.now();message(state,"Tap Reset again within 5 seconds to clear this browser’s paper history.");return;}
            state.account=freshAccount();state.resetAt=0;savePaper(state);message(state,"Paper account reset.");paperRender(state);
        };
    }
    state.component=component;
    if(state.persistent)readPaper(state);
    if(paperSettle(state.account,component.data.paper_results)){savePaper(state);message(state,"Official result verified; paper account updated.");}
    const pending=[...new Set(state.account.trades.filter(t=>t.status==="open"&&Date.parse(t.close)<=Date.now())
        .map(t=>t.ticker))].sort().slice(0,16);
    const key=JSON.stringify(pending);
    if(key!==state.pendingKey){state.pendingKey=key;if(pending.length||key!=="[]"||state.sentPending)component.setStateValue("paper_pending",pending);state.sentPending=Boolean(pending.length);}
    if(!state.panel.hidden)paperRender(state);
}
