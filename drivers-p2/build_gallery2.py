"""Phase 2 gallery: the real renderer (linklib.chart_render, linklib.drivers), invented/fixture figures. Run from the repo root."""
import sys
sys.path.insert(0, "/home/user/cfo-navigator")
from linklib import chart_render as cr, drivers as dv, figures as fg
from tests.test_drivers import drow, acv_split, _gm, _shift
from tests.test_answer_redesign import row
OUT = "/tmp/claude-0/s/958764367212/scratchpad/gal2"
CSS = cr.CSS + """body{font-family:'DM Sans',system-ui,sans-serif;color:#1a1a1a;margin:0;padding:24px;--ink:#1a1a1a;--ink-soft:#666;--muted:#6F6A60}
.wrap{max-width:760px}h2{font-size:16px;margin:22px 0 4px}.lbl{font-size:11px;color:#6F6A60;text-transform:uppercase;letter-spacing:.08em;margin:18px 0 4px}
.prose{font-size:15px;line-height:1.6}@media(max-width:600px){body{padding:16px}}"""
def page(n, body): open(f"{OUT}/{n}.html","w").write(f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><style>{CSS}</style><div class=wrap>{body}</div>")
show = cr.chart_html
P = lambda t: f"<p class=lbl>illustrative prose</p><p class=prose>{t}</p>"

# 1 CAC: main chart with two definition sections + ACV driver
base=dict(metric="CAC payback", unit="months")
a=[row("ha","High Alpha",period="Q2 2026",band="$20-50M",stat="median",value="11",denom="months",**base),
   row("bk","Benchmarkit",period="CY-25",band="$20-50M",stat="median",value="14",denom="months",**base)]
b=[row("mm","Mostly Metrics",period="LTM May 2026",band="$20-50M",stat="median",value="30",denom="months, (LTM S&M + COGS) / new ARR",**base)]
for r in a: r["std"]["denominator"]="months"
b[0]["std"]["denominator"]="months_gm_adjusted"
main=cr.range_spec(a+b,"$20M-$50M")
sp=dv.find_split(acv_split(),"deal_size",set()); acv=dv.spec_for(sp,"CAC payback","lower",{("std","months")})
page("1_cac","<h2>1. CAC payback at $20M-$50M: two definition sections, then what moves it</h2>"+show(main)+show(acv)+
     P("On Mostly Metrics' COGS-inclusive basis, payback rises with ACV, from 26 months under $10K to 36 months above $100K [1]."))
# 2 GM: sections + business type + size drivers
total=_gm("mm","Mostly Metrics",(66,77,88),std_denom="pct_revenue",band="$25M-$50M")+_gm("bk","Benchmarkit",(71,79,85),std_denom="pct_revenue")
sub=_gm("ha","High Alpha",(71,78,84),denom="percent of subscription revenue",std_denom="pct_subscription_revenue")+_gm("bk2","Benchmarkit 2",(None,86,None),denom="percent of subscription revenue",std_denom="pct_subscription_revenue")
gm_main=cr.range_spec(total+sub,"$20M-$50M")
types=[("horizontal",76),("security",74),("data_dev_tools",72),("gtm",70),("fintech",68),("cloud_infra",65),("marketplace_consumer",62)]
bt=[drow("mm","Mostly Metrics",v,"business_type",k,metric="Gross margin",unit="percent",denom="percent of revenue",segment=f"private, {k}") for k,v in types]
sz=[drow("mm","Mostly Metrics",v,"size_unused","x",metric="Gross margin",unit="percent",denom="percent of revenue",band=bd,period="LTM May 2026") for v,bd in ((69,"$1-5M"),(75,"$5-25M"),(77,"$25-50M"),(82,"$50M+"))]
spb=dv.spec_for(dv.find_split(list(reversed(bt)),"business_type",set()),"Gross margin","higher",set())
sps=dv.spec_for(dv.find_split(sz,"size",set()),"Gross margin","higher",set())
page("2_gm","<h2>2. Gross margin at $20M-$50M: two sections, then two drivers</h2>"+show(gm_main)+show(spb)+show(sps)+
     P("Mostly Metrics shows gross margin from 76% for horizontal SaaS and back office to 62% for marketplaces and consumer [1], and from 69% under $5M to 82% above $50M [1]."))
# 3 arrows
page("3_arrows","<h2>3. Before and after: fitted scale and the 46px minimum</h2><p class=lbl>72% to 76%</p>"+show(_shift(72,76))+"<p class=lbl>10% to 60%</p>"+show(_shift(10,60))+"<p class=lbl>40% to 41%</p>"+show(_shift(40,41)))
# 4 order
gm=dict(metric="Gross margin",denom="percent of revenue")
ic=[row("ic","ICONIQ",year="2026",period="Q3 2026",band="<$100M",stat="median",value="77",match="exact",**gm)]
mm=[row("mm","Mostly Metrics",year="2026",period="LTM May 2026",band="$25M-$50M",stat=st,value=str(v),**gm) for st,v in (("p25",66),("median",77),("top_quartile",88))]
ha=[row("ha","High Alpha",year="2025",period="Q2 2025",band="$20-50M",stat="median",value="78",**gm)]
for r in mm+ic+ha: r["std"]["metric"]="Gross margin"
page("4_order","<h2>4. Row order: the asked size bucket first, a containing band after</h2>"+show(cr.range_spec(ic+mm+ha,"$20M-$50M")))
print("ok")
