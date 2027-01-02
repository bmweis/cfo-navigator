"""Feature families (2027-01): the label on category_features, the admin and
public grouping, and scripts/load_feature_map.py."""
import csv
import pathlib

import pytest

from linklib.db import Library
from scripts import load_feature_map as loader

_SEED = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "seed_data" / "feature_families.tsv"


@pytest.fixture
def lib(tmp_path):
    lib = Library(str(tmp_path / "f.db"))
    lib.add_tool_category("Ledgers")
    yield lib
    lib.close()


def _cat(lib, name="Ledgers"):
    return lib.get_tool_category_id(name)


def _tsv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter="\t")
        w.writeheader()
        w.writerows(rows)
    return str(path)


# -- the column ---------------------------------------------------------------

def test_new_and_existing_features_start_with_no_family(lib):
    fid = lib.add_category_feature(_cat(lib), "Real-time ledger")
    assert lib.get_category_feature(fid)["family"] == ""
    path = lib.path
    Library(path).close()   # opening again re-runs the migrations
    assert lib.get_category_feature(fid)["family"] == ""


def test_an_edit_without_a_family_keeps_it_and_blank_clears_it(lib):
    fid = lib.add_category_feature(_cat(lib), "Real-time ledger", family="  Ledger &  accounting ")
    assert lib.get_category_feature(fid)["family"] == "Ledger & accounting"
    lib.update_category_feature(fid, "Real-time ledger", "A ledger.", "", 10)
    assert lib.get_category_feature(fid)["family"] == "Ledger & accounting"
    lib.update_category_feature(fid, "Real-time ledger", "A ledger.", "", 10, family="")
    assert lib.get_category_feature(fid)["family"] == ""


def test_a_long_family_is_refused_not_cut(lib):
    with pytest.raises(ValueError, match="limit is 60"):
        lib.add_category_feature(_cat(lib), "X", family="y" * 61)
    assert lib.list_category_features(_cat(lib)) == []


def test_families_in_use_skip_retired(lib):
    lib.add_category_feature(_cat(lib), "A", family="Cards")
    gone = lib.add_category_feature(_cat(lib), "B", family="Old idea")
    lib.retire_category_feature(gone)
    assert lib.list_feature_families() == ["Cards"]


def test_approving_a_proposal_carries_its_family(lib):
    item = lib.add_feature_review_queue_item(
        source="scan", proposal_type="new_feature", category_id=_cat(lib),
        payload={"category_id": _cat(lib), "feature": {"name": "Cards", "family": "Spend"}, "links": []})
    out = lib.approve_feature_review_queue_item(item)
    assert lib.get_category_feature(out["feature_id"])["family"] == "Spend"


# -- pages --------------------------------------------------------------------

@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "a.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import importlib
    import webapp.app as appmod
    importlib.reload(appmod)
    from fastapi.testclient import TestClient
    client = TestClient(appmod.app)
    client.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    return client, appmod


def _link(name, family, category="ERP"):
    return {"feature_name": name, "feature_family": family, "category_name": category, "availability": "native",
            "ai_enabled": 0, "feature_id": 1, "category_id": 1}


def test_card_groups_by_family_in_order_with_other_last(app):
    _, appmod = app
    links = [_link("A", "Ledger"), _link("B", ""), _link("C", "Spend & payables"), _link("D", "Ledger"),
             _link("E", "Spend & payables"), _link("F", "Ledger")]
    html = appmod._software_key_features_card(links)
    heads = [h.split("</h3>")[0] for h in html.split('<h3 class="tp-feature-family-h">')[1:]]
    assert heads == ["Ledger", "Spend &amp; payables", "Other"]


@pytest.mark.parametrize("links", [
    [_link(n, "Ledger" if i % 2 else "Spend") for i, n in enumerate("ABCDE")],   # too few to need headings
    [_link(n, "Ledger") for n in "ABCDEFG"],                                     # one family
    [_link(n, "") for n in "ABCDEFG"],                                           # none set yet
])
def test_card_stays_flat_when_headings_would_not_help(app, links):
    _, appmod = app
    html = appmod._software_key_features_card(links)
    assert "tp-feature-family" not in html and html.count('<ul class="tp-feature-list">') == 1


def test_family_headings_sit_under_the_category_heading(app):
    _, appmod = app
    links = [_link(n, "Ledger" if i % 2 else "Spend") for i, n in enumerate("ABCDEF")] + [_link("Z", "Cards", "Neobanking")]
    html = appmod._software_key_features_card(links)
    assert '<h3 class="tp-feature-group-h">ERP</h3>' in html
    assert '<h4 class="tp-feature-family-h">Spend</h4>' in html
    assert ">Cards</h" not in html


def _folds(html):
    """[(category, open?, count text)] for each category in the card."""
    import re
    return [(m[2], bool(m[1]), m[3]) for m in re.finditer(
        r'<details class="tp-feature-group"( open)?>.*?<h3 class="tp-feature-group-h">(.*?)</h3>'
        r'<span class="tp-feature-group-n">(.*?)</span>', html)]


def test_primary_category_leads_and_only_it_loads_open(app):
    _, appmod = app
    links = [_link("A", ""), _link("B", "", "Neobanking"), _link("C", "", "Spend"), _link("D", "", "Spend")]
    assert _folds(appmod._software_key_features_card(links, primary_category="Spend")) == [
        ("Spend", True, "2 features"), ("ERP", False, "1 feature"), ("Neobanking", False, "1 feature")]


def test_first_category_opens_when_the_primary_has_no_features(app):
    _, appmod = app
    links = [_link("A", ""), _link("B", "", "Neobanking")]
    assert _folds(appmod._software_key_features_card(links, primary_category="Tax"))[0] == ("ERP", True, "1 feature")


def test_one_category_needs_no_fold_of_its_own(app):
    _, appmod = app
    assert "tp-feature-group" not in appmod._software_key_features_card([_link("A", ""), _link("B", "")])


def _vendor_with_two_categories(appmod):
    lib = appmod._lib()
    try:
        lib.add_tool_category("Ledgers")
        lib.add_tool_category("Cards desk")
        tid = lib.add_tool("Acme", "A ledger.", "https://acme.example.com", ["Ledgers", "Cards desk"], approved=1,
                           promoted=1, primary_category="Ledgers")
        for cat, names in (("Ledgers", "ABCD"), ("Cards desk", "EF")):
            for n in names:
                fid = lib.add_category_feature(_cat(lib, cat), f"Feature {n}", definition="What it does.")
                lib.upsert_tool_feature_link(tid, fid, "native", 0, "2027-01-01")
        rival = lib.add_tool("Rival", "Another.", "https://rival.example.com", ["Ledgers"], approved=1)
        lib.add_tool_competitor(tid, rival)
        return lib.get_tool(tid)["slug"]
    finally:
        lib.close()


def test_features_close_the_main_column_and_every_box_folds_open(app):
    client, appmod = app
    html = client.get(f"/tools/software/{_vendor_with_two_categories(appmod)}").text
    band = html[html.index('<div class="tp-band">'):]
    main, side = band.split('<div class="tp-col-stack">')[1:3]
    side = side[:side.index("<style>")]
    assert main.index(">Description") < main.index(">Key features<")
    assert ">Competitors<" not in main
    assert side.index(">Screenshot<") < side.index(">Competitors<") and ">Key features<" not in side
    # Bottom line, Description, AI agents, Key features; then Screenshot, Competitors.
    assert [col.count('<details class="tp-fold" open><summary>') for col in (main, side)] == [4, 2]


def test_every_community_box_folds_and_loads_open(app):
    client, appmod = app
    lib = appmod._lib()
    try:
        bare = lib.add_community("Bare", "https://bare.example.com", "d", "$", ["FP&A"], approved=1)
        full = lib.add_community("Peers", "https://peers.example.com", "d", "$", ["FP&A"], approved=1)
        lib.upsert_community_profile(full, verdict_summary="Best for peers.", ideal_member="Controllers.")
        slugs = [lib.get_community(c)["slug"] for c in (bare, full)]
    finally:
        lib.close()
    for slug in slugs:
        html = client.get(f"/tools/communities/{slug}").text
        band = html[html.index('<div class="tp-band">'):html.index("<style>", html.index('<div class="tp-band">'))]
        main, side = band.split('<div class="tp-col-stack">')[1:3]
        # Bottom line and the five profile groups; then Screenshot, Program details, Similar communities.
        assert [c.count('<details class="tp-fold" open><summary>') for c in (main, side)] == [6, 3]
        assert band.count('class="tp-card-h"') == band.count('<summary><h2 class="tp-card-h"')
        assert ".tp-fold>summary{display:flex" in html


@pytest.mark.parametrize("size,across", [((1280, 900), 2), ((390, 844), 1)])
def test_browser_boxes_open_and_close_and_features_sit_side_by_side(app, size, across):
    client, appmod = app
    html = client.get(f"/tools/software/{_vendor_with_two_categories(appmod)}").text
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        pytest.skip("no Playwright available")
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception:
            pytest.skip("no Chromium available")
        page = browser.new_page(viewport={"width": size[0], "height": size[1]})
        page.set_content(html, wait_until="domcontentloaded")
        tops = page.eval_on_selector_all(".tp-feature-group[open] li",
                                         "els => els.map(e => Math.round(e.getBoundingClientRect().top))")
        assert len(tops) == 4 and tops.count(tops[0]) == across
        # The second category starts closed and opens on a click.
        other = page.locator(".tp-feature-group").nth(1)
        assert not other.locator("li").first.is_visible()
        other.locator("summary").first.click()
        assert other.locator("li").first.is_visible()
        # A whole box closes to its heading, and opens again.
        box = page.locator(".tp-fold", has_text="A ledger.").first
        box.locator("summary").first.click()
        assert not page.locator(".narrative-md", has_text="A ledger.").first.is_visible()
        assert box.locator(".tp-card-h").first.is_visible()
        box.locator("summary").first.click()
        assert page.locator(".narrative-md", has_text="A ledger.").first.is_visible()
        # The Featured sticker hangs over the screenshot box's corner, clear of its chevron.
        sticker = page.get_by_text("Featured", exact=True).first.bounding_box()
        chevron = page.locator(".tp-shot-card .disclosure-caret").bounding_box()
        assert sticker["y"] + sticker["height"] <= chevron["y"]
        assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
        browser.close()


def test_admin_edits_and_groups_families(app):
    client, appmod = app
    lib = appmod._lib()
    try:
        lib.add_tool_category("Ledgers")
        cid = _cat(lib)
        a = lib.add_category_feature(cid, "Alpha", family="Cards")
        lib.add_category_feature(cid, "Beta")
    finally:
        lib.close()
    page = client.get("/admin/tools/software/features").text
    assert '<option value="Cards"></option>' in page
    assert page.index("No family yet (1)") < page.index("Cards (1)")
    form = {"category_id": cid, "name": "Alpha", "definition": "", "pointer_note": "", "sort_order": 10}
    client.post(f"/admin/tools/software/features/{a}/edit", data=form)   # an old tab, no family field
    lib = appmod._lib()
    try:
        assert lib.get_category_feature(a)["family"] == "Cards"
        client.post(f"/admin/tools/software/features/{a}/edit", data={**form, "family": "Spend"})
        assert lib.get_category_feature(a)["family"] == "Spend"
    finally:
        lib.close()


@pytest.mark.parametrize("size", [(1280, 900), (390, 844), (844, 390)])
def test_vendor_page_shows_family_headings_without_overflow(app, size):
    client, appmod = app
    lib = appmod._lib()
    try:
        lib.add_tool_category("Ledgers")
        tid = lib.add_tool("Acme", "A ledger.", "https://acme.example.com", ["Ledgers"], approved=1)
        for i, n in enumerate("ABCDEF"):
            fid = lib.add_category_feature(_cat(lib), f"Feature {n}", family="Ledger" if i < 4 else "Spend & payables")
            lib.upsert_tool_feature_link(tid, fid, "native", 0, "2027-01-01")
        slug = lib.get_tool(tid)["slug"]
    finally:
        lib.close()
    resp = client.get(f"/tools/software/{slug}")
    assert resp.status_code == 200
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        pytest.skip("no Playwright available")
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception:
            pytest.skip("no Chromium available")
        page = browser.new_page(viewport={"width": size[0], "height": size[1]})
        page.set_content(resp.text, wait_until="domcontentloaded")
        heads = page.query_selector_all(".tp-feature-family-h")
        assert [h.inner_text() for h in heads] == ["Ledger", "Spend & payables"]
        assert all(h.is_visible() for h in heads)
        assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
        browser.close()


# -- the loader ---------------------------------------------------------------

def _run(lib, *args):
    return loader.main(["--db", lib.path, *args])


def _base(lib):
    fid = lib.add_category_feature(_cat(lib), "Real-time ledger", definition="Keep me.")
    tid = lib.add_tool("Acme", "A ledger.", "https://acme.example.com", ["Ledgers"], approved=1)
    return fid, tid


def _rows(fid, tid):
    feats = [{"feature_id": fid, "category": "Ledgers", "feature_name": "Real-time ledger", "family": "Ledger",
              "definition": "Replace me?"},
             {"feature_id": "", "category": "Ledgers", "feature_name": "Close checklist", "family": "Close workflow",
              "definition": "Tasks for the close."}]
    links = [{"tool_id": tid, "tool": "Acme", "category": "Ledgers", "feature_name": "Close checklist",
              "availability": "native", "ai_enabled": "1", "verified_as_of": "2027-01-01", "source_url": "https://acme.example.com"}]
    return feats, links


def test_preview_writes_nothing_then_apply_then_nothing_left(lib, tmp_path, capsys):
    fid, tid = _base(lib)
    feats, links = _rows(fid, tid)
    args = ["--features", _tsv(tmp_path / "f.tsv", feats), "--links", _tsv(tmp_path / "l.tsv", links)]
    assert _run(lib, *args) == 0
    assert "PREVIEW ONLY" in capsys.readouterr().out
    assert lib.get_category_feature(fid)["family"] == "" and lib.list_tool_feature_links(tid) == []
    assert _run(lib, *args, "--apply") == 0
    f = lib.get_category_feature(fid)
    assert (f["family"], f["definition"]) == ("Ledger", "Keep me.")
    got = lib.list_tool_feature_links_with_details(tid)
    assert [(g["feature_name"], g["feature_family"], g["ai_enabled"]) for g in got] == [("Close checklist", "Close workflow", 1)]
    capsys.readouterr()
    assert _run(lib, *args) == 0
    out = capsys.readouterr().out
    assert "Features to add: 0" in out and "Vendor links to add: 0" in out


def test_replace_definition_swaps_a_stored_definition_only_when_asked(lib, tmp_path, capsys):
    fid, _ = _base(lib)
    row = {"feature_id": fid, "category": "Ledgers", "feature_name": "Real-time ledger", "definition": "New words.",
           "replace_definition": "1"}
    args = ["--features", _tsv(tmp_path / "f.tsv", [row])]
    assert _run(lib, *args) == 0
    out = capsys.readouterr().out
    assert "Definitions to replace: 1" in out and "New words." in out
    assert lib.get_category_feature(fid)["definition"] == "Keep me."
    assert _run(lib, *args, "--apply") == 0
    assert lib.get_category_feature(fid)["definition"] == "New words."
    capsys.readouterr()
    assert _run(lib, *args) == 0
    assert "Definitions to replace: 0" in capsys.readouterr().out
    bad = _tsv(tmp_path / "b.tsv", [{**row, "replace_definition": "yes"}])
    assert _run(lib, "--features", bad, "--apply") == 1


def test_an_existing_link_is_never_changed(lib, tmp_path):
    fid, tid = _base(lib)
    lib.upsert_tool_feature_link(tid, fid, "add_on", 0, "2026-08-19", note="Brian's own")
    links = [{"tool_id": tid, "tool": "Acme", "category": "Ledgers", "feature_name": "Real-time ledger",
              "availability": "native", "ai_enabled": "1", "verified_as_of": "2027-01-01"}]
    assert _run(lib, "--links", _tsv(tmp_path / "l.tsv", links), "--apply") == 0
    link = lib.get_tool_feature_link(tid, fid)
    assert (link["availability"], link["ai_enabled"], link["note"]) == ("add_on", 0, "Brian's own")


@pytest.mark.parametrize("change", ["wrong name", "retired", "wrong vendor", "untagged vendor", "unknown feature", "twice"])
def test_one_bad_row_stops_the_whole_run(lib, tmp_path, capsys, change):
    fid, tid = _base(lib)
    feats, links = _rows(fid, tid)
    if change == "wrong name":
        feats[0]["feature_name"] = "Something else"
    elif change == "retired":
        lib.retire_category_feature(fid)
    elif change == "wrong vendor":
        links[0]["tool"] = "Other Co"
    elif change == "untagged vendor":
        lib.add_tool_category("Cards")
        links[0]["category"] = "Cards"
    elif change == "unknown feature":
        links[0]["feature_name"] = "Telepathy"
    else:
        feats.append(dict(feats[1]))
    rc = _run(lib, "--features", _tsv(tmp_path / "f.tsv", feats), "--links", _tsv(tmp_path / "l.tsv", links), "--apply")
    assert rc == 1 and "Nothing was written" in capsys.readouterr().err
    assert lib.list_tool_feature_links(tid) == []
    assert [f["name"] for f in lib.list_category_features(_cat(lib), include_retired=True)] == ["Real-time ledger"]


def test_rename_keeps_links_and_retire_frees_the_name(lib, tmp_path, capsys):
    fid, tid = _base(lib)
    lib.upsert_tool_feature_link(tid, fid, "add_on", 1, "2026-08-19")
    dup = lib.add_category_feature(_cat(lib), "Live ledger")
    feats = [{"feature_id": fid, "category": "Ledgers", "feature_name": "Real-time ledger", "new_name": "Live ledger",
              "retire": ""},
             {"feature_id": dup, "category": "Ledgers", "feature_name": "Live ledger", "new_name": "", "retire": "1"}]
    args = ["--features", _tsv(tmp_path / "f.tsv", feats)]
    assert _run(lib, *args) == 0
    out = capsys.readouterr().out
    assert f"~ rename {fid}: Real-time ledger -> Live ledger" in out and f"- retire {dup}: Live ledger" in out
    assert lib.get_category_feature(fid)["name"] == "Real-time ledger"
    assert _run(lib, *args, "--apply") == 0
    f = lib.get_category_feature(fid)
    assert (f["name"], f["definition"]) == ("Live ledger", "Keep me.")
    assert [(g["feature_name"], g["availability"]) for g in lib.list_tool_feature_links_with_details(tid)] == [("Live ledger", "add_on")]
    assert lib.get_category_feature(dup)["retired_at"]
    capsys.readouterr()
    assert _run(lib, *args) == 0
    out = capsys.readouterr().out
    assert "~ rename" not in out and "- retire" not in out


@pytest.mark.parametrize("row", [
    {"new_name": "Live ledger"},
    {"feature_id": "", "new_name": "Other name"},
    {"feature_id": "", "retire": "1"},
    {"retire": "1", "new_name": "Other name"},
    {"retire": "yes"},
])
def test_a_rename_or_retire_that_cannot_work_stops_the_run(lib, tmp_path, row):
    fid, _ = _base(lib)
    lib.add_category_feature(_cat(lib), "Live ledger")
    feats = [{"feature_id": fid, "category": "Ledgers", "feature_name": "Real-time ledger", **row}]
    assert _run(lib, "--features", _tsv(tmp_path / "f.tsv", feats), "--apply") == 1
    assert [f["name"] for f in lib.list_category_features(_cat(lib))] == ["Real-time ledger", "Live ledger"]


def test_the_approved_families_file_holds_together():
    with open(_SEED, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    assert len(rows) == 138 and len({r["feature_id"] for r in rows}) == 138
    sizes: dict[tuple, int] = {}
    for r in rows:
        assert 0 < len(r["family"]) <= Library.FEATURE_FAMILY_MAX
        sizes[(r["category"], r["family"])] = sizes.get((r["category"], r["family"]), 0) + 1
    assert all(2 <= n <= 8 for n in sizes.values())


def test_docs_describe_families():
    root = _SEED.parents[2]
    for doc in ("docs/FEATURE_TAXONOMY.md", "docs/BUILD_PLAN.md", "CLAUDE.md"):
        text = " ".join((root / doc).read_text(encoding="utf-8").split())
        assert "No Feature Families" not in text and "there are no Feature Families" not in text, doc
