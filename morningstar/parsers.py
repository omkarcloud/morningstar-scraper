"""Raw JSON -> clean dicts for every /morningstar/* endpoint. Pure
functions, no I/O.

Fixtures (morningstar/fixtures/, captured 2026-12-10 from
www.morningstar.com and its data service; the prose in them, article and
news bodies, analyst notes and company descriptions, is cut to placeholders
or a first sentence, since the open-source kit ships these files): Apple (xnas:aapl, 0P000000GY)
for the stock endpoints, Vanguard 500 Index Admiral (xnas:vfiax,
FOUSA00L8W) for the fund endpoints, plus an ETF (SPY), a bond fund's
holdings (VBTLX), an OTC stock with a sparse page (otcm:tclhf) and the
not-found answers.

What the two upstreams write, and how it is read here:

  * the data service's keys are camelCase with odd capitals (sECYield,
    tNAInShareClassCurrency): snake() reads them all; tidy() applies it to a
    whole answer, turns numbers written as text into numbers, a midnight
    timestamp ("2026-09-30T05:00:00.000", midnight in Chicago) into its
    date, and the paid-only placeholder "_PO_" into null.
  * its tables come as rows of {label, datum[]} beside a list of column
    names: table_rows() pairs them up.
  * the site's own components carry `dataPoints`: {name: {value, locked,
    properties}}. A locked value is scrambled by the site (and changes on
    every call), so data_points() answers null for it.
"""
import re

from morningstar import refs
from scraper_utils.dates import iso_day, iso_utc
from scraper_utils.text import clean, multiline
from scraper_utils.values import as_dict, as_list, g, number

PAID = "_PO_"
_NO_VALUE = ("NA", "N/A", "n/a", "-", "--", "\u2014")       # how the data service writes "no value" in a text field

_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[a-z])(?=[0-9])")
_ODD_START_RE = re.compile(r"^[a-z][A-Z]{2,}")
_NUMBER_RE = re.compile(r"^-?(?:[1-9][0-9]*|0)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?$")
_MIDNIGHT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})T0[0-6]:00(?::00(?:\.0+)?)?Z?$")
_DATETIME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?)(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})?$")
# keys whose values stay text even when they look like a number
_TEXT_KEY_RE = re.compile(r"(?:^|_)(?:id|ticker|symbol|cusip|isin|code|name|title|label|phone|fax|slug|text|"
                          r"description|biography|summary|ratio|zip)$")

_RENAMES = {
    "sec_id": "security_id", "url": "link", "cur": "currency", "currency_id": "currency",
    "base_currency_id": "base_currency", "domicile_country_id": "domicile_country",
    "exchange_id": "exchange", "measure_map": "measures", "expense_waiver": "has_expense_waiver",
    "subadvised": "is_subadvised",
}
# presentation and bookkeeping keys of the data service, dropped everywhere
_NOISE = {"user_type", "template", "price_template", "sal_data_id", "data_point_id", "no_premium_china_fund",
          "is_restricted", "column_defs", "column_defs_labels", "currency_symbol", "as_of_label", "index_label"}


def snake(key):
    """A key as the upstream writes it -> snake_case: 'trailing1DayReturn'
    -> 'trailing_1_day_return', 'sECYield' -> 'sec_yield', 'basicEPS' ->
    'basic_eps', 'LastTurnoverDate' -> 'last_turnover_date', a `...Per`
    ending -> `..._percent`, a `...List` ending dropped."""
    key = str(key)
    if _ODD_START_RE.match(key):
        key = key[0].upper() + key[1:]
    out = _CAMEL_RE.sub("_", key).replace("-", "_").replace(" ", "_").lower()
    out = re.sub(r"[^a-z0-9_]+", "_", out).strip("_")
    out = re.sub(r"_+", "_", out)
    if out.endswith("_per"):
        out = out[:-4] + "_percent"
    if out.endswith("_list") and len(out) > 5:
        out = out[:-5]
    return _RENAMES.get(out, out)


def moment(value):
    """A timestamp as either upstream writes it -> ISO text: a midnight
    marker -> the date; a time with an offset -> UTC ('...Z'); a time
    without one stays as written, to the second. None for anything else."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    found = _MIDNIGHT_RE.match(value)
    if found:
        return found.group(1)
    found = _DATETIME_RE.match(value)
    if not found:
        return iso_day(value)
    if found.group(2):
        return iso_utc(value)
    stamp = found.group(1)
    return stamp if len(stamp) == 19 else stamp + ":00"


def _rounded(value):
    """A float to six places, a whole one as an int (the upstreams write
    0.30660000000000004 and 2398.0); None for NaN and infinity."""
    return number(round(value, 6)) if value == value and abs(value) != float("inf") else None


def value_of(value, key=""):
    """One scalar of the data service: the paid-only placeholder and ''
    -> None, a timestamp -> moment(), a number written as text -> a number
    (unless `key` names a text: an id, a ticker, a name)."""
    if not isinstance(value, str):
        return _rounded(value) if isinstance(value, float) else value
    text = value.strip()
    if not text or text == PAID or text in _NO_VALUE:
        return None
    if _MIDNIGHT_RE.match(text) or _DATETIME_RE.match(text):
        return moment(text)
    if _NUMBER_RE.match(text) and not _TEXT_KEY_RE.search(key):
        return _rounded(float(text))
    return text


def tidy(value, key="", drop=()):
    """A whole answer of the data service, cleaned: keys through snake(),
    scalars through value_of(), noise keys and the keys in `drop` (snake
    names) left out."""
    if isinstance(value, dict):
        out = {}
        for raw_key, item in value.items():
            name = snake(raw_key)
            if name in _NOISE or name in drop:
                continue
            out[name] = tidy(item, name, drop)
        return out
    if isinstance(value, list):
        return [tidy(item, key, drop) for item in value]
    return value_of(value, key)


def has_values(value):
    """True when a cleaned value holds anything but nulls and empty containers."""
    if isinstance(value, dict):
        return any(has_values(v) for v in value.values())
    if isinstance(value, list):
        return any(has_values(v) for v in value)
    return value is not None


def table_rows(rows, columns, level=0):
    """The data service's table rows ({label, datum[], subLevel[]}) -> a flat
    list of {name, level, values: [{period, value}]}, children after their
    parent. `columns` are the period names, aligned with each datum; a
    column named None is left out."""
    out = []
    for row in as_list(rows):
        if not isinstance(row, dict):
            continue
        datum = row.get("datum")
        if isinstance(datum, list):
            values = [{"period": period, "value": value_of(datum[i] if i < len(datum) else None)}
                      for i, period in enumerate(columns) if period is not None]
            out.append({"name": clean(row.get("label")), "level": level, "values": values})
            out += table_rows(row.get("subLevel"), columns, level + 1)
        else:
            # a heading without figures ("IncomeStatement"): its children are the rows
            out += table_rows(row.get("subLevel"), columns, level)
    return out


def data_points(points):
    """The site's `dataPoints` -> {name: value}: 'priceToEarnings[normalized]'
    -> price_to_earnings_normalized. A locked (paid) point is null."""
    out = {}
    for key, point in as_dict(points).items():
        if not isinstance(point, dict):
            continue
        name = snake(str(key).replace("[", "_").replace("]", ""))
        out[name] = None if point.get("locked") else _point_value(point.get("value"))
    return out


def _point_value(value):
    if isinstance(value, str):
        return moment(value) if _DATETIME_RE.match(value.strip()) else clean(value)
    if isinstance(value, float):
        return _rounded(value)
    if isinstance(value, list):
        return [_point_value(v) for v in value]
    return value


# ---- securities ----------------------------------------------------------------------

def parse_security(raw):
    """One security as the site's search, id lookup, page header or a list
    of related securities writes it -> the identity block every answer
    opens with. None for a row without a name and without an id."""
    raw = as_dict(raw)
    get = lambda *names: next((raw[n] for n in names if raw.get(n) not in (None, "")), None)
    investment_type = get("investmentType", "universe", "securityType")
    ticker, exchange = get("ticker", "tradingSymbol"), get("exchange")
    name = clean(get("name", "securityName", "investmentName"))
    security_id = get("securityID", "securityId", "secId")
    performance_id = get("performanceID", "performanceId")
    if not name and not security_id and not performance_id:
        return None
    return {
        "name": name,
        "ticker": ticker,
        "exchange": exchange,
        "exchange_name": clean(raw.get("exchangeName")),
        "exchange_country": raw.get("exchangeCountry"),
        "type": refs.kind_name(investment_type),
        "security_id": security_id,
        "performance_id": performance_id,
        "company_id": raw.get("companyID"),
        "fund_id": get("fundID", "fundId"),
        "isin": raw.get("isin"),
        "cusip": raw.get("cusip"),
        "currency": raw.get("baseCurrency"),
        "link": refs.security_link(investment_type, exchange, ticker),
    }


def brief_security(raw):
    """A security named inside another record (a news item's, an article's):
    name, ticker, exchange, kind, id and link. None for a row without a name."""
    security = parse_security(raw)
    if security is None or not security["name"]:
        return None
    return {key: security[key] for key in ("name", "ticker", "exchange", "type", "security_id", "link")}


_RECORD_KEYS = ("name", "ticker", "exchange", "exchange_country", "type", "security_id", "performance_id",
                "isin", "cusip", "link")


def security_record(raw):
    """The record the API keeps of a symbol and opens every stock and fund
    answer with: parse_security()'s identity keys, plus the site's own type
    code (`investment_type`, which chooses the data-service path and is not
    part of an answer). None for a row without a name and without an id."""
    raw = as_dict(raw)
    security = parse_security(raw)
    if security is None:
        return None
    record = {key: security[key] for key in _RECORD_KEYS}
    record["investment_type"] = raw.get("investmentType") or raw.get("universe")
    return record


def best_ticker_match(payload, ticker):
    """The row of a suggestions answer whose ticker is `ticker` (any case):
    the first one listed in the USA, else the first. None when no row has it."""
    wanted = ticker.upper()
    rows = [as_dict(r.get("value")) for r in as_list(as_dict(payload).get("results"))
            if isinstance(r, dict) and r.get("type") == "security"]
    exact = [r for r in rows if str(r.get("ticker") or "").upper() == wanted]
    if not exact:
        return None
    return next((r for r in exact if r.get("exchangeCountry") == "USA"), exact[0])


def suggestion_match(payload, symbol):
    """The row of a suggestions answer that IS `symbol`: for 'xnas:aapl' the
    row on that exchange with that ticker, for an id the row that carries it
    as either of its ids. None when no row is."""
    rows = [as_dict(r.get("value")) for r in as_list(as_dict(payload).get("results"))
            if isinstance(r, dict) and r.get("type") == "security"]
    if ":" in symbol:
        exchange, _, ticker = symbol.partition(":")
        same = lambda r: (str(r.get("exchange") or "").lower(), str(r.get("ticker") or "").lower()) == \
            (exchange.lower(), ticker.lower())
    else:
        same = lambda r: symbol in (r.get("performanceID"), r.get("securityID"))
    return next((r for r in rows if same(r)), None)


def identity(security):
    """The public part of a kept security record (security_record's extra key left out)."""
    return {k: v for k, v in security.items() if k != "investment_type"}


_SEARCH_ROW_KEYS = ("name", "ticker", "exchange", "exchange_name", "exchange_country", "type", "security_id",
                    "performance_id", "company_id", "isin", "currency", "link")


def search_row(raw):
    """A security as the site's search lists it (it sends no CUSIP and no
    fund id there); `currency` is filled where the search names one."""
    security = parse_security(raw)
    return {key: security[key] for key in _SEARCH_ROW_KEYS} if security else None


def parse_suggestions(payload):
    rows = [search_row(r.get("value")) for r in as_list(as_dict(payload).get("results"))
            if isinstance(r, dict) and r.get("type") == "security"]
    return [r for r in rows if r]


def _pagination(payload, page, limit):
    count = payload.get("count")
    total = count if isinstance(count, int) else None
    pages = None if total is None else min(-(-total // limit), 100)
    return {"page": page, "items_per_page": limit, "total_pages": pages, "total_count": total}


def parse_symbol_search(payload, page, limit):
    """A search page filtered to one kind of security -> rows + pagination."""
    payload = as_dict(payload)
    rows = []
    for row in as_list(payload.get("results")):
        if isinstance(row, dict) and row.get("type") == "security":
            security = search_row(row.get("value"))
            if security:
                security.pop("currency", None)      # the result page names no currency (the suggestions do, for some)
                security["has_analyst_report"] = g(row, "value", "hasReport", default=None)
                rows.append(security)
    return {"symbols": rows, "pagination": _pagination(payload, page, limit)}


# ---- articles and news ---------------------------------------------------------------

def _authors(credits):
    out = []
    for author in as_list(as_dict(credits).get("by")):
        if isinstance(author, dict) and (author.get("name") or author.get("byline")):
            out.append({
                "id": author.get("id"),
                "name": clean(author.get("name") or author.get("byline")),
                "title": clean(author.get("title") or author.get("jobTitle")),
                "link": refs.site_link(author.get("canonicalURL")),
            })
    return out


def _image(promo):
    image = as_dict(as_dict(promo).get("image"))
    return {"link": image.get("src"), "caption": clean(image.get("alt") or image.get("caption")),
            "credit": clean(image.get("copyright"))} if image.get("src") else None


def parse_story(raw):
    """One of the site's own articles as a list writes it (a search row, a
    page's stories) -> a row. None without a title."""
    raw = as_dict(raw)
    title = clean(g(raw, "headline", "title", default=None))
    if not title:
        return None
    return {
        "id": raw.get("id"),
        "title": title,
        "subtitle": clean(g(raw, "headline", "subtitle", default=None)),
        "link": refs.site_link(raw.get("canonicalURL") or raw.get("websiteURL")),
        "format": (raw.get("format") or "").lower() or None,
        "published_at": moment(raw.get("displayDate")),
        "authors": _authors(raw.get("credits")),
        "image": _image(raw.get("promoItems")),
    }


def parse_article_search(payload, page, limit):
    """A search page filtered to the site's own articles -> rows + pagination."""
    payload = as_dict(payload)
    rows = [parse_story(r.get("value")) for r in as_list(payload.get("results"))
            if isinstance(r, dict) and r.get("type") == "story"]
    return {"articles": [r for r in rows if r], "pagination": _pagination(payload, page, limit)}


def _element_text(element):
    """The text of one content element of an article, or None (an embed, an image)."""
    kind = element.get("type")
    if kind in ("paragraph", "heading", "list-item", "quote", "text"):
        return clean(_inline_text(element))
    if kind == "list":
        items = [clean(_inline_text(i)) for i in as_list(element.get("children")) if isinstance(i, dict)]
        return "\n".join("- " + i for i in items if i) or None
    return None


def _inline_text(node):
    """The text of a node: its own text / content, else its children's."""
    if isinstance(node, str):
        return node
    if not isinstance(node, dict):
        return ""
    own = node.get("text") if isinstance(node.get("text"), str) else node.get("content")
    if isinstance(own, str):
        return own
    return "".join(_inline_text(child) for child in as_list(node.get("children")))


def parse_article(payload):
    """An article page -> the article with its text. None when the page holds none."""
    page = as_dict(as_dict(payload).get("page"))
    row = parse_story(page)
    if row is None:
        return None
    paragraphs = [t for t in (_element_text(e) for e in as_list(page.get("contentElements"))
                              if isinstance(e, dict)) if t]
    securities = [brief_security(s) for s in as_list(page.get("relatedSecurities"))]
    row.pop("format", None)
    return {
        **row,
        "updated_at": moment(page.get("updatedOn")),
        "text": "\n\n".join(paragraphs) or None,
        "sections": [clean(s.get("title")) for s in as_list(page.get("tableOfContents"))
                     if isinstance(s, dict) and s.get("title")],
        "tags": [clean(t.get("name")) for t in as_list(page.get("tags")) if isinstance(t, dict) and t.get("name")],
        "securities": [s for s in securities if s],
        "is_sponsored": page.get("sponsored") if isinstance(page.get("sponsored"), bool) else None,
        "language": page.get("language"),
    }


def parse_news_row(raw):
    """One news item as a list writes it. None without a title."""
    raw = as_dict(raw)
    title = clean(raw.get("title"))
    if not title:
        return None
    securities = [brief_security(s) for s in as_list(raw.get("securities"))]
    return {
        "id": raw.get("id"),
        "source_id": raw.get("sourceId"),
        "title": title,
        "link": refs.site_link(raw.get("websiteURL")) or (
            f"{refs.SITE}/news/{raw['sourceId']}/{raw['id']}" if raw.get("sourceId") and raw.get("id") else None),
        "source": clean(raw.get("sourceName")),
        "provider": clean(raw.get("providerName")),
        "published_at": moment(raw.get("publishedDate")),
        "securities": [s for s in securities if s],
    }


def parse_news_rows(rows):
    return [r for r in (parse_news_row(x) for x in as_list(rows)) if r]


def parse_news_item(payload):
    """A news page -> the item with its text. None when the page holds none."""
    page = as_dict(as_dict(payload).get("page"))
    row = parse_news_row(page)
    if row is None:
        return None
    paragraphs = []
    for node in as_list(page.get("body")):
        if isinstance(node, dict) and node.get("type") != "text":
            text = multiline(_inline_text(node)) if node.get("type") == "pre" else clean(_inline_text(node))
            if text:
                paragraphs.append(text)
    row["text"] = "\n\n".join(paragraphs) or None
    return row


# ---- stocks: the page's own components ------------------------------------------------

def _component(payload, name):
    """A component's payload when its own backend answered, else None."""
    component = as_dict(as_dict(as_dict(payload).get("components")).get(name))
    return component.get("payload") if component.get("status") == 200 else None


def _benchmark_rows(payload):
    """A `...VsBenchmarks` component -> [{ticker, <metric>: value}]: the stock
    first, then the companies the page compares it with."""
    rows = []
    for item in as_list(as_dict(payload).get("dataPoints")):
        if isinstance(item, dict):
            rows.append({"ticker": item.get("label"), **data_points(item.get("values"))})
    return rows


def _listed_rows(payload):
    """A component that lists securities as {meta, fields} -> rows of the
    identity plus the fields the page shows (a locked field is null)."""
    rows = []
    for item in as_list(as_dict(payload).get("results")):
        if not isinstance(item, dict):
            continue
        security = parse_security(item.get("meta") or item)
        if security is None:
            continue
        fields = data_points(item.get("fields") or item.get("dataPoints"))
        security["name"] = security["name"] or fields.get("name")
        for key in ("name", "ticker"):
            fields.pop(key, None)
        rows.append({**{k: security[k] for k in ("name", "ticker", "exchange", "type", "security_id",
                                                 "performance_id", "link")}, **fields})
    return rows


_HIDDEN_ROW_KEYS = ("stock_star_rating", "stock_star_rating_date", "economic_moat", "capital_allocation_rating",
                    "fair_value", "fair_value_uncertainty")


def parse_stock_page(payload):
    """The stock page's own data -> the parts stocks/details adds to the
    company profile: style, key statistics, shares, the companies the page
    compares the stock with and its industry peers. Morningstar's rating,
    fair value and moat are locked on the page and left out."""
    profile = as_dict(_component(payload, "profile"))
    facts = data_points(profile.get("dataPoints"))
    trading = data_points(as_dict(_component(payload, "tradingInformation")).get("dataPoints"))
    statistics = data_points(as_dict(_component(payload, "keyStatistics")).get("dataPoints"))
    comparisons = {}
    for name, key in (("valuationVsBenchmarks", "valuation"), ("profitabilityVsBenchmarks", "profitability"),
                      ("financialStrengthVsBenchmarks", "financial_strength")):
        for row in _benchmark_rows(_component(payload, name)):
            comparisons.setdefault(row["ticker"], {"ticker": row["ticker"]})[key] = {
                k: v for k, v in row.items() if k != "ticker"}
    drop = lambda rows: [{k: v for k, v in row.items() if k not in _HIDDEN_ROW_KEYS} for row in rows]
    peers = as_dict(_component(payload, "industryPeers"))
    return {
        "description": clean(profile.get("companyProfile")),
        "sector": facts.get("sector"),
        "industry": facts.get("industry"),
        "style_box": facts.get("stock_style_box"),
        "employees": facts.get("total_employees"),
        "website": facts.get("website"),
        "shares_outstanding": trading.get("total_shares_outstanding"),
        "key_statistics": statistics or None,
        "comparisons": list(comparisons.values()),
        "competitors": drop(_listed_rows(_component(payload, "competitors"))),
        "industry_peers_count": peers.get("count") if isinstance(peers.get("count"), int) else None,
        "industry_peers": drop(_listed_rows(peers)),
    }


def parse_company_profile(raw):
    """The data service's company profile -> description, sector, contact."""
    sections = as_dict(as_dict(raw).get("sections"))
    value = lambda name: value_of(as_dict(sections.get(name)).get("value"), "text")
    contact = as_dict(sections.get("contact"))
    website = clean(contact.get("url"))
    if website and not website.startswith("http"):
        website = "https://" + website
    address = ", ".join(p for p in (clean(contact.get("address1")), clean(contact.get("address2"))) if p)
    return {
        "description": clean(value("businessDescription")),
        "sector": value("sector"),
        "industry": value("industry"),
        "stock_type": value("stockType"),
        "employees": value_of(as_dict(sections.get("totalEmployees")).get("value")),
        "employees_date": moment(as_dict(sections.get("totalEmployees")).get("date")),
        "fiscal_year_end": moment(as_dict(sections.get("fiscalYearEnds")).get("value")),
        "most_recent_earnings_date": moment(as_dict(sections.get("mostRecentEarnings")).get("value")),
        "website": website,
        "email": clean(contact.get("email")),
        "phone": _phone(contact.get("phone")),
        "fax": _phone(contact.get("fax")),
        "address": address or None,
        "country": re.sub(r"\s*\(the\)$", "", clean(contact.get("country")) or "") or None,
    }


def _phone(value):
    """'T +1 408 996-1010' -> '+1 408 996-1010'."""
    text = clean(value)
    return re.sub(r"^[TF]\s+", "", text) or None if text else None


_QUOTE_KEYS = (
    ("price", "lastPrice"), ("currency", "currencyCode"), ("change", "dayChange"),
    ("change_percent", "dayChangePer"), ("open", "recentTradingDayOpenPrice"), ("day_high", "dayRangeHigh"),
    ("day_low", "dayRangeLow"), ("previous_close", "lastClose"), ("volume", "volume"),
    ("average_volume", "avgVolume"), ("year_high", "yearRangeHigh"), ("year_low", "yearRangeLow"),
    ("market_cap", "marketCap"), ("dividend_yield", "dividendYield"), ("bid", "bid"), ("bid_size", "bidSize"),
    ("ask", "ask"), ("ask_size", "askSize"), ("lot_size", "lotSize"), ("after_hours_price", "priceOfTradeAfter"),
    ("after_hours_time", "timeOfTradeAfter"), ("trading_status", "tradingStatus"),
    ("last_trading_day", "recentTradingDay"), ("last_update_time", "lastUpdateTime"),
    ("previous_close_date", "lastCloseAsOfDate"), ("listed_currency", "listedCurrency"),
    ("traded_currency", "tradedCurrency"), ("exchange", "exchangeID"), ("exchange_name", "exchangeName"),
    ("exchange_time_zone", "exchangeTimeZone"),
)
_WHOLE = ("volume", "average_volume")


def parse_quote(raw):
    """The data service's live quote of a stock -> prices as numbers, times
    in the exchange's own clock. None when the service has no quote
    (status "NA")."""
    raw = as_dict(raw)
    if raw.get("status") != "OK" and raw.get("lastPrice") is None:
        return None
    out = {}
    for name, key in _QUOTE_KEYS:
        value = value_of(raw.get(key), "name" if name in ("exchange", "exchange_name") else "")
        out[name] = round(value) if name in _WHOLE and isinstance(value, (int, float)) else value
    return out


# ---- stocks: tables of the data service ------------------------------------------------

def parse_financials(raw):
    """One financial statement -> its periods and rows. The periods a free
    visitor does not get (every figure the paid-only placeholder) are left out."""
    raw = as_dict(raw)
    columns = [str(c) for c in as_list(raw.get("columnDefs"))]
    figures = _all_datum(raw.get("rows"))
    paid = {i for i in range(len(columns))
            if figures and all(i < len(d) and d[i] == PAID for d in figures)}
    kept = [None if i in paid else c for i, c in enumerate(columns)]
    footer = as_dict(raw.get("footer"))
    return {
        "currency": footer.get("currency"),
        "unit": _magnitude(footer.get("orderOfMagnitude")),
        "fiscal_year_end": clean(footer.get("fiscalYearEndDate")),
        "periods": [c for c in kept if c is not None],
        "rows": table_rows(raw.get("rows"), kept),
    }


def _all_datum(rows):
    out = []
    for row in as_list(rows):
        if isinstance(row, dict):
            if isinstance(row.get("datum"), list):
                out.append(row["datum"])
            out += _all_datum(row.get("subLevel"))
    return out


def _magnitude(value):
    return {"Bil": "billion", "Mil": "million", "Tri": "trillion", "Million": "million", "Billion": "billion",
            "Thousand": "thousand"}.get(value, clean(value).lower() if clean(value) else None)


def parse_valuation(raw):
    """The valuation table -> one row per ratio with its yearly values, the
    current one, the 5-year average and the index's."""
    raw = as_dict(raw)
    collapsed, expanded = as_dict(raw.get("Collapsed")), as_dict(raw.get("Expanded"))
    columns = [str(c) for c in as_list(collapsed.get("columnDefs") or expanded.get("columnDefs"))][1:]
    special = {"Current": "current", "5-Yr": "five_year_average", "Index": "index"}
    years = [None if c in special else c for c in columns]
    rows = []
    for row in as_list(collapsed.get("rows")) + as_list(expanded.get("rows")):
        if not isinstance(row, dict) or not isinstance(row.get("datum"), list):
            continue
        datum = row["datum"]
        item = {"name": clean(row.get("label"))}
        for i, column in enumerate(columns):
            if column in special:
                item[special[column]] = value_of(datum[i] if i < len(datum) else None)
        item["values"] = [{"period": y, "value": value_of(datum[i] if i < len(datum) else None)}
                          for i, y in enumerate(years) if y is not None]
        rows.append(item)
    footer = as_dict(collapsed.get("footer"))
    return {
        "as_of_date": moment(footer.get("asOfDate")),
        "index_name": clean(footer.get("indexName")),
        "currency": footer.get("enterpriseValueCurrency"),
        "ratios": rows,
    }


# the data service's short and misspelt names, written out
_METRIC_NAMES = {
    "oper_income": "operating_income", "divident_per_share": "dividend_per_share",
    "cash_from_oper_activities": "cash_from_operating_activities",
    "cash_from_inv_activities": "cash_from_investing_activities",
    "cash_from_fin_activities": "cash_from_financing_activities",
    "cap_ex_as_per_of_sales": "capex_percent_of_sales",
    "operating_cf_growth_percent": "operating_cash_flow_growth_percent",
    "free_cf_per_sales": "free_cash_flow_percent_of_sales",
    "free_cash_flow_per_net_income": "free_cash_flow_to_net_income",
    "roa": "return_on_assets", "roe": "return_on_equity", "roic": "return_on_invested_capital",
}
_GROWTH_NAMES = {"revenue_percent": "revenue", "operating_income": "operating_income",
                 "net_income_percent": "net_income", "eps_percent": "eps"}


def parse_metric_list(raw, drop=("shares_outstanding_converted",), names=_METRIC_NAMES):
    """One of the key-metric answers ({currency, asOfDate, dataList: [...]})
    -> its rows, one per fiscal period; rows without a figure are left out."""
    rows = []
    for row in tidy(as_list(as_dict(raw).get("dataList")), drop=drop):
        if not isinstance(row, dict):
            continue
        row = {names.get(key, key): value for key, value in row.items()}
        period = row.pop("fiscal_period_year_month", None) or row.pop("fiscal_period_year", None)
        row.pop("fiscal_period_year", None)
        end = row.pop("fiscal_period_date", None) or row.pop("morningstar_ending_date", None)
        row.pop("morningstar_ending_date", None)
        if has_values(row):
            rows.append({"period": str(period) if period is not None else None, "period_end_date": end, **row})
    return rows


def parse_key_metrics(summary, growth, profitability, health, cash_flow):
    """The key-metrics tab: the financial summary (three lists) and the
    growth, profitability, financial-health and cash-flow tables. Any of
    the five may be None (its call had no data)."""
    summary = as_dict(summary)
    first = next((as_dict(x) for x in (summary, growth, profitability, health, cash_flow) if x), {})
    footer = as_dict(as_dict(summary.get("incomeStatementList")).get("footer"))
    return {
        "currency": first.get("currency"),
        "unit": _magnitude(footer.get("orderOfMagnitude")),
        "as_of_date": moment(first.get("asOfDate")),
        "next_fiscal_year_end": moment(first.get("expectedFiscalYearEnd")),
        "income_statement": parse_metric_list(summary.get("incomeStatementList")),
        "balance_sheet": parse_metric_list(summary.get("balanceSheetList")),
        "cash_flow": parse_metric_list(summary.get("cashFlowList")),
        "growth": parse_metric_list(growth, names=_GROWTH_NAMES),
        "profitability": parse_metric_list(profitability),
        "financial_health": parse_metric_list(health),
        "cash_flow_ratios": parse_metric_list(cash_flow),
    }


_DIVIDEND_COLUMNS = {"dividends.headers.current": "current", "dividends.headers.oneyearttm": "trailing_12_months",
                     "dividends.headers.fiveyear": "five_year_average"}
_DIVIDEND_KEYS = ("ex_dividend_date", "declaration_date", "record_date", "payable_date", "type", "amount")


def parse_dividends(raw, splits=None):
    """The dividends tab -> the yearly table, every payment, what is
    announced, and the stock's splits (`splits` is the split call's answer)."""
    raw = as_dict(raw)
    columns = [_DIVIDEND_COLUMNS.get(c, c) for c in as_list(raw.get("columnDefs_labels"))[1:]]
    payments = []
    data = as_dict(raw.get("dividendData"))
    for group in as_list(data.get("upcomingData")) + as_list(data.get("dividendHistory")):
        for datum in as_list(as_dict(group).get("datum")):
            if isinstance(datum, list):
                row = dict(zip(_DIVIDEND_KEYS, (value_of(v) for v in datum)))
                payments.append({key: row.get(key) for key in _DIVIDEND_KEYS})
    facts = {q.get("name"): value_of(q.get("value")) for q in as_list(raw.get("quoteData"))
             if isinstance(q, dict) and q.get("name")}
    footer = as_dict(raw.get("footer"))
    return {
        "currency": footer.get("distributionCurrency"),
        "as_of_date": moment(footer.get("asOfDate")),
        "dividend_yield": facts.get("dividendYield"),
        "has_dividend_reinvestment_plan": {"Yes": True, "No": False}.get(facts.get("divReinvestmentPlan")),
        "yearly": table_rows(raw.get("rows"), columns),
        "payments": payments,
        "splits": parse_splits(splits),
    }


def parse_splits(raw):
    raw = as_dict(raw)
    kinds = {"SS": "split", "SO": "spin_off"}
    rows = []
    for row in as_list(raw.get("splitHistory")) + as_list(raw.get("splitOffHistory")):
        if isinstance(row, dict):
            rows.append({"date": moment(row.get("date")), "ratio": clean(row.get("ratio")),
                         "type": kinds.get(row.get("splitType"), clean(row.get("splitType")))})
    return rows


def parse_ownership(raw):
    """One ownership list -> its holders. The last row of the site's list
    is the total of the rows above it; it is answered apart."""
    raw = as_dict(raw)
    rows, total = [], None
    for row in as_list(raw.get("rows")):
        if not isinstance(row, dict):
            continue
        item = {
            "name": clean(row.get("name")),
            "ticker": row.get("ticker"),
            "security_id": row.get("secId"),
            "type": refs.kind_name(row.get("securityType")),
            "percent_of_shares_held": value_of(row.get("totalSharesHeld")),
            "percent_of_assets": value_of(row.get("totalAssets")),
            "shares": value_of(row.get("currentShares")),
            "shares_change": value_of(row.get("changeAmount")),
            "shares_change_percent": value_of(row.get("changePercentage")),
            "date": moment(row.get("date")),
            "star_rating": value_of(row.get("starRating")),
            "country": row.get("domicileCountryId"),
        }
        if not row.get("secId") and not item["name"]:
            total = {k: item[k] for k in ("percent_of_shares_held", "shares", "shares_change")}
        else:
            rows.append(item)
    return {"holders": rows, "total": total}


def _compensation(person, years):
    """A person's pay table -> [{year, total, <kind>: amount}], years without a figure left out."""
    out = []
    totals = as_list(person.get("totalCompensation"))
    for i, year in enumerate(years):
        row = {"year": value_of(year), "total": value_of(totals[i] if i < len(totals) else None)}
        for part in as_list(person.get("compensation")):
            if isinstance(part, dict) and part.get("nameId"):
                datum = as_list(part.get("datum"))
                row[snake(part["nameId"])] = value_of(datum[i] if i < len(datum) else None)
        if any(v is not None for k, v in row.items() if k != "year"):
            out.append(row)
    return out


def parse_people(raw):
    """Key executives or the board -> people with their pay by year."""
    raw = as_dict(raw)
    years = as_list(raw.get("datesDef"))
    people = []
    for row in as_list(raw.get("rows")):
        if isinstance(row, dict) and row.get("name"):
            people.append({
                "id": row.get("personId"),
                "name": clean(row.get("name")),
                "title": clean(row.get("title")),
                "age": value_of(row.get("age")),
                "since": value_of(row.get("memberSince")),
                "shares_held": value_of(row.get("holding")),
                "committee": clean(row.get("committee")),
                "compensation": _compensation(row, years),
            })
    return {"currency": raw.get("currency"), "people": people}


_TRANSACTION_TYPES = {"S": "sale", "P": "purchase", "B": "purchase", "M": "option_exercise", "A": "award",
                      "F": "tax_withholding", "G": "gift", "D": "disposition", "C": "conversion", "X": "option_exercise"}


def parse_insider_transactions(raw):
    rows = []
    for row in as_list(raw):
        if isinstance(row, dict):
            rows.append({
                "date": moment(row.get("date")),
                "name": clean(row.get("name")),
                "title": clean(row.get("title")),
                "person_id": row.get("personId"),
                "type": _TRANSACTION_TYPES.get(row.get("tc")),
                "type_code": row.get("tc"),
                "shares": value_of(row.get("share")),
                "price": value_of(row.get("price")),
                "value": value_of(row.get("value")),
                "currency": row.get("currency"),
            })
    return rows


_RETURN_PERIODS = (("1_day", "trailing1DayReturn"), ("1_week", "trailing1WeekReturn"),
                   ("1_month", "trailing1MonthReturn"), ("3_month", "trailing3MonthReturn"),
                   ("6_month", "trailing6MonthReturn"), ("year_to_date", "trailingYearToDateReturn"),
                   ("1_year", "trailing1YearReturn"), ("3_year", "trailing3YearReturn"),
                   ("5_year", "trailing5YearReturn"), ("10_year", "trailing10YearReturn"),
                   ("15_year", "trailing15YearReturn"))


def parse_trailing_returns(raw):
    """A stock's trailing total returns -> one row per line of the site's
    table: the stock, its industry, the index, and the two differences."""
    raw = as_dict(raw)
    rows = []
    for row in as_list(raw.get("trailingTotalReturnsList")):
        if isinstance(row, dict):
            rows.append({"name": clean(row.get("name")),
                         "returns": [{"period": period, "value": value_of(row.get(key))}
                                     for period, key in _RETURN_PERIODS]})
    return {"as_of_date": moment(raw.get("returnDate")), "rows": rows}


def parse_earnings(raw, document=None):
    """The earnings tab -> the latest earnings-call summary, the link of
    its document and the dates of the earlier ones."""
    raw = as_dict(raw)
    return {
        "date": moment(raw.get("effectiveDate")),
        "summary_id": raw.get("summaryId"),
        "summary": multiline(raw.get("summary")),
        "document_id": raw.get("documentId"),
        "document_link": as_dict(document).get("presignedUrl"),
        "earlier": [{"summary_id": s.get("summaryId"), "date": moment(s.get("effectiveDate"))}
                    for s in as_list(raw.get("summaryLists")) if isinstance(s, dict) and s.get("summaryId")
                    and s.get("summaryId") != raw.get("summaryId")],
    }


def parse_stock_esg(raw):
    """A stock's ESG risk answer -> the score, its category, the
    controversy level and the issues the page names."""
    raw = as_dict(raw)
    issues = [clean(raw.get(f"notableIssue{i}")) for i in (1, 2, 3)]
    return {
        "esg_risk_score": value_of(raw.get("susEsgRiskScore")),
        "esg_risk_category": clean(raw.get("susEsgRiskCategory")),
        "esg_risk_globes": value_of(raw.get("susEsgRiskGlobes")),
        "as_of_date": moment(raw.get("asOfDate")),
        "sub_industry": clean(raw.get("subIndustry")),
        "highest_controversy_level": value_of(raw.get("comHighestControversyLevel")),
        "controversy_level": clean(raw.get("comControversyLevelDescriptor")),
        "controversy_topics": clean(raw.get("comHighestControversyTopics")),
        "controversy_as_of_date": moment(raw.get("controversyAsOfDate")),
        "notable_issues": [i for i in issues if i],
    }


# ---- prices --------------------------------------------------------------------------

_PRICE_KEYS = ("open", "high", "low", "close", "volume", "previous_close")


def parse_timeseries(series):
    """The chart service's rows -> [{date, open, high, low, close, volume, previous_close}]."""
    rows = []
    for row in as_list(series):
        if isinstance(row, dict) and row.get("date"):
            item = tidy(row)
            rows.append({"date": iso_day(str(row["date"])), **{k: item.get(k) for k in _PRICE_KEYS}})
    return rows


def parse_history_page(payload):
    """The site's own historical-data answer -> the same rows (it carries no previous close)."""
    rows = []
    for row in as_list(as_dict(payload).get("results")):
        if isinstance(row, dict) and row.get("datetime"):
            volume = value_of(row.get("volume"))
            rows.append({"date": iso_day(str(row["datetime"])), "open": value_of(row.get("openPrice")),
                         "high": value_of(row.get("highPrice")), "low": value_of(row.get("lowPrice")),
                         "close": value_of(row.get("closePrice")),
                         "volume": round(volume) if isinstance(volume, (int, float)) else None,
                         "previous_close": None})
    return sorted(rows, key=lambda r: r["date"] or "")


# ---- funds ---------------------------------------------------------------------------

_FUND_FACTS = (
    ("category", "categoryName"), ("status", "status"), ("share_class", "fundShareClassTypeName"),
    ("inception_date", "inceptionDate"), ("net_assets", "tNAInShareClassCurrency"), ("total_assets", "totalAsset"),
    ("star_rating", "morningstarRating"), ("star_rating_date", "morningstarRatingAsOfDate"),
    ("medalist_rating", "medalistRatingLabel"), ("medalist_rating_date", "medalistRatingDate"),
    ("expense_ratio", "expenseRatio"), ("adjusted_expense_ratio", "adjustedExpenseRatio"),
    ("prospectus_adjusted_expense_ratio", "prospectusAdjustedExpenseRatio"),
    ("management_expense_ratio", "managementExpenseRatio"),
    ("annual_report_net_expense_ratio", "annualReportNetExpenseRatio"),
    ("fee_level", "morningstarFeeLevel"), ("fee_level_broad", "morningstarFeeLevelBroad"), ("load", "load"),
    ("minimum_initial_investment", "minimumInitialInvestment"),
    ("sec_yield", "sECYield"), ("ttm_yield", "yield12Month"), ("seven_day_yield", "trailing7DayYield"),
    ("turnover_ratio", "lastTurnoverRatio"), ("total_leverage_ratio", "totalLeverageRatio"),
    ("equity_style_box", "equityStyleBox"), ("fixed_income_style_box", "fixedIncomeStyleBox"),
    ("prospectus_benchmark", "prospectusBenchmarkName"), ("morningstar_index", "index"),
    ("primary_index", "primaryIndexNameNew"), ("semi_annual_report_date", "semiAnnualReportDate"),
    ("sustainability_quintile", "sustainabilityFundQuintile"), ("sustainability_date", "sustainabilityAsOfDate"),
)


def parse_fund_quote(quote, realtime=None, meta=None):
    """A fund's quote -> the latest NAV and the fund's facts: category,
    size, star rating, expenses, yields, minimum investment, style box,
    benchmarks. Ratios and yields are fractions as the site sends them
    (0.0004 is 0.04%). Morningstar's medalist rating is paid-only and comes
    back null; the pillar scores behind it are not read."""
    quote, live, meta = as_dict(quote), as_dict(realtime), as_dict(meta)
    day_return = value_of(live.get("trailing1DayReturn"))
    if day_return is None and isinstance(quote.get("trailing1DayReturn"), (int, float)):
        day_return = _rounded(quote["trailing1DayReturn"] * 100)      # the quote writes it as a fraction
    out = {
        "nav": value_of(live.get("nav")) if live.get("nav") is not None else value_of(quote.get("nav")),
        "nav_date": moment(live.get("navEndDate")) or moment(quote.get("dayEndReturnDate")),
        "day_return_percent": day_return,
        "currency": meta.get("baseCurrencyId"),
        "asset_type": clean(meta.get("assetType") or quote.get("assetType")),
    }
    for name, key in _FUND_FACTS:
        out[name] = value_of(quote.get(key), "name" if name in ("category", "share_class", "load") else "")
    low_carbon = quote.get("isDesignatedLowCarbon")
    out["is_low_carbon"] = {"true": True, "false": False}.get(str(low_carbon).lower()) if low_carbon is not None \
        else None
    out["product_involvement_date"] = moment(quote.get("productInvolvementEffectiveDate"))
    out["product_involvement"] = [{"name": snake(name), "percent": value_of(share)} for name, share in
                                  as_dict(quote.get("topProductInvolvementCategories")).items()]
    out["category_id"] = meta.get("categoryId")
    out["domicile_country"] = meta.get("domicileCountryId")
    return out


def parse_fund_performance(table, trailing):
    """The performance tab -> yearly returns (fund, category, index, rank)
    and the trailing returns with the fund's star ratings."""
    table, trailing = as_dict(table), as_dict(trailing)
    grid = as_dict(table.get("table"))
    years = [str(c) for c in as_list(grid.get("columnDefs"))]
    lines = {r.get("label"): as_list(r.get("datum")) for r in as_list(grid.get("growth10KReturnData"))
             if isinstance(r, dict)}
    names = (("fund", "fund_return"), ("category", "category_return"), ("index", "index_return"),
             ("percentileRank", "percentile_rank"), ("fundNumber", "funds_in_category"))
    yearly = []
    for i, year in enumerate(years):
        row = {"year": "year_to_date" if year == "YTD" else year}
        for label, key in names:
            datum = lines.get(label) or []
            row[key] = value_of(datum[i] if i < len(datum) else None)
        yearly.append(row)
    periods = [snake(c) for c in as_list(trailing.get("columnDefs"))]
    series = (("totalReturnNAV", "return_nav"), ("totalReturnPrice", "return_price"),
              ("totalReturnCategory", "category_return"), ("totalReturnIndex", "index_return"),
              ("returnRank", "percentile_rank"), ("fundNumber", "funds_in_category"),
              ("investorReturn", "investor_return"), ("taxAdjustedReturn", "tax_adjusted_return"),
              ("taxCostRatio", "tax_cost_ratio"))
    rows = []
    for i, period in enumerate(periods):
        row = {"period": period}
        for key, name in series:
            datum = as_list(trailing.get(key))
            # the category and index lists are shorter: they have no 1-day and 1-week column
            shift = len(periods) - len(datum) if datum and len(datum) < len(periods) else 0
            row[name] = value_of(datum[i - shift]) if datum and 0 <= i - shift < len(datum) else None
        rows.append(row)
    return {
        "currency": table.get("baseCurrency"),
        "category_name": clean(table.get("categoryName") or trailing.get("categoryName")),
        "index_name": clean(table.get("indexName") or trailing.get("indexName")),
        "inception_date": moment(trailing.get("inceptionDate")),
        "star_rating": {
            "overall": trailing.get("overallMorningstarRating"),
            "three_year": trailing.get("morningstarRatingFor3Year"),
            "five_year": trailing.get("morningstarRatingFor5Year"),
            "ten_year": trailing.get("morningstarRatingFor10Year"),
            "date": moment(trailing.get("ratingDate")),
        },
        "yearly_returns": yearly,
        "trailing_returns_date": moment(trailing.get("fundReturnDate")),
        "trailing_returns": rows,
    }


_FLAG_KEY_RE = re.compile(r"(^|_)ep_used|extended_performance|is_add_extended_flag|_ep_flag$")


def _without_flags(value):
    """A cleaned answer without the data service's extended-performance flags."""
    if isinstance(value, dict):
        return {k: _without_flags(v) for k, v in value.items() if not _FLAG_KEY_RE.search(k)}
    if isinstance(value, list):
        return [_without_flags(v) for v in value]
    return value


def parse_fund_part(raw, drop=()):
    """One answer of a fund tab, cleaned (tidy) and without bookkeeping flags; None for None."""
    if raw is None:
        return None
    out = _without_flags(tidy(raw, drop=set(drop) | {"security_id", "master_portfolio_id", "fund_sub_type"}))
    return out if has_values(out) else None


def parse_allocation(raw):
    """The asset-allocation answer -> one row per asset class."""
    raw = as_dict(raw)
    rows = []
    for key, item in as_dict(raw.get("allocationMap")).items():
        if isinstance(item, dict):
            name = snake(re.sub(r"^AssetAlloc", "", str(key)))
            rows.append({"asset_class": name, "net": value_of(item.get("netAllocation")),
                         "long": value_of(item.get("longAllocation")), "short": value_of(item.get("shortAllocation")),
                         "category_long": value_of(item.get("longAllocationCategory")),
                         "index_long": value_of(item.get("longAllocationIndex")),
                         "target": value_of(item.get("targetAllocation"))})
    return {
        "asset_type": clean(raw.get("assetType")),
        "portfolio_date": moment(raw.get("portfolioDate")),
        "category_name": clean(raw.get("categoryName")),
        "index_name": clean(raw.get("indexName")),
        "allocations": rows,
    } if rows else None


def parse_sectors(raw):
    """The sector answer -> per asset type, the fund's, its category's and
    its index's weights."""
    out = {}
    for kind, block in as_dict(raw).items():
        if not isinstance(block, dict):
            continue
        part = {}
        for source, name in (("fundPortfolio", "fund"), ("categoryPortfolio", "category"),
                             ("indexPortfolio", "index")):
            cleaned = tidy(as_dict(block.get(source)))
            if has_values({k: v for k, v in cleaned.items() if k != "portfolio_date"}):
                part[name] = cleaned
        if part:
            out[snake(kind.lower())] = part
    return out or None


# what the holdings table of the page shows; the star rating and the moat of
# a holding are locked there ("Unlock") and are not read
_HOLDING_KEYS = (
    ("name", "securityName"), ("ticker", "ticker"), ("security_id", "secId"),
    ("performance_id", "performanceId"), ("type", "holdingType"), ("weight_percent", "weighting"),
    ("shares", "numberOfShare"), ("market_value", "marketValue"), ("shares_change", "shareChange"),
    ("currency", "currency"), ("country", "country"), ("sector", "sector"),
    ("bond_sector", "secondarySectorName"), ("bond_super_sector", "superSectorName"),
    ("one_year_return", "totalReturn1Year"), ("forward_pe", "forwardPERatio"),
    ("first_bought_date", "firstBoughtDate"), ("maturity_date", "maturityDate"), ("coupon", "coupon"),
    ("isin", "isin"), ("cusip", "cusip"),
)


def parse_holding(raw):
    raw = as_dict(raw)
    out = {}
    for name, key in _HOLDING_KEYS:
        out[name] = value_of(raw.get(key), "name" if name in ("name", "ticker", "isin", "cusip") else "")
    return out


def parse_holdings(raw, limit):
    """The holdings answer -> the portfolio's counts and its holdings,
    largest first, `limit` at most (the site sends equity, bond and other
    holdings as three lists)."""
    raw = as_dict(raw)
    rows = []
    for page in ("equityHoldingPage", "boldHoldingPage", "otherHoldingPage"):
        rows += [parse_holding(h) for h in as_list(as_dict(raw.get(page)).get("holdingList")) if isinstance(h, dict)]
    rows.sort(key=lambda r: -(r["weight_percent"] if isinstance(r["weight_percent"], (int, float)) else -1e9))
    summary = as_dict(raw.get("holdingSummary"))
    return {
        "portfolio_date": moment(summary.get("portfolioDate")),
        "currency": raw.get("baseCurrencyId"),
        "total_holdings": raw.get("numberOfHolding"),
        "equity_holdings": raw.get("numberOfEquityHolding"),
        "bond_holdings": raw.get("numberOfBondHolding"),
        "other_holdings": raw.get("numberOfOtherHolding"),
        "top_10_weight_percent": value_of(summary.get("topHoldingWeighting")),
        "turnover_percent": value_of(summary.get("lastTurnover")),
        "turnover_date": moment(summary.get("LastTurnoverDate")),
        "benchmark": clean(as_dict(raw.get("holdingActiveShare")).get("primaryProspectusBenchmark")),
        "holdings": rows[:limit],
    }


def _manager(raw):
    name = " ".join(p for p in (clean(raw.get("givenName")), clean(raw.get("middleName")),
                                clean(raw.get("familyName"))) if p)
    return {"id": raw.get("personId"), "name": name or None, "start_date": moment(raw.get("startDate")),
            "end_date": moment(raw.get("endDate"))}


def parse_fund_people(raw):
    """The people tab -> the managers, current and past, and the advisors."""
    raw = as_dict(raw)
    return {
        "inception_date": moment(raw.get("inceptionDate")),
        "manager_count": raw.get("managerCount"),
        "average_manager_tenure_years": value_of(raw.get("averageManagerTenure")),
        "longest_manager_tenure_years": value_of(raw.get("longestManagerTenure")),
        "women_on_team_percent": value_of(raw.get("womenOnTeams")),
        "advisor": clean(raw.get("advisorType")),
        "is_subadvised": {"0": False, "1": True}.get(str(raw.get("subadvised"))),
        "advisors": [{"id": a.get("advisorId"), "name": clean(a.get("advisorDisplayName"))}
                     for a in as_list(raw.get("advisorList")) if isinstance(a, dict)],
        "sub_advisors": [{"id": a.get("subAdvisorId"), "name": clean(a.get("subAdvisorName"))}
                         for a in as_list(raw.get("subAdvisorList")) if isinstance(a, dict)],
        "managers": [_manager(m) for m in as_list(raw.get("currentManagerList")) if isinstance(m, dict)],
        "past_managers": [_manager(m) for m in as_list(raw.get("pastManagerList")) if isinstance(m, dict)],
    }


def parse_fund_parent(summary, ratings, flows):
    """The parent tab -> the fund company, how its funds are rated and its
    yearly assets and flows. The lists of its best funds are paid-only
    (their names come back as the placeholder) and are not read."""
    summary = as_dict(summary)
    spread = [{"medalist_rating": clean(r.get("medalistRatingLabel")), "share_classes": r.get("shareClassCount"),
               "percent": value_of(r.get("percent"))}
              for r in as_list(ratings) if isinstance(r, dict) and r.get("medalistRatingLabel")]
    flows = as_dict(flows)
    yearly = []
    for row in as_list(flows.get("data")):
        if isinstance(row, dict):
            yearly.append({
                "year": row.get("yr"),
                "net_assets": value_of(row.get("naYr")), "net_assets_unit": _magnitude(row.get("naMagnitude")),
                "net_flows": value_of(row.get("nfYr")), "net_flows_unit": _magnitude(row.get("nfMagnitude")),
                "funds": row.get("numFund"), "market_share_percent": value_of(row.get("industryMarketShare")),
                "growth_rate_percent": value_of(row.get("growthRate")),
                "quarterly_net_flows": [value_of(row.get(f"nfQ{q}")) for q in (1, 2, 3, 4)],
            })
    return {
        "name": clean(summary.get("firmName")),
        "company_id": summary.get("companyId"),
        "market": clean(summary.get("marketName")),
        "currency": summary.get("currency"),
        "domicile_country": summary.get("domicileCountryId"),
        "funds": summary.get("numFund"),
        "net_assets": value_of(summary.get("netAsset")),
        "net_assets_a_year_ago": value_of(summary.get("netAssetTTM")),
        "net_flows_12_months": value_of(summary.get("netFlowTTM")),
        "asset_growth_rate": value_of(summary.get("assetGrowthRate")),
        "manager_retention_5_year_percent": value_of(summary.get("managerRetention5Year")),
        "rating_breakdown": spread,
        "flows_date": moment(flows.get("latestDate")),
        "yearly": yearly,
    }


# ---- markets -------------------------------------------------------------------------

def _valued_rows(payload):
    rows = []
    for item in as_list(as_dict(payload).get("results")):
        if not isinstance(item, dict):
            continue
        security = parse_security(item.get("meta"))
        fields = data_points(item.get("fields"))
        if security is None:
            continue
        rows.append({
            "name": fields.get("name") or security["name"],
            "ticker": security["ticker"], "exchange": security["exchange"],
            "security_id": security["security_id"], "link": security["link"],
            "price": fields.get("evaluated_price"), "fair_value": fields.get("fair_value"),
            "price_to_fair_value": fields.get("price_to_fair_value"),
            "star_rating": fields.get("stock_star_rating"),
        })
    return rows


def parse_fair_value(payload, chart=None):
    """The market fair-value page -> how far the market's price is above
    (+) or below (-) its fair value by day (-0.11 = 11% under), the sectors,
    and the under- and overvalued stocks the page lists."""
    sectors = [{"id": s.get("id"), "name": clean(s.get("name")), "description": clean(s.get("description")),
                "link": f"{refs.SITE}/sectors/{s['slug']}" if s.get("slug") else None}
               for s in as_list(_component(payload, "sectors")) if isinstance(s, dict)]
    under, over = as_dict(_component(payload, "undervaluedStocks")), as_dict(_component(payload, "overvaluedStocks"))
    points = [{"date": iso_day(str(p.get("datetime"))), "premium_to_fair_value": value_of(p.get("priceFairValue"))}
              for p in as_list(chart) if isinstance(p, dict) and p.get("datetime")]
    return {
        "market_valuation": sorted(points, key=lambda p: p["date"] or ""),
        "sectors": sectors,
        "undervalued_count": under.get("count") if isinstance(under.get("count"), int) else None,
        "undervalued_stocks": _valued_rows(under),
        "overvalued_count": over.get("count") if isinstance(over.get("count"), int) else None,
        "overvalued_stocks": _valued_rows(over),
    }
