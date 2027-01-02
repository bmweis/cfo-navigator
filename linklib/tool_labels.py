"""The words for a Software vendor's profile fields, defined once (PR 2a.2).

Standing rule: the name of a field on the edit page is the name a visitor sees
on the profile, in Compare and over MCP. The admin edit page, the public
profile, Compare, the MCP `get_software` tool and the over-limit refusal
banner all read these constants, and `tests/test_software_labels.py` fails if
any of them drifts.

Labels only. No column, key, parameter or MCP field name (`agent_taxonomy`,
`summary`, `competitive_differentiation`) is derived from anything here, so
stored data, `matchmaker.py` and MCP clients are untouched.

A leaf module on purpose (no imports): `linklib/db.py`, `linklib/compare.py`
and `webapp/` all import it, and a leaf cannot start an import cycle.
"""

SHORT_SUMMARY = "Short summary"
DESCRIPTION = "Description"
# The agent field. Edit label, profile heading, MCP label.
AGENT = "What its agents do"
BOTTOM_LINE = "Bottom line"
COMPETITORS = "Competitors"
# Added with the label audit (follow-up to PR 2a.2).
KEY_FEATURES = "Key features"
# The separate products one vendor sells, and how each can be bought.
PRODUCTS = "Products"
SCREENSHOT = "Screenshot"
APP_SCREENSHOT = "App screenshot"
HOMEPAGE_SCREENSHOT = "Homepage screenshot"

# tool_products.sold_as -> what a visitor reads. "{requires}" is the vendor's
# other product this one needs. "unknown" is the only value allowed without a
# vendor page behind it (Library.clean_tool_product).
SOLD_AS = {
    "standalone": "Sold on its own",
    "add_on": "Needs {requires}",
    "bundle": "Sold only as a full package",
    "unknown": "Vendor doesn\u2019t say if it\u2019s sold on its own",
}


def sold_as_label(product: dict) -> str:
    """The public words for one product row's sold_as value."""
    return SOLD_AS[product["sold_as"]].format(requires=product.get("requires") or "")


# Primary use (issue #624): the one required category, the main reason someone
# buys the tool. The checkboxes beside it are the optional secondary tags.
PRIMARY_USE = "Primary use"
ALSO_USED_FOR = "Also used for"

# Grouping names. EYEBROW_AGENT names an eyebrow, not the field, so it is kept
# as it is and listed in the PR's copy table for review.
# Same words as the field: the Compare row shows the field name, once.
SECTION_AGENT = AGENT
EYEBROW_AGENT = "AI agent capabilities"
