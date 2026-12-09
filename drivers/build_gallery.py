import sys, os, json, inspect, math, html
sys.path.insert(0, "/home/user/cfo-navigator")
from linklib import chart_render as cr, figures as fg
from tests.test_answer_redesign import row
OUT = "/tmp/claude-0/s/958764367212/scratchpad/gal"
CSS = cr.CSS + """
body{font-family:'DM Sans',system-ui,sans-serif;color:#1a1a1a;margin:0;padding:24px;--ink:#1a1a1a;--ink-soft:#666;--muted:#6F6A60}
.wrap{max-width:760px}.prose{font-size:15px;line-height:1.6}.lbl{font-size:11px;color:#6F6A60;text-transform:uppercase;letter-spacing:.08em;margin:18px 0 4px}
h2{font-size:16px;margin:22px 0 4px}.cap{font-size:12px;color:#6F6A60;margin:0 0 6px}
.sec{font-size:13px;font-weight:600;margin:18px 0 -6px}
@media(max-width:600px){body{padding:16px}}
"""
def page(name, body):
    open(f"{OUT}/{name}.html","w").write(f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><style>{CSS}</style><div class=wrap>{body}</div>")

# ---------- prototype: the driver chart ("What moves it") ----------
def driver_spec(title, key, unit, rows, direction, ordered):
    """rows: [(label, value)] in display order. One dot per driver value on one fitted axis; the good end is on the right."""
    rev = direction == "lower"
    vals = [v for _, v in rows]
    X = cr._axis(vals, rev)
    ops=[]; y=0.0; pts=[]
    for lab, v in rows:
        ops.append(cr._T(0, y+13, lab, 12, 0, "ink"))
        cy=y+28
        pts.append((X(v), cy, v))
        y+=40
    if ordered:
        for (x1,y1,_),(x2,y2,_) in zip(pts,pts[1:]):
            ops.insert(0, cr._L(x1,y1,x2,y2,cr.GRAY_LINE,2))
    for x,cy,v in pts:
        ops.append(cr._C(x,cy,7,cr.NAVY,"#ffffff",2))
        t=cr._num_text(v,unit); px,an=x+14,"start"
        if px+cr.tw(t,12)>cr.W: px,an=x-14,"end"
        ops.append(cr._T(px,cy+4,t,12,500,"ink",an))
    return {"kind":"range","title":title,"key":key,"unit":unit,"dir":direction,"rows":[{"label":l,"mid":v} for l,v in rows],"ops":ops,"h":int(y-8),"v":cr.BLOCK_VERSION}

def show(spec): return cr.chart_html(spec)
P = lambda t: f"<p class=lbl>illustrative prose</p><p class=prose>{t}</p>"

# ---------- fixtures ----------
def tri(slug, src, per, lo, mid, hi, band="$20-50M", year="2026", **kw):
    return [row(slug,src,year=year,period=per,band=band,stat=s,value=str(v),**kw) for s,v in (("p25",lo),("median",mid),("top_quartile",hi)) if v is not None]
CAC = dict(metric="CAC payback", unit="months", denom="months")
cac_rows = tri("ha","High Alpha","Q2 2026",8,11,21,**CAC) + [row("mm","Mostly Metrics",period="LTM May 2026",band="$20-50M",stat="median",value="30",segment="private",**CAC)]
for r in cac_rows: r["std"]["denominator"]="months"
main_cac = cr.range_spec(cac_rows, "$20-50M")

# 1 CAC
acv = driver_spec("CAC payback by ACV, Mostly Metrics, private, LTM through May 2026",
   "Median months. Definition: (LTM S&M + COGS) / new ARR x 12. Lower is better, so the scale runs from longer on the left to shorter on the right.",
   " mo", [("<$10K ACV",26),("$10K-$50K ACV",30),("$50K-$100K ACV",31),("$100K+ ACV",36)], "lower", True)
page("1_cac", "<h2>1. CAC payback at $20M-$50M</h2>"+show(main_cac)+
     "<div class=lbl>What moves it</div>"+show(acv)+
     P("Mostly Metrics shows payback rising from 26 months under $10K ACV to 36 months above $100K [1]. Higher-priced, sales-led deals take longer to pay back."))

# 2 GM
GM = dict(metric="Gross margin", denom="percent of revenue")
gm_main=[]
gm_main += tri("mm","Mostly Metrics","LTM May 2026",66,77,88,band="$25M-$50M",segment="private",**GM)
gm_main += tri("bk","Benchmarkit","CY-24",71,79,85,**GM)
gm_main += tri("ha","High Alpha","Q2 2025",71,78,84,year="2025",**GM)
spec_gm = cr.range_spec(gm_main, "$20M-$50M")
types = [("Horizontal SaaS and back office",76),("Security and identity",74),("Data infra and developer tools",72),
         ("GTM (martech and salestech)",70),("Fintech and payments",68),("Cloud platforms and infra",65),("Marketplaces and consumer",62)]
bt = driver_spec("Gross margin by business type, Mostly Metrics, private, LTM through May 2026",
   "Median, percent of revenue. Business types are not ordered, so they are sorted high to low. No size is held fixed in this split.", "%", types, "higher", False)
page("2_gm_type", "<h2>2. Gross margin at $20M-$50M</h2>"+show(spec_gm)+"<div class=lbl>What moves it</div>"+show(bt)+
     P("Business type moves gross margin more than anything else Mostly Metrics splits: horizontal SaaS runs 76% and cloud platforms and infra 65% [1]."))

# 3 definitions: (a) today, (b) two labelled sections on a shared axis
sub = tri("ha2","High Alpha","Q2 2025",71,78,84,year="2025",metric="Gross margin",denom="percent of subscription revenue")
sub += [row("bk2","Benchmarkit",year="2025",period="CY-24",band="$20-50M",stat="median",value="86",metric="Gross margin",denom="percent of subscription revenue")]
for r in sub: r["std"]["denominator"]="pct_subscription_revenue"
tot = gm_main[:6]
for r in gm_main: r["std"]["denominator"]="pct_revenue"
tot = gm_main[:6]
# (a) today: one definition kept, the other named in the key
a_rows = tot + sub
spec_a = cr.range_spec(a_rows, "$20M-$50M")
# (b) two sections, shared axis
shared=[v for s in (tot, sub) for v in [float(r["value"]) for r in s]]
orig=cr._axis
cr._axis=lambda vals,rev,clip=None: orig(shared,rev,clip)
sa=cr.range_spec(tot, "$20M-$50M"); sb=cr.range_spec(sub, "$20M-$50M")
cr._axis=orig
body3 = "<h2>3a. Today: one definition, the other named in the key</h2>"+show(spec_a)
sa["title"]="Total gross margin"; sb["title"]="Subscription gross margin"
sa["key"]=sb["key"]="Bar runs from the weak to the good figure; dot is the median. Both sections share one scale."
sb["rows"]=sb["rows"]  # Benchmarkit 2025 prints a median only
body3 += "<h2>3b. One chart, two labelled sections</h2>"+show(sa)+show(sb)
page("3_definitions", body3)

# 4 GM by size
size = driver_spec("Gross margin by company size, Mostly Metrics, private, LTM through May 2026",
   "Median, percent of revenue. Sizes are ordered, so the line connects them.", "%", [("$1-5M",69),("$5-25M",75),("$25-50M",77),("$50M+",82)], "higher", True)
page("4_gm_size","<h2>4. Gross margin by size</h2>"+show(size)+P("Size matters too: 69% under $5M, 82% above $50M [1]."))

# 5 riders
def shift_spec_for(a,b,ma,mb):
    return cr.shift_spec([{"from":{"value":f"{a}%","period":ma,"source":"Benchmarkit"},"to":{"value":f"{b}%","period":mb,"source":"Benchmarkit"},
        "unit":"%","statistic":"median","metric":"total gross margin","band":""}])
cur = shift_spec_for(72,76,"CY-23","CY-24")
# (a) wide ops for containers >= 480px
cr.W=560; wide = shift_spec_for(72,76,"CY-23","CY-24"); cr.W=330
# (b) min arrow length: the min centre gap 24 -> 46 (visible shaft about 28px after the dot radii and arrowhead)
src = inspect.getsource(cr._layout_shift).replace("< 24","< 46").replace("12 * d0","23 * d0")
ns = dict(cr.__dict__); exec(src, ns)
b_spec = shift_spec_for(72,76,"CY-23","CY-24"); ns["_layout_shift"](b_spec)
# (a)+(b) together
cr.W=560; ns2=dict(cr.__dict__); ns2["W"]=560; exec(src, ns2); both = shift_spec_for(72,76,"CY-23","CY-24"); ns2["_layout_shift"](both); cr.W=330
def wide_html(spec): 
    return show(spec).replace('max-width:330px','max-width:560px')
css_wide=".ask-chart.wide{max-width:590px}.ask-chart.wide svg{max-width:560px}"
def w(spec): return show(spec).replace('class="ask-chart"','class="ask-chart wide"').replace('viewBox="0 0 330','viewBox="0 0 560')
body5 = f"<style>{css_wide}</style><h2>5a. Before and after today (330px, 72% to 76%)</h2>"+show(cur)
body5 += "<h2>5b. Option (a): chart grows with the container (desktop 560px, phone stays 330px)</h2><div class=desk>"+w(wide)+"</div><div class=phone>"+show(cur)+"</div>"
body5 += "<h2>5c. Option (b): a minimum arrow length, same width</h2>"+show(b_spec)
body5 += "<h2>5d. Both (a) and (b)</h2><div class=desk>"+w(both)+"</div><div class=phone>"+show(b_spec)+"</div>"
body5 += "<style>.phone{display:none}@media(max-width:600px){.desk{display:none}.phone{display:block}}</style>"
# row order: today (containing band tied with in-bucket) vs bucket first
ic = tri("ic","ICONIQ","Q3 2026",None,77,None,band="<$100M",year="2026",**GM)
for r in ic: r["match"]="exact"
rows_o = ic + gm_main
before = cr.range_spec(rows_o,"$20M-$50M")
def newpref(r, band):
    old = cr.__dict__.get("_orig_pref")
    if not band: return (0,0,0.0,0.0)
    ask=fg.parse_band(band); b=fg.parse_band(r.get("band"))
    want=cr.ss.size_bucket(band,"")[0]; bucket=(r.get("std") or {}).get("size_bucket") or cr.ss.size_bucket(r.get("band"),r.get("band_basis") or "")[0]
    tier = 0 if (want and bucket==want) else (1 if (b and ask and b["lo"]<=ask["lo"] and ask["hi"]<=b["hi"]) else 2)
    return (tier, 0 if r.get("match")=="exact" else 1, 0.0, 0.0)
cr._orig_pref=cr._band_pref; cr._band_pref=newpref
after = cr.range_spec(rows_o,"$20M-$50M"); cr._band_pref=cr._orig_pref
body5 += "<h2>5e. Row order today (ICONIQ \"&lt;$100M\", a containing band tagged exact, leads and takes the highlight)</h2>"+show(before)
body5 += "<h2>5f. Rows in the asked size bucket first, containing band after, highlight on the first row</h2>"+show(after)
page("5_riders", body5)
print("ok", [r["label"] for r in before["rows"]], [r["label"] for r in after["rows"]])
print("def key (a):", spec_a["key"])
