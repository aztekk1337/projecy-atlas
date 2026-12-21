const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict');
const elements=new Map();
function element(name) {
 return {name,style:{},dataset:{},children:[],events:{}, hidden:false,textContent:'',isConnected:true,
  querySelector: q=>get(q),querySelectorAll: ()=>[],addEventListener(k,cb){this.events[k]=cb},
  setAttribute(k,v){this[k]=v}, getRootNode:()=>({host:null}),closest:()=>null,
  classList:{_set:new Set(),contains(x){return this._set.has(x)},toggle(x,b){if(b)this._set.add(x);else this._set.delete(x)}}};
}
function get(q){if(!elements.has(q))elements.set(q,element(q));return elements.get(q)}
const ts={fitContent(){this.fits=(this.fits||0)+1},setVisibleRange(r){this.range=r},getVisibleRange(){return this.range},getVisibleLogicalRange(){return this.logical}, scrollToRealTime(){this.live=(this.live||0)+1},applyOptions(o){this.opts=o},setVisibleLogicalRange(r){this.logical=r}};
const chart={series:[],timeScale:()=>ts,removeSeries(s){this.series=this.series.filter(x=>x!==s)},addSeries(type,options){const s={type,options,bars:[],lines:[],updates:0,setData(b){this.bars=b.slice()},update(b){this.updates++;this.bars=this.bars.filter(x=>x.time!==b.time).concat(b).sort((a,b)=>a.time-b.time)},createPriceLine(o){let l={opts:o,applyOptions(next){Object.assign(this.opts,next)}};this.lines.push(l);return l},removePriceLine(l){this.lines=this.lines.filter(x=>x!==l)},applyOptions(o){Object.assign(this.options,o)}};this.series.push(s);return s},remove(){}};
const api={createChart:()=>chart,AreaSeries:'area',CandlestickSeries:'candles',CrosshairMode:{Normal:0},LineStyle:{Dashed:2,Dotted:1},LastPriceAnimationMode:{OnDataUpdate:2},createSeriesMarkers:()=>({setMarkers(m){this.markers=m},detach(){}})};
const document={addEventListener(){},removeEventListener(){},body:{}};
const sandbox={console,Date,Intl,AbortController,window:{LightweightCharts:api},document,MutationObserver:class{observe(){}disconnect(){}}};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(require('node:path').join(__dirname, '..', 'static', 'oracle', 'paper.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(require('node:path').join(__dirname, '..', 'static', 'oracle', 'terminal.js'),'utf8').replace('export async function','async function')+'\nthis.test={renderTerminal,indexBars,states,paperStates,marketPoint,chartHistory}',sandbox);
const {renderTerminal,indexBars,states,paperStates,marketPoint,chartHistory}=sandbox.test;
const json=o=>JSON.parse(JSON.stringify(o));
(async()=>{
 assert.deepEqual(json(indexBars([{time:100,close:6},{time:101,close:9},{time:103,close:4},{time:112,close:8}],'candles')),[{time:100,open:6,high:9,low:4,close:4},{time:110,open:8,high:8,low:8,close:8}]);
 assert.deepEqual(json(indexBars([{time:100,close:6},{time:109,close:9}],'area')),[{time:100,value:6},{time:101},{time:109,value:9}]);
 const parentElement={querySelector:get};
 const data={asset:'BTCUSD',chart_type:'index',range:180,precision:2,seconds_visible:true,status:'Live',received:100,trade_time:Date.now()/1000,price:48035.46,target:{id:'a',price:48054.55},bars:[{time:100,close:48035.46},{time:102,close:48040}],markers:[{time:100,shape:'circle'}]};
 await renderTerminal({parentElement,data});
 const state=states.get(get('.oracle-terminal-chart')).chart;
 assert.equal(state.series.type,'area');
 assert.equal(state.series.lines.length,2);
 assert.equal(state.series.options.lastValueVisible,false);
 assert.equal(get('.oracle-terminal-price').textContent,'$48,035.46');
 assert.equal(get('.oracle-terminal-delta').textContent,'$19.09 below target');
 assert.equal(get('.oracle-terminal-status').textContent,'● LIVE');
 const series=state.series;
 get('.oracle-terminal-chart').events.wheel({});
 assert.equal(state.following,false);
 ts.logical={from:0,to:1};
 const held={...ts.logical};

 data.bars.push({time:103,close:48044});data.price=48044;data.received++;
 await renderTerminal({parentElement,data});
 assert.equal(state.series,series);assert.equal(series.updates,1);
 assert.deepEqual(ts.logical,held);
 assert.equal(state.following,false);
 get('.oracle-terminal-live').events.click();
 assert.equal(ts.live,1);
 assert.equal(state.following,true);
 const quote={quote_status:'Live',quote_time:103,quote_received:104,server_time:105,yes_bid:.59,yes_ask:.61};
 assert.equal(marketPoint({summary:quote},'yes').price,.6);
 assert.equal(marketPoint({summary:{...quote,quote_received:106}},'yes'),null);
 paperStates.set(get('.atlas-paper'), {account:{trades:[
   {ticker:'a',side:'YES',at:new Date(102000).toISOString(),status:'sold',exit_at:new Date(103000).toISOString()},
   {ticker:'other',side:'NO',at:new Date(102000).toISOString(),status:'open'}
 ]}});
 await renderTerminal({parentElement,data});
 assert.deepEqual(json(state.markerLayer.markers.map(m=>m.text).filter(Boolean)),['Paper YES entry','Paper exit']);
 paperStates.delete(get('.atlas-paper'));
 assert.equal(get('.oracle-terminal-price').textContent,'$48,044.00');
 get('.oracle-terminal-ranges').events.click({target:{closest:()=>({dataset:{range:'60'}})}});
 assert.equal(ts.range.to,103);
 get('.oracle-terminal-modes').events.click({target:{closest:()=>({dataset:{mode:'candles'}})}});
 assert.equal(state.series.type,'candles');assert.equal(chart.series.length,1);
 assert.deepEqual(json(state.series.bars),[{time:100,open:48035.46,high:48044,low:48035.46,close:48044}]);
 assert.deepEqual(json(state.markerLayer.markers),[{time:100,shape:'circle'}]);
 data.status='Stale';await renderTerminal({parentElement,data});assert.equal(state.series.lines.length,1);
 assert.equal(get('.oracle-terminal-status').textContent,'Stale');
 get('.oracle-terminal-expand').events.click();assert(get('.oracle-terminal-shell').classList.contains('is-expanded'));
 get('.oracle-terminal-expand').events.click();assert(!get('.oracle-terminal-shell').classList.contains('is-expanded'));
 data.chart_type='trade';data.asset='ETH';data.target=null;data.bars=[{time:100,open:4,high:5,low:3,close:5}];data.price=null;
 await renderTerminal({parentElement,data});assert(get('.oracle-terminal-modes').hidden);assert.equal(state.series.options.lastValueVisible,true);
 assert.equal(get('.oracle-terminal-error').textContent,'');

 // Simulate a phone-width chart and the clustered warnings seen in production.
 ts.timeToCoordinate=t=>3*(t-100);
 const packed={asset:'BRTI',chart_type:'index',target:{id:'clustered',price:12},bars:Array.from(
   {length:96},(_,i)=>({time:i+100,close:i+9})),overlays:{reversals:[
   {time:106,event:'warning',side:'YES',text:'Potential NO-to-YES reversal'},
   {time:107,event:'cancelled',side:'NO',text:'NO dominant'},
   {time:108,event:'warning',side:'YES',text:'Potential NO-to-YES reversal'},
   {time:109,event:'confirmed',side:'YES',text:'Confirmed forecast flip to YES'},
   {time:110,event:'warning',side:'NO',text:'Potential YES-to-NO reversal'},
   {time:133,event:'warning',side:'NO',text:'Potential YES-to-NO reversal'}
 ]}};
 state.choice='area';
 await renderTerminal({parentElement,data:packed});
 let marks=state.markerLayer.markers;
 assert.deepEqual(json(marks.map(m=>[m.time,m.shape,m.text??null])),[[109,'circle',null],[133,'circle',null]]);
 state.crosshair({time:109});
 assert.match(get('.oracle-reversal-detail').textContent,/Confirmed forecast flip to YES/);
 state.choice='candles';
 await renderTerminal({parentElement,data:packed});
 assert.deepEqual(json(state.markerLayer.markers.map(m=>m.time)),[100,130]);
 state.overlays.reversal=false;
 await renderTerminal({parentElement,data:packed});
 assert.equal(state.markerLayer.markers.length,0);
 assert(get('.oracle-reversal-detail').hidden);

 for(let i=0;i<5;i++) await renderTerminal({parentElement,data:{...data,chart_type:'index',target:{id:'c'+i,price:10}}});
 assert.equal(chartHistory.size,3);
 console.log('Passed index conversion, gap handling, candle aggregation, target and live price labels, incremental updates, controls, marker mapping, stale state, and existing candle fallback.');
})().catch(e=>{console.error(e);process.exitCode=1});
