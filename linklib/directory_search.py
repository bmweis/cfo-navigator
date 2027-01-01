"""Word-by-word search for the Toolbox directories (software now, communities
next). One set of rules, written twice: `search()` here for the MCP tools, and
`DIRECTORY_SEARCH_JS` for the public page, which filters in the browser. Both
read the same CONFIG, and tests/test_directory_search.py runs one query list
through both and requires the same ids in the same order.

The rules:
- The query is split into words. Hyphens, slashes and dots count as spaces, and
  filler words are dropped. Every word has to match, in any field.
- A word matches at the start of a word ("consol" finds "consolidation"), with
  simple endings ignored (cards/card, automation/automates). One- and
  two-letter words match whole words only, except in the name.
- A synonym (ap, accounts payable) matches any of its spellings. Short forms
  match whole words only, so "ap" never finds "apps".
- Results come back best first: name, then category, then feature names, then
  summary, then the long text. The caller's own order breaks ties.
- When nothing matches every word, the items matching the most words come back
  with closest=True, provided they match at least half.

No HTML, no database access, no dependencies.
"""
from __future__ import annotations

import json
import re
from typing import Callable, Iterable

CONFIG: dict = {
    "stop": ["a", "an", "and", "by", "for", "in", "of", "on", "or", "the", "to", "with",
             "software", "tool", "tools", "vendor", "vendors"],
    # Each group is one idea. A spelling of three letters or fewer matches
    # whole words only.
    "synonyms": [
        ["ap", "accounts payable"],
        ["ar", "accounts receivable"],
        ["rev rec", "revrec", "revenue recognition"],
        ["po", "purchase order"],
        ["fx", "foreign exchange"],
        ["gl", "general ledger"],
        ["rbac", "role based access control"],
        ["bva", "budget vs actuals", "budget versus actuals"],
        ["p2p", "procure to pay"],
        ["o2c", "order to cash"],
        ["q2c", "quote to cash"],
    ],
    # Tried in order; the first that leaves at least four letters wins.
    "suffixes": ["iations", "iation", "ations", "ation", "itions", "ition",
                 "ating", "ated", "ates", "ate", "ings", "ing", "ed"],
}

# Weights for the software directory's fields, shared with the page.
SOFTWARE_WEIGHTS = {"name": 8, "categories": 5, "features": 4, "summary": 3, "description": 1, "agent": 1}

_EXACT, _STEM = 10, 6


def normalize(text: str | None) -> str:
    """Lowercase words separated and padded by single spaces, so a word start
    is always " x" and a whole word " x "."""
    return " " + re.sub(r"[^a-z0-9&]+", " ", (text or "").lower()).strip() + " "


def stem(word: str) -> str:
    w = word
    if w.endswith("ies") and len(w) >= 6:
        return w[:-3]
    if re.search(r"(x|ch|sh|ss)es$", w) and len(w) >= 5:
        w = w[:-2]
    elif w.endswith("s") and not w.endswith("ss") and len(w) >= 4:
        w = w[:-1]
    for suffix in CONFIG["suffixes"]:
        if w.endswith(suffix) and len(w) - len(suffix) >= 4:
            w = w[:-len(suffix)]
            if re.search(r"([bdgmnprt])\1$", w):   # planning -> plann -> plan
                w = w[:-1]
            break
    return w


def parse(query: str) -> list[list[str]]:
    """The query as terms; each term is a list of accepted spellings."""
    rest = normalize(query)
    terms: list[tuple[int, list[str]]] = []
    for group in CONFIG["synonyms"]:
        for spelling in group:
            at = rest.find(f" {spelling} ")
            if at >= 0:
                terms.append((at, list(group)))
                # Same-length filler keeps later positions true.
                rest = rest[:at + 1] + "|" * len(spelling) + rest[at + 1 + len(spelling):]
                break
    words = [(m.start(), m.group()) for m in re.finditer(r"[a-z0-9&]+", rest)]
    kept = [(at, w) for at, w in words if w not in CONFIG["stop"]]
    if not kept and not terms:
        kept = words
    terms += [(at, [w]) for at, w in kept]
    return [alts for _, alts in sorted(terms, key=lambda t: t[0])]


def _quality(alts: list[str], text: str, is_name: bool) -> int:
    best = 0
    for alt in alts:
        whole = (len(alts) > 1 and len(alt) <= 3) or (len(alt) <= 2 and not is_name)
        if f" {alt} " in text or (not whole and f" {alt}" in text):
            return _EXACT
        # A name matches as typed: "billing" should not read as the vendor BILL.
        if not whole and not is_name and " " not in alt and f" {stem(alt)}" in text:
            best = _STEM
    return best


def score(terms: list[list[str]], phrase: str, fields: list[tuple[int, str]]) -> tuple[int, int]:
    """(words matched, score). `fields` is [(weight, normalized text)], the
    name first."""
    matched = total = 0
    for alts in terms:
        best = max(weight * _quality(alts, text, i == 0) for i, (weight, text) in enumerate(fields))
        matched += best > 0
        total += best
    if len(terms) > 1:
        total += max([weight * _EXACT for weight, text in fields if phrase in text] or [0])
    name = fields[0][1]
    if name == phrase:
        total += 200
    elif name.startswith(phrase[:-1]):
        total += 50
    return matched, total


def search(items: Iterable, query: str, fields_of: Callable[[object], list[tuple[int, str]]]) -> tuple[list, bool]:
    """(items best first, closest). An empty query returns everything in the
    order given. `fields_of(item)` returns [(weight, raw text)], name first."""
    items = list(items)
    terms = parse(query)
    if not terms:
        return items, False
    phrase = normalize(query)
    scored = []
    for item in items:
        fields = [(weight, normalize(text)) for weight, text in fields_of(item)]
        scored.append((*score(terms, phrase, fields), item))
    best = max((m for m, _, _ in scored), default=0)
    if best * 2 < len(terms) or best == 0:
        return [], False
    hits = [(total, item) for m, total, item in scored if m == best]
    hits.sort(key=lambda h: -h[0])   # stable: the order given breaks ties
    return [item for _, item in hits], best < len(terms)


def software_fields(tool: dict) -> list[tuple[int, str]]:
    """The software directory's searched fields. `tool["feature_names"]` is
    added by the caller (Library.feature_names_by_tool)."""
    w = SOFTWARE_WEIGHTS
    return [
        (w["name"], tool.get("name") or ""),
        (w["categories"], " ".join(tool.get("categories") or [])),
        (w["features"], " | ".join(tool.get("feature_names") or [])),
        (w["summary"], tool.get("summary") or ""),
        (w["description"], tool.get("description") or ""),
        (w["agent"], tool.get("agent_taxonomy_note") or ""),
    ]


# The browser's copy. Keep it line for line with the functions above.
DIRECTORY_SEARCH_JS = "var DS_CONFIG = " + json.dumps(CONFIG) + """;
function dsNormalize(text) {
  return ' ' + String(text || '').toLowerCase().replace(/[^a-z0-9&]+/g, ' ').trim() + ' ';
}
function dsEndsWith(w, s) { return w.length >= s.length && w.slice(-s.length) === s; }
function dsStem(word) {
  var w = word;
  if (dsEndsWith(w, 'ies') && w.length >= 6) return w.slice(0, -3);
  if (/(x|ch|sh|ss)es$/.test(w) && w.length >= 5) w = w.slice(0, -2);
  else if (dsEndsWith(w, 's') && !dsEndsWith(w, 'ss') && w.length >= 4) w = w.slice(0, -1);
  for (var i = 0; i < DS_CONFIG.suffixes.length; i++) {
    var s = DS_CONFIG.suffixes[i];
    if (dsEndsWith(w, s) && w.length - s.length >= 4) {
      w = w.slice(0, -s.length);
      if (/([bdgmnprt])\\1$/.test(w)) w = w.slice(0, -1);
      break;
    }
  }
  return w;
}
function dsParse(query) {
  var rest = dsNormalize(query);
  var terms = [];
  DS_CONFIG.synonyms.forEach(function (group) {
    for (var i = 0; i < group.length; i++) {
      var at = rest.indexOf(' ' + group[i] + ' ');
      if (at >= 0) {
        terms.push([at, group]);
        rest = rest.slice(0, at + 1) + new Array(group[i].length + 1).join('|') + rest.slice(at + 1 + group[i].length);
        break;
      }
    }
  });
  var words = [], re = /[a-z0-9&]+/g, m;
  while ((m = re.exec(rest))) words.push([m.index, [m[0]]]);
  var kept = words.filter(function (w) { return DS_CONFIG.stop.indexOf(w[1][0]) === -1; });
  if (!kept.length && !terms.length) kept = words;
  return terms.concat(kept).sort(function (a, b) { return a[0] - b[0]; }).map(function (t) { return t[1]; });
}
function dsQuality(alts, text, isName) {
  var best = 0;
  for (var i = 0; i < alts.length; i++) {
    var alt = alts[i];
    var whole = (alts.length > 1 && alt.length <= 3) || (alt.length <= 2 && !isName);
    if (text.indexOf(' ' + alt + ' ') !== -1 || (!whole && text.indexOf(' ' + alt) !== -1)) return 10;
    if (!whole && !isName && alt.indexOf(' ') === -1 && text.indexOf(' ' + dsStem(alt)) !== -1) best = 6;
  }
  return best;
}
function dsScore(terms, phrase, fields) {
  var matched = 0, total = 0;
  terms.forEach(function (alts) {
    var best = 0;
    fields.forEach(function (f, i) { best = Math.max(best, f[0] * dsQuality(alts, f[1], i === 0)); });
    if (best > 0) matched++;
    total += best;
  });
  if (terms.length > 1) {
    var bonus = 0;
    fields.forEach(function (f) { if (f[1].indexOf(phrase) !== -1) bonus = Math.max(bonus, f[0] * 10); });
    total += bonus;
  }
  var name = fields[0][1];
  if (name === phrase) total += 200;
  else if (name.indexOf(phrase.slice(0, -1)) === 0) total += 50;
  return [matched, total];
}
// fieldsOf(item) returns [[weight, normalized text], ...], the name first.
function directorySearch(items, query, fieldsOf) {
  var terms = dsParse(query);
  if (!terms.length) return {items: items.slice(), closest: false, active: false};
  var phrase = dsNormalize(query), best = 0;
  var scored = items.map(function (item, i) {
    var s = dsScore(terms, phrase, fieldsOf(item));
    best = Math.max(best, s[0]);
    return {matched: s[0], total: s[1], at: i, item: item};
  });
  if (best === 0 || best * 2 < terms.length) return {items: [], closest: false, active: true};
  var hits = scored.filter(function (h) { return h.matched === best; });
  hits.sort(function (a, b) { return b.total - a.total || a.at - b.at; });
  return {items: hits.map(function (h) { return h.item; }), closest: best < terms.length, active: true};
}
"""
