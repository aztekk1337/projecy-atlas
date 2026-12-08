"""Official TradingView display-only widget. No programmatic data extraction."""
import json
import streamlit as st
import streamlit.components.v1 as components

SYMBOLS={asset:"COINBASE:"+asset+"USD" for asset in ("BTC","ETH","SOL","XRP")}

def chart_html(asset,interval):
    symbol=SYMBOLS[asset]
    if interval not in ("1","5","15","60","D"):
        raise ValueError("Unsupported chart interval")
    settings=dict(autosize=True,symbol=symbol,interval=interval,timezone="Etc/UTC",
                  theme="dark",style="1",locale="en",allow_symbol_change=False,
                  hide_side_toolbar=True,hide_top_toolbar=False,hide_legend=False,
                  hide_volume=False,save_image=False,backgroundColor="#100912",
                  gridColor="rgba(110,45,78,0.2)",studies=[],calendar=False,
                  details=False,withdateranges=False)
    slug=symbol.replace(":","-")
    return (
        '<div class="tradingview-widget-container" style="height:100%;width:100%">'
        '<div class="tradingview-widget-container__widget" style="height:calc(100% - 32px);width:100%"></div>'
        '<div class="tradingview-widget-copyright"><a href="https://www.tradingview.com/symbols/'+slug+'/" rel="noopener nofollow" target="_blank"><span class="blue-text">'+asset+'USD chart</span></a><span class="trademark"> by TradingView</span></div>'
        '<script type="text/javascript" src="https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js" async>'
        +json.dumps(settings)+'</script></div>'
    )

def tradingview_panel(asset):
    st.markdown("#### TradingView · market chart")
    interval=st.selectbox("Chart candle interval",["1","5","15","60","D"],
                          format_func=lambda x:"Daily" if x=="D" else x+" min",
                          key="oracle_chart_interval")
    components.html('<div style="height:390px;width:100%">'+chart_html(asset,interval)+'</div>',
                    height=400,scrolling=False)
    st.caption("TradingView / Coinbase spot USD · display only; independent of the model input and Kalshi settlement index.")
    st.markdown("[Open full chart on TradingView](https://www.tradingview.com/symbols/"+SYMBOLS[asset].replace(":","-")+"/)")
