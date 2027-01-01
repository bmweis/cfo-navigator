"""The feeds table's descriptive "Cookie" note, and the Add content
quadrant's count override.

The property worth protecting here is that this column is DESCRIPTIVE ONLY.
It exists so a source that quietly stops returning full text points at the env
var to go check, and it must never become a second home for the cookie itself:
the secret stays in LINKLIB_AUTH_COOKIES, where extract._auth_cookies() reads
it. Nothing in the app writes a cookie value into this column, and the seeded
note is a label, not a credential.

The second property is the seeding guard. A note the admin deliberately clears
must stay cleared across restarts, which an "is it empty" check cannot deliver
(empty and never-set are indistinguishable) — the same bug _seed_toolbox
shipped and had to fix. So seeding is settings-flagged, exactly like
seed_feeds_from_opml.
"""
import pathlib
import re
import shutil
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from linklib.db import Library
from linklib.feed import PAYWALLED_DOMAINS

REPO_OPML = str(pathlib.Path(__file__).resolve().parents[1] / "preferred_sites.opml")


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def seeded(lib):
    lib.seed_feeds_from_opml(REPO_OPML)
    return lib


def _client(appmod):
    from fastapi.testclient import TestClient
    client = TestClient(appmod.app, raise_server_exceptions=True)
    client.post("/login", data={"username": "admin", "password": "adminpass"},
                follow_redirects=False)
    return client


@pytest.fixture
def app_env(monkeypatch, tmp_path):
    """Boot the app against a temp DB and a temp OPML copy.

    The OPML copy matters: the startup hook regenerates the file, so the
    default path would have these tests rewriting the repo's own working tree.
    """
    opml = tmp_path / "sites.opml"
    shutil.copy(REPO_OPML, opml)
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "app.db"))
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(opml))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import importlib
    import webapp.app as appmod
    importlib.reload(appmod)
    return appmod


# ---------------------------------------------------------------------------
# Column + seeding
# ---------------------------------------------------------------------------

def test_flag_defaults_off_before_seeding(lib):
    """No retroactive flagging — same precedent as every added column."""
    lib.seed_feeds_from_opml(REPO_OPML)
    assert all(f["has_paywall_cookie"] == 0 for f in lib.list_feeds())


def test_seeding_flags_every_known_paywalled_feed(seeded):
    result = seeded.seed_paywall_cookie_flags()
    assert result["seeded"] is True

    flagged = [f for f in seeded.list_feeds() if f["has_paywall_cookie"]]
    assert len(flagged) == result["feeds"]
    assert flagged, "expected paywalled feeds in the curated OPML"

    for f in seeded.list_feeds():
        on_paywalled_domain = any(
            dom in f"{f['xml_url']} {f['html_url']}" for dom in PAYWALLED_DOMAINS)
        assert bool(f["has_paywall_cookie"]) is on_paywalled_domain


def test_seeding_flags_exactly_the_three_expected_feeds(seeded):
    """The set must not change shape when the free-text note became a boolean."""
    seeded.seed_paywall_cookie_flags()
    names = sorted(f["name"] for f in seeded.list_feeds() if f["has_paywall_cookie"])
    assert names == ["Ben Thompson (Stratechery)", "Mostly Metrics (CJ Gustafson)",
                     "Public Comps"]


def test_migrates_a_legacy_note_even_off_a_paywalled_domain(seeded):
    """The migration arm: an existing DB's hand-written note becomes a tick,
    whatever domain it sits on."""
    other = [f for f in seeded.list_feeds()
             if not any(d in f["xml_url"] for d in PAYWALLED_DOMAINS)][0]
    # The retired column is dropped on fresh databases now, so recreate the
    # pre-migration shape this arm exists to handle.
    seeded.conn.execute(
        "ALTER TABLE feeds ADD COLUMN paywall_cookie_note TEXT NOT NULL DEFAULT ''")
    seeded.conn.execute("UPDATE feeds SET paywall_cookie_note=? WHERE id=?",
                        ("Cookie auth via LINKLIB_AUTH_COOKIES", other["id"]))
    seeded.conn.commit()

    seeded.seed_paywall_cookie_flags()
    assert seeded.get_feed(other["id"])["has_paywall_cookie"] == 1


def test_mostly_metrics_specifically_gets_the_flag(seeded):
    seeded.seed_paywall_cookie_flags()
    mm = [f for f in seeded.list_feeds() if "mostlymetrics.com" in f["xml_url"]]
    assert len(mm) == 1
    assert mm[0]["has_paywall_cookie"] == 1
    assert mm[0]["xml_url"] == "https://www.mostlymetrics.com/feed"


def test_seeding_is_flag_guarded_not_emptiness_guarded(seeded):
    """A deliberately unticked box stays unticked across restarts."""
    seeded.seed_paywall_cookie_flags()
    mm = [f for f in seeded.list_feeds() if f["has_paywall_cookie"]][0]
    seeded.set_feed_paywall_cookie(mm["id"], False)

    again = seeded.seed_paywall_cookie_flags()
    assert again["seeded"] is False
    assert seeded.get_feed(mm["id"])["has_paywall_cookie"] == 0


def test_seeding_does_not_burn_its_flag_on_an_empty_feeds_table(lib):
    assert lib.seed_paywall_cookie_flags() == {"seeded": False, "feeds": 0}
    lib.seed_feeds_from_opml(REPO_OPML)
    assert lib.seed_paywall_cookie_flags()["seeded"] is True


def test_setting_the_cookie_flag_touches_only_that_column(seeded):
    mm = [f for f in seeded.list_feeds() if "mostlymetrics.com" in f["xml_url"]][0]
    seeded.set_feed_paywall_cookie(mm["id"], True)
    after = seeded.get_feed(mm["id"])
    for field in ("xml_url", "html_url", "name", "section_id",
                  "exclude_from_queue", "has_active_subscription"):
        assert after[field] == mm[field]


def test_cookie_flag_is_absent_from_the_generated_opml(seeded):
    seeded.seed_paywall_cookie_flags()
    assert "has_paywall_cookie" not in seeded.opml_xml()
    assert "LINKLIB_AUTH_COOKIES" not in seeded.opml_xml()


def test_toggling_the_cookie_flag_leaves_the_opml_byte_identical(seeded):
    before = seeded.opml_xml()
    mm = [f for f in seeded.list_feeds() if "mostlymetrics.com" in f["xml_url"]][0]
    seeded.set_feed_paywall_cookie(mm["id"], True)
    assert seeded.opml_xml() == before


def test_flag_round_trips_through_add_and_update(lib):
    sid = lib.add_feed_section("Substacks")
    fid = lib.add_feed(sid, "Paid", "https://paid.example/feed?tok=abc&u=1",
                       "https://paid.example/", has_paywall_cookie=True)
    assert lib.get_feed(fid)["has_paywall_cookie"] == 1
    assert lib.get_feed(fid)["xml_url"] == "https://paid.example/feed?tok=abc&u=1"

    lib.update_feed(fid, sid, "Paid", "https://paid.example/feed?tok=abc&u=1",
                    "https://paid.example/", has_paywall_cookie=True)
    assert lib.get_feed(fid)["has_paywall_cookie"] == 1
    assert lib.get_feed(fid)["xml_url"] == "https://paid.example/feed?tok=abc&u=1"


def test_no_cookie_value_can_reach_the_database(seeded):
    """The column is a boolean now, so there is nowhere for a cookie string to
    be stored even by mistake."""
    seeded.seed_paywall_cookie_flags()
    for f in seeded.list_feeds():
        assert f["has_paywall_cookie"] in (0, 1)


# ---------------------------------------------------------------------------
# Admin page rendering
# ---------------------------------------------------------------------------

def test_feed_table_has_a_cookie_column_with_no_checkbox(app_env):
    """2026-08: the Cookie column is a computed, read-only indicator now —
    there is nothing left for an admin to tick."""
    with _client(app_env) as client:
        html = client.get("/admin/reader/feeds").text
    assert 'data-sort="cookie"' in html   # the sortable <th> header
    assert 'name="has_paywall_cookie"' not in html


def test_cookie_cell_has_no_input_or_form(app_env):
    with _client(app_env) as client:
        html = client.get("/admin/reader/feeds").text
    start = html.index('<td class="ff-cookie">')
    end = html.index("</td>", start)
    cell = html[start:end]
    assert "<input" not in cell
    assert "<form" not in cell


def test_every_row_shows_a_computed_cookie_indicator(app_env, monkeypatch):
    """One indicator per row; only the domain with a configured env var reads
    as configured. mostlymetrics.com needs no domain-registry patch anymore
    (2026-09) — it's a real feed in the seeded OPML, so it's already in the
    live-derived candidate set; only its env var is test-specific."""
    from linklib import extract as extract_mod
    monkeypatch.setenv(extract_mod._cookie_env_var("mostlymetrics.com"), "sid=1")
    with _client(app_env) as client:
        html = client.get("/admin/reader/feeds").text
        lib = app_env._lib()
        try:
            feeds = lib.list_feeds()
        finally:
            lib.close()
    assert html.count('class="ff-cookie"') == len(feeds)
    assert html.count("configured") >= 1
    mm_start = html.index("Mostly Metrics")
    span_start = html.index('aria-label="Cookie for', mm_start)
    assert "not configured" not in html[span_start:span_start + 120]


def test_cookie_column_is_wide_enough_for_status_plus_age(app_env, monkeypatch):
    """Real 2026-09 bug: the Cookie column's <th> width was _COL_WIDTH_STATUS
    (110px), sized for a bare status badge — but this column's actual content
    is a dot, a state word ("working"/"inconclusive"/"expired"), and a
    relative age ("· just now"/"· 45d ago") all on one line, which measured
    wider than 110px in real production rows (OnlyCFO, Cautious Optimism,
    Mostly Metrics all wrapped to two lines). Fixed with a dedicated
    _COL_WIDTH_STATUS_AGE constant, sized with real headroom over the
    measured worst case ("inconclusive · 999d ago", the longest
    _relative_age() can ever produce)."""
    from webapp import app as appmod
    assert appmod._COL_WIDTH_STATUS_AGE > appmod._COL_WIDTH_STATUS
    assert appmod._COL_WIDTH_STATUS_AGE >= 180
    with _client(app_env) as client:
        html = client.get("/admin/reader/feeds").text
    assert f'width:{appmod._COL_WIDTH_STATUS_AGE}px;text-align:center;" data-sort="cookie"' in html
    assert f'.ff-cookie{{width:{appmod._COL_WIDTH_STATUS_AGE}px' in html


def test_feeds_table_has_a_min_width_and_scrolls_instead_of_squeezing(app_env):
    """The real root cause behind the Cookie-column wrap above wasn't
    Cookie's width alone — .ff-table had NO min-width at all, so
    table-layout:fixed proportionally squeezed every column (Cookie
    included) to fit whatever container width it was given, at any
    viewport down to the 820px mobile-card breakpoint. Fixed the same way
    every other wide (8+-column) admin table on this site already is: a
    real min-width (_TABLE_FLOOR_FEEDS, a named exception: nine columns, two of
    them wide — Name, URL, Section, Cookie, Last check, Subscriber, Current
    Feed, Order, Actions) plus the
    shared overflow-x:auto scroll wrapper and "Scroll for more" hint, so a
    narrower container scrolls instead of squeezing every column."""
    from webapp import app as appmod
    with _client(app_env) as client:
        html = client.get("/admin/reader/feeds").text
    assert f'.ff-table{{min-width:{appmod._TABLE_FLOOR_FEEDS}px;}}' in html
    assert 'id="cmp-scroll-wrap"' in html
    assert appmod._ADMIN_SCROLL_HINT_HTML in html
    assert "initAdminScrollHint();" in html
    # The mobile stacked-card breakpoint must reset the min-width back to 0,
    # or the min-width would pin a full-width stacked card at the desktop
    # floor even though there's nothing left to scroll — the exact bug PR 12
    # already fixed once for other tables' inline min-widths (see that PR's
    # own !important note); this table's min-width is a class rule, not
    # inline, so a later same-specificity media-query rule can win without
    # needing !important — confirmed here rather than assumed.
    media_start = html.index("@media (max-width:820px)")
    reset_start = html.index(".ff-table{min-width:0", media_start)
    assert reset_start - media_start < 2000   # inside this breakpoint, not a later one
    assert ".ff-table{min-width:0;}" in html[reset_start:reset_start + 40]


def test_cookie_indicator_has_its_own_aria_label_shape(app_env):
    """Deliberately different from Subscriber's aria-label — this is
    a computed fact, not a per-row control, so it isn't held to the same
    "boolean checkbox" labelling convention. (Read only's own checkbox and
    aria-label were retired along with the Archive Queue itself — 2026-09,
    PR 3 — so it's no longer part of this comparison.)"""
    with _client(app_env) as client:
        html = client.get("/admin/reader/feeds").text
        lib = app_env._lib()
        try:
            name = lib.list_feeds()[0]["name"]
        finally:
            lib.close()
    assert f'aria-label="Subscriber: {name}"' in html
    assert f'aria-label="Cookie for {name}:' in html


def test_footnote_explains_the_column_once(app_env):
    """2026-09 compression: the Cookie bullet used to spell out six facts
    (the derived domain list, variable naming, dot states, age display, what
    "configured" doesn't mean, and where the value is stored) in one dense
    paragraph. It's now two short sentences plus a pointer to RUNBOOK.md §5
    for the rest — most of those facts are visible from the column itself
    once you've read it once."""
    with _client(app_env) as client:
        html = client.get("/admin/reader/feeds").text
    assert "a dash means no" in html
    assert "LINKLIB_COOKIE_&lt;DOMAIN&gt;" in html
    assert "never stored here" in html
    assert "RUNBOOK.md" in html


def test_column_reference_moved_below_the_table(app_env):
    """2026-09: five bullets plus a paragraph used to sit above the table,
    re-teaching the same mechanics on every visit. Only a one-line intro
    stays above the table now; the compressed field-by-field reference
    moved below it, pointing at RUNBOOK.md §5 for the full cookie-refresh
    procedure instead of restating it on the page."""
    with _client(app_env) as client:
        html = client.get("/admin/reader/feeds").text
    table_idx = html.index('<table class="ff-table"')
    reference_idx = html.index("Column reference")
    cookie_bullet_idx = html.index("<strong>Cookie</strong>: a dash means no")
    runbook_pointer_idx = html.index("Full cookie-refresh steps")
    # The reference heading and its field bullets sit AFTER the table...
    assert reference_idx > table_idx
    assert cookie_bullet_idx > table_idx
    assert runbook_pointer_idx > cookie_bullet_idx
    # And only a short intro remains above the table.
    above_table = html[:table_idx]
    assert "Sources</strong> rail only lists feeds" not in above_table
    assert "<strong>Order</strong>" not in above_table


def test_order_bullet_explains_sorting_by_side_then_position(app_env):
    """2026-09 follow-up: the old "N of M" rank readout is retired now that
    the Order column is directly sortable. This bullet is the one exception
    to the 2026-09 compression pass — kept in full, not shortened, because
    it's the non-obvious fact: every other sort leaves the table in its
    default order, so sorting by Order is the one view where row position
    actually equals a feed's real rank."""
    with _client(app_env) as client:
        html = client.get("/admin/reader/feeds").text
    assert "Sorting by <strong>Order</strong> is the one sort that shows a feed's real rank" in html
    assert "N of M" not in html


def test_cookie_route_is_gone(app_env):
    """The old POST .../cookie toggle route was removed along with the
    checkbox it served — there's nothing left for it to write."""
    with _client(app_env) as client:
        lib = app_env._lib()
        try:
            feed = lib.list_feeds()[0]
        finally:
            lib.close()
        resp = client.post(f"/admin/reader/feeds/{feed['id']}/cookie",
                           data={"has_paywall_cookie": "1"}, follow_redirects=False)
    assert resp.status_code in (404, 405)


def test_has_paywall_cookie_column_is_frozen_but_still_present(app_env):
    """Non-destructive retirement: the column stays in the schema and keeps
    whatever value it last had, but nothing writes it from the admin UI
    anymore."""
    with _client(app_env) as client:
        lib = app_env._lib()
        try:
            feed = [f for f in lib.list_feeds() if f["has_paywall_cookie"]][0]
        finally:
            lib.close()
        fid = feed["id"]
        client.post(f"/admin/reader/feeds/{fid}/edit", data={
            "name": "Renamed Again", "xml_url": feed["xml_url"],
            "html_url": feed["html_url"], "section_id": str(feed["section_id"]),
        }, follow_redirects=False)
        lib = app_env._lib()
        try:
            after = lib.get_feed(fid)
        finally:
            lib.close()
    assert after["has_paywall_cookie"] == 1
    assert after["name"] == "Renamed Again"


def test_no_free_text_note_field_remains(app_env):
    """The whole point of the change: no per-row text entry anywhere."""
    with _client(app_env) as client:
        table = client.get("/admin/reader/feeds").text
        form = client.get("/admin/reader/feeds/new").text
    for html in (table, form):
        assert 'name="paywall_cookie_note"' not in html


def test_edit_form_shows_a_computed_readout_not_a_checkbox(app_env):
    with _client(app_env) as client:
        lib = app_env._lib()
        try:
            feed = lib.list_feeds()[0]
        finally:
            lib.close()
        html = client.get(f"/admin/reader/feeds/{feed['id']}/edit").text
    assert 'name="has_paywall_cookie"' not in html
    assert ("Cookie configured for this domain" in html
            or "No cookie configured for this domain" in html)


def test_editing_a_feed_without_touching_the_cookie_flag_keeps_it(app_env):
    with _client(app_env) as client:
        lib = app_env._lib()
        try:
            feed = [f for f in lib.list_feeds() if f["has_paywall_cookie"]][0]
        finally:
            lib.close()
        fid = feed["id"]
        client.post(f"/admin/reader/feeds/{fid}/edit", data={
            "name": "Renamed", "xml_url": feed["xml_url"],
            "html_url": feed["html_url"], "section_id": str(feed["section_id"]),
            "has_paywall_cookie": "1",
        }, follow_redirects=False)
        lib = app_env._lib()
        try:
            after = lib.get_feed(fid)
        finally:
            lib.close()
    assert after["has_paywall_cookie"] == 1
    assert after["name"] == "Renamed"


def test_startup_hook_seeds_the_flags(app_env):
    with _client(app_env):
        lib = app_env._lib()
        try:
            flagged = [f for f in lib.list_feeds() if f["has_paywall_cookie"]]
        finally:
            lib.close()
    assert flagged


def test_checkbox_columns_are_centre_justified(app_env):
    """BRAND.md: checkbox/boolean-indicator columns centre, everything else
    stays left. (Read only came out of the table entirely along with the
    Archive Queue itself — 2026-09, PR 3.) 2026-09 follow-up: headers are
    now clickable sort buttons (a trailing indicator <span> sits between
    the label and </th>), so this checks each <th>'s own style attribute
    and content directly, rather than an exact "...>{label}</th>" tag."""
    with _client(app_env) as client:
        html = client.get("/admin/reader/feeds").text
    for field, label in (("cookie", "Cookie"), ("subscriber", "Subscriber")):
        m = re.search(rf'<th style="([^"]*)" data-sort="{field}"[^>]*>{label}<', html)
        assert m, f"no centred sortable <th> found for {label}"
        assert "text-align:center;" in m.group(1)
    assert "Read only</th>" not in html
    assert 'width:10%;" data-sort="name"' in html
    assert 'width:8%;" data-sort="section"' in html


# ---------------------------------------------------------------------------
# has_active_subscription — informational only
# ---------------------------------------------------------------------------

def test_subscription_flag_defaults_off_for_every_seeded_feed(seeded):
    assert all(f["has_active_subscription"] == 0 for f in seeded.list_feeds())


def test_seeding_marks_only_the_subscribed_source(seeded):
    result = seeded.seed_active_subscriptions()
    assert result["seeded"] is True

    on = [f for f in seeded.list_feeds() if f["has_active_subscription"]]
    assert [f["xml_url"] for f in on] == ["https://www.mostlymetrics.com/feed"]
    assert result["feeds"] == 1


def test_paywalled_but_unsubscribed_sources_stay_off(seeded):
    """The distinction the flag exists to record: Stratechery and Public Comps
    are paywalled (they get a cookie note) but not subscribed."""
    seeded.seed_paywall_cookie_flags()
    seeded.seed_active_subscriptions()
    for f in seeded.list_feeds():
        host = f["xml_url"]
        if "stratechery.com" in host or "publiccomps.com" in host:
            assert f["has_paywall_cookie"] == 1, "expected the cookie flag"
            assert f["has_active_subscription"] == 0


def test_subscription_seeding_is_flag_guarded(seeded):
    """A deliberately unchecked box stays unchecked across restarts."""
    seeded.seed_active_subscriptions()
    mm = [f for f in seeded.list_feeds() if f["has_active_subscription"]][0]
    seeded.set_feed_active_subscription(mm["id"], False)

    again = seeded.seed_active_subscriptions()
    assert again["seeded"] is False
    assert seeded.get_feed(mm["id"])["has_active_subscription"] == 0


def test_subscription_seeding_does_not_burn_its_flag_on_an_empty_table(lib):
    assert lib.seed_active_subscriptions() == {"seeded": False, "feeds": 0}
    lib.seed_feeds_from_opml(REPO_OPML)
    assert lib.seed_active_subscriptions()["seeded"] is True


def test_setting_the_flag_touches_only_that_column(seeded):
    mm = [f for f in seeded.list_feeds() if "mostlymetrics.com" in f["xml_url"]][0]
    seeded.set_feed_active_subscription(mm["id"], True)
    after = seeded.get_feed(mm["id"])
    for field in ("xml_url", "html_url", "name", "section_id",
                  "exclude_from_queue", "has_paywall_cookie"):
        assert after[field] == mm[field]


def test_flag_is_absent_from_the_generated_opml(seeded):
    seeded.seed_active_subscriptions()
    assert "has_active_subscription" not in seeded.opml_xml()


def test_toggling_the_flag_leaves_the_generated_opml_byte_identical(seeded):
    before = seeded.opml_xml()
    mm = [f for f in seeded.list_feeds() if "mostlymetrics.com" in f["xml_url"]][0]
    seeded.set_feed_active_subscription(mm["id"], True)
    assert seeded.opml_xml() == before


def test_nothing_outside_the_admin_surface_reads_the_flag(app_env):
    """One reader outside the admin surface, on purpose (2026-11): the
    subscriber-cookie check (linklib/authcheck.py) skips a domain whose feeds
    are all unticked. Any other reader should be a deliberate decision too, so
    this pins the list."""
    import pathlib as _pl
    root = _pl.Path(__file__).resolve().parents[1]
    readers = []
    for path in list((root / "linklib").glob("*.py")) + list((root / "scripts").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if "has_active_subscription" in text and path.name != "db.py":
            readers.append(path.name)
    assert readers == ["authcheck.py"], f"unexpected readers of the flag: {readers}"


def test_feed_table_has_an_active_subscription_column(app_env):
    with _client(app_env) as client:
        html = client.get("/admin/reader/feeds").text
    assert 'data-sort="subscriber"' in html   # the sortable <th> header
    assert 'name="has_active_subscription"' in html


def test_row_checkbox_reflects_the_seeded_state(app_env):
    with _client(app_env) as client:
        html = client.get("/admin/reader/feeds").text
        lib = app_env._lib()
        try:
            feeds = lib.list_feeds()
        finally:
            lib.close()
    expected = sum(1 for f in feeds if f["has_active_subscription"])
    assert expected == 1
    assert html.count('aria-label="Subscriber:') == len(feeds)


def test_row_toggle_posts_and_persists(app_env):
    with _client(app_env) as client:
        lib = app_env._lib()
        try:
            feed = [f for f in lib.list_feeds() if not f["has_active_subscription"]][0]
        finally:
            lib.close()
        fid = feed["id"]

        resp = client.post(f"/admin/reader/feeds/{fid}/subscription",
                           data={"has_active_subscription": "1"},
                           follow_redirects=False)
        assert resp.status_code == 303

        lib = app_env._lib()
        try:
            after = lib.get_feed(fid)
        finally:
            lib.close()
    assert after["has_active_subscription"] == 1
    assert after["xml_url"] == feed["xml_url"]


def test_row_toggle_unchecked_posts_nothing_and_clears(app_env):
    """An unchecked box posts no field at all, which is the off state."""
    with _client(app_env) as client:
        lib = app_env._lib()
        try:
            feed = [f for f in lib.list_feeds() if f["has_active_subscription"]][0]
        finally:
            lib.close()
        fid = feed["id"]

        client.post(f"/admin/reader/feeds/{fid}/subscription", data={},
                    follow_redirects=False)

        lib = app_env._lib()
        try:
            assert lib.get_feed(fid)["has_active_subscription"] == 0
        finally:
            lib.close()


def test_edit_form_round_trips_the_flag(app_env):
    with _client(app_env) as client:
        lib = app_env._lib()
        try:
            feed = [f for f in lib.list_feeds() if f["has_active_subscription"]][0]
        finally:
            lib.close()
        html = client.get(f"/admin/reader/feeds/{feed['id']}/edit").text
    assert 'name="has_active_subscription" value="1" checked' in html


def test_editing_a_feed_without_touching_the_flag_keeps_it(app_env):
    with _client(app_env) as client:
        lib = app_env._lib()
        try:
            feed = [f for f in lib.list_feeds() if f["has_active_subscription"]][0]
        finally:
            lib.close()
        fid = feed["id"]

        client.post(f"/admin/reader/feeds/{fid}/edit", data={
            "name": "Renamed", "xml_url": feed["xml_url"],
            "html_url": feed["html_url"], "section_id": str(feed["section_id"]),
            "has_paywall_cookie": "1" if feed["has_paywall_cookie"] else "",
            "has_active_subscription": "1",
        }, follow_redirects=False)

        lib = app_env._lib()
        try:
            after = lib.get_feed(fid)
        finally:
            lib.close()
    assert after["has_active_subscription"] == 1
    assert after["name"] == "Renamed"


def test_form_helper_copy_says_it_is_informational(app_env):
    with _client(app_env) as client:
        html = client.get("/admin/reader/feeds/new").text
    assert "as a note to yourself" in html
    assert "doesn&#x27;t affect fetching" in html or \
           "doesn't affect fetching" in html
    assert "Nothing in the app reads this" in html


def test_page_footnote_explains_the_flag(app_env):
    with _client(app_env) as client:
        html = client.get("/admin/reader/feeds").text
    assert "<strong>Subscriber</strong> says whether you pay for a source" in html


def test_mobile_labels_the_subscription_cell_unconditionally(app_env):
    """Unlike the cookie cell, a checkbox carries meaning in both states, so an
    unchecked box still needs its label in the stacked layout."""
    with _client(app_env) as client:
        html = client.get("/admin/reader/feeds").text
    assert '.ff-sub::before{content:"Subscriber"' in html


# ---------------------------------------------------------------------------
# Part 2: the Reader box's quadrants
