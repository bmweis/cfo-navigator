"""Products per vendor (2027-01): the table and its sourcing rule, the public
card, the edit page, search, MCP and scripts/load_tool_products.py."""
import csv
import importlib
import os

import pytest

from linklib import tool_labels
from linklib.db import Library
from scripts import load_tool_products as loader

PAGE = {"source_url": "https://vendor.example/pricing", "verified_as_of": "2027-01-01"}


@pytest.fixture
def lib(tmp_path):
    lib = Library(str(tmp_path / "p.db"))
    for c in ("Billing", "Close"):
        lib.add_tool_category(c)
    lib.add_tool("Acme", "desc", "https://acme.example", ["Billing", "Close"], approved=1)
    yield lib
    lib.close()


def _tool(lib):
    return lib.list_tools()[0]["id"]


# -- the sourcing rule ----------------------------------------------------------

@pytest.mark.parametrize("sold_as,extra", [("standalone", {}), ("add_on", {"requires": "Acme Core"}), ("bundle", {})])
def test_a_claim_needs_a_page_and_a_date(sold_as, extra):
    row = {"name": "Acme Close", "sold_as": sold_as, **extra}
    for missing in PAGE:
        with pytest.raises(ValueError, match="vendor page"):
            Library.clean_tool_product({**row, **PAGE, missing: ""})
    assert Library.clean_tool_product({**row, **PAGE})["sold_as"] == sold_as


def test_unknown_is_the_default_and_needs_no_page():
    p = Library.clean_tool_product({"name": "  Acme   Close "})
    assert (p["name"], p["sold_as"], p["source_url"]) == ("Acme Close", "unknown", "")


@pytest.mark.parametrize("row,words", [
    ({"name": " "}, "needs a name"),
    ({"name": "A", "sold_as": "maybe"}, "must be one of"),
    ({"name": "A", "sold_as": "add_on", **PAGE}, "name the product it needs"),
    ({"name": "A", "sold_as": "standalone", "requires": "B", **PAGE}, "only a product that needs"),
    ({"name": "A", "source_url": "http://vendor.example"}, "https"),
    ({"name": "A", "source_url": "javascript:alert(1)"}, "https"),
    ({"name": "A", "verified_as_of": "Jan 1"}, "YYYY-MM-DD"),
    ({"name": "A", "verified_as_of": "2027-1-1"}, "YYYY-MM-DD"),
    ({"name": "x" * 81}, "limit is 80"),
])
def test_bad_rows_are_refused(row, words):
    with pytest.raises(ValueError, match=words):
        Library.clean_tool_product(row)


# -- storage --------------------------------------------------------------------

def test_set_replaces_the_list_keeps_order_and_ids(lib):
    t = _tool(lib)
    lib.set_tool_products(t, [{"name": "Zeta"}, {"name": "Alpha"}])
    ids = {p["name"]: p["id"] for p in lib.list_tool_products(t)}
    assert list(ids) == ["Zeta", "Alpha"]
    lib.set_tool_products(t, [{"name": "alpha", "sold_as": "standalone", **PAGE}])
    (only,) = lib.list_tool_products(t)
    assert (only["id"], only["name"], only["sold_as"]) == (ids["Alpha"], "alpha", "standalone")


def test_one_bad_or_repeated_row_saves_nothing(lib):
    t = _tool(lib)
    lib.set_tool_products(t, [{"name": "Keep"}])
    for rows in ([{"name": "New"}, {"name": "Bad", "sold_as": "bundle"}], [{"name": "New"}, {"name": "new"}]):
        with pytest.raises(ValueError):
            lib.set_tool_products(t, rows)
        assert [p["name"] for p in lib.list_tool_products(t)] == ["Keep"]


def test_categories_follow_a_rename_and_a_delete(lib):
    t = _tool(lib)
    billing, close = lib.get_tool_category_id("Billing"), lib.get_tool_category_id("Close")
    lib.set_tool_products(t, [{"name": "Acme One", "category_ids": [close, billing]}])
    lib.rename_tool_category(billing, "Invoicing")
    assert lib.list_tool_products(t)[0]["categories"] == ["Close", "Invoicing"]
    lib.delete_tool_category(close)
    assert lib.list_tool_products(t)[0]["categories"] == ["Invoicing"]


def test_every_sold_as_value_has_public_words(lib):
    assert set(tool_labels.SOLD_AS) == set(Library.TOOL_PRODUCT_SOLD_AS)
    assert tool_labels.sold_as_label({"sold_as": "add_on", "requires": "Acme Core"}) == "Needs Acme Core"


# -- the loader -----------------------------------------------------------------

def _tsv(tmp_path, *rows):
    cols = ["tool_id", "tool", "product", "categories", "sold_as", "requires", "source_url", "verified_as_of", "note"]
    path = tmp_path / "products.tsv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, delimiter="\t", restval="")
        w.writeheader()
        w.writerows(rows)
    return str(path)


def test_loader_previews_then_adds_and_leaves_existing_alone(lib, tmp_path, capsys):
    t = _tool(lib)
    lib.set_tool_products(t, [{"name": "Acme Core", "note": "by hand"}])
    path = _tsv(tmp_path,
                {"tool_id": t, "tool": "Acme", "product": "acme core", "sold_as": "standalone", **PAGE},
                {"tool_id": t, "tool": "Acme", "product": "Acme Close", "categories": "Close; Billing",
                 "sold_as": "add_on", "requires": "Acme Core", **PAGE})
    args = ["--db", lib.path, "--products", path]
    assert loader.main(args) == 0
    assert "PREVIEW ONLY" in capsys.readouterr().out
    assert len(lib.list_tool_products(t)) == 1
    assert loader.main(args + ["--apply"]) == 0
    core, close = lib.list_tool_products(t)
    assert (core["sold_as"], core["note"]) == ("unknown", "by hand")
    assert (close["requires"], close["categories"]) == ("Acme Core", ["Billing", "Close"])
    assert loader.main(args + ["--apply"]) == 0
    assert "Products to add: 0" in capsys.readouterr().out


def test_loader_refuses_the_whole_file_on_any_problem(lib, tmp_path, capsys):
    t = _tool(lib)
    path = _tsv(tmp_path,
                {"tool_id": t, "tool": "Acme", "product": "Fine", "sold_as": "unknown"},
                {"tool_id": t, "tool": "Other", "product": "A", "sold_as": "unknown"},
                {"tool_id": t, "tool": "Acme", "product": "B", "categories": "Nope", "sold_as": "unknown"},
                {"tool_id": t, "tool": "Acme", "product": "C", "sold_as": "standalone"},
                {"tool_id": t, "tool": "Acme", "product": "fine", "sold_as": "unknown"})
    assert loader.main(["--db", lib.path, "--products", path, "--apply"]) == 1
    err = capsys.readouterr().err
    assert "4 problem(s)" in err and "unknown category Nope" in err and "listed twice" in err
    assert lib.list_tool_products(t) == []


# -- the pages ------------------------------------------------------------------

@pytest.fixture
def site(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    db = str(tmp_path / "site.db")
    for k, v in (("LINKLIB_DB", db), ("LINKLIB_PASSWORD", "adminpass"), ("LINKLIB_SECRET_KEY", "k")):
        monkeypatch.setenv(k, v)
    seed = Library(db)
    seed.seed_voice_prompts()
    cat = seed.get_tool_category_id("Close Management") or seed.add_tool_category("Close Management")
    tool_id = seed.add_tool("Acme Ledger Co", "desc", "https://acme-ledger.example", ["Close Management"], approved=1)
    slug = seed.get_tool(tool_id)["slug"]
    seed.close()
    import webapp.app as appmod
    importlib.reload(appmod)
    client = TestClient(appmod.app)
    return client, tool_id, slug, cat


def _sign_in(client):
    assert client.post("/login", data={"username": "admin", "password": "adminpass"},
                       follow_redirects=False).status_code in (302, 303)


def test_profile_shows_products_with_the_page_and_date(site):
    client, tool_id, slug, cat = site
    assert 'class="tp-product-list"' not in client.get(f"/tools/software/{slug}").text
    lib = Library(os.environ["LINKLIB_DB"])
    lib.set_tool_products(tool_id, [
        {"name": "Acme Close", "category_ids": [cat], "sold_as": "standalone", "note": "SECRET", **PAGE},
        {"name": "Acme <Cash>"}])
    lib.close()
    html = client.get(f"/tools/software/{slug}").text
    assert '<a href="https://vendor.example/pricing" target="_blank" rel="noopener">Sold on its own</a>' in html
    assert "Checked Jan 1, 2027" in html
    assert "Acme &lt;Cash&gt;" in html and "say if it" in html
    assert "SECRET" not in html
    assert "Acme Close" in client.get("/tools/software").text   # search text


def test_edit_page_saves_removes_and_refuses(site):
    client, tool_id, slug, cat = site
    url = f"/admin/tools/software/{tool_id}/products/save"
    form = {"product_rows": "2", "product_0_name": "Acme Close", "product_0_category": str(cat),
            "product_0_sold_as": "standalone", "product_0_source_url": PAGE["source_url"],
            "product_0_verified_as_of": PAGE["verified_as_of"], "product_1_name": ""}
    assert client.post(url, data=form, follow_redirects=False).status_code == 401
    _sign_in(client)
    assert client.post(url, data=form, follow_redirects=False).headers["location"] == f"/tools/software/{slug}/edit"
    lib = Library(os.environ["LINKLIB_DB"])
    try:
        assert lib.list_tool_products(tool_id)[0]["categories"] == ["Close Management"]
        assert 'value="Acme Close"' in client.get(f"/tools/software/{slug}/edit").text
        bad = client.post(url, data={**form, "product_0_source_url": ""})
        assert "vendor page that says so" in bad.text and "Nothing was saved." in bad.text
        assert lib.list_tool_products(tool_id)[0]["source_url"] == PAGE["source_url"]
        client.post(url, data={**form, "product_0_name": ""})
        assert lib.list_tool_products(tool_id) == []
    finally:
        lib.close()
