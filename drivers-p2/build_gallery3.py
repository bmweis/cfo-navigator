"""Addendum gallery: Benchmarkit ACV split (printed bands, older edition, matching definition) and arrows with a minimum span."""
import sys
sys.path.insert(0, "/home/user/cfo-navigator")
from linklib import chart_render as cr, drivers as dv
from tests.test_drivers import acv_split, bm_split, _shift
from tests.test_answer_redesign import row
OUT = "/tmp/claude-0/s/958764367212/scratchpad/gal3"
CSS = cr.CSS + """body{font-family:'DM Sans',system-ui,sans-serif;color:#1a1a1a;margin:0;padding:24px;--ink:#1a1a1a;--ink-soft:#666;--muted:#6F6A60}
.wrap{max-width:760px}h2{font-size:16px;margin:22px 0 4px}.lbl{font-size:11px;color:#6F6A60;text-transform:uppercase;letter-spacing:.08em;margin:18px 0 4px}
.prose{font-size:15px;line-height:1.6}table{border-collapse:collapse;font-size:13px;margin:6px 0}td,th{border:1px solid #dde;padding:4px 10px;text-align:left}
@media(max-width:600px){body{padding:16px}}"""
def page(n, body): open(f"{OUT}/{n}.html","w").write(f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><style>{CSS}</style><div class=wrap>{body}</div>")
show = cr.chart_html
base=dict(metric="CAC payback", unit="months")
a=[row("ha","High Alpha",period="Q2 2026",band="$20-50M",stat="median",value="11",denom="months",**base),
   row("bk","Benchmarkit",period="CY-25",band="$20-50M",stat="median",value="14",denom="months",**base)]
b=[row("mm","Mostly Metrics",period="LTM May 2026",band="$20-50M",stat="median",value="30",denom="months, (LTM S&M + COGS) / new ARR",**base)]
for r in a: r["std"]["denominator"]="months_gm_adjusted"
b[0]["std"]["denominator"]="months"
main=cr.range_spec(a+b,"$20M-$50M")
mm=acv_split("mm","Mostly Metrics")
for r in mm: r["std"]["denominator"]="months"
bm=bm_split()
for r in bm: r["std"]["denominator"]="months_gm_adjusted"
first=cr._def_key(a[0],True)
best,alt=dv._pick(mm+bm,"deal_size",set(),first)
spec=dv.spec_for(best,"CAC payback","lower",{first},min(cr._edition_key(r) for r in a+b))
tbl=dv.alt_table({"metric":"CAC payback","direction":"lower"},{"alt":alt},lambda r:2)
rows="".join(f"<tr><td>{x}</td></tr>" for x in tbl.splitlines()[:1])
t="<table><tr><th>ACV</th><th>Median</th></tr>"+"".join(f"<tr><td>{l.split('|')[1].strip()}</td><td>{l.split('|')[2].strip()}</td></tr>" for l in tbl.splitlines()[4:])+"</table>"
page("5_cac_acv","<h2>5. CAC payback at $20M-$50M: Benchmarkit's ACV split (matches the first section), printed bands, older edition</h2>"+show(main)+show(spec)+
     f"<p class=lbl>See the numbers</p><p class=prose>{tbl.splitlines()[0].replace('**','')}</p>"+t)
page("6_arrows_span","<h2>6. Before and after with a minimum axis span</h2><p class=lbl>72% to 76% (4 points: on the 46px floor)</p>"+show(_shift(72,76))+
     "<p class=lbl>72% to 82% (10 points)</p>"+show(_shift(72,82))+"<p class=lbl>10% to 60% (50 points)</p>"+show(_shift(10,60))+"<p class=lbl>40% to 41% (1 point: floor)</p>"+show(_shift(40,41)))
print(spec["title"]); print([r["label"] for r in spec["rows"]])
