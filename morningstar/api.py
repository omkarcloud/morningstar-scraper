"""The /morningstar/* endpoint functions (route_glue's route_table calls
them with the schema's loaded kwargs).

Every stock and fund endpoint starts from the symbol's record (name,
ticker, exchange, ids, kind), which is one small site call cached for a
week (`morningstar.security`); what follows are calls to the data service,
several at once where a tab of the site is made of several answers. An
answer opens with that record, so a caller can join endpoints on
`security_id`.

Caching (cache.cached_call) sits here, on every endpoint's answer, keyed
on the validated params.

The parts of an answer that come from their own upstream call are
optional where the site's page also shows the rest without them (the live
quote inside stocks/details, the fee history of an ETF): a part that
fails comes back null instead of failing the endpoint. The call an
endpoint is named after is not optional.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import config
from cache import cached_call
from morningstar import cache_config as ttl
from morningstar import parsers
from morningstar import refs
from morningstar.fetch import (MorningstarNotFound, MorningstarUpstreamError, fetch_article, fetch_component,
                               fetch_data, fetch_fair_value_chart, fetch_history_page, fetch_ids,
                               fetch_news_item, fetch_page, fetch_search, fetch_suggestions, fetch_timeseries,
                               HOLDINGS_TIMEOUT, QUOTE_TIMEOUT)
from scraper_utils import fanout

SEARCH_LIMIT = 50               # rows of a search page (the site's own maximum)
PAGE_HOLDINGS = 25              # the holdings a free visitor's page shows
OWNERSHIP_ROWS = 20             # the page asks for 20 holders; 50 and more answered the same 22 rows
WORKERS = 24                    # upstream calls at once across all requests (an endpoint fans out to 8 at most)

_OPTIONAL = (MorningstarNotFound, MorningstarUpstreamError)
_pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="morningstar")

_SEARCH_TYPE_NAMES = {code: name for name, code in refs.SEARCH_TYPES.items()}


def _parallel(fns):
    return fanout.on_pool(_pool, fns)


def _gather(mapping, optional=()):
    """{name: call} at once -> {name: answer}; the names in `optional` answer None on a failure."""
    return fanout.gather_optional(_parallel, mapping, optional, _OPTIONAL)


def _gather_any(mapping, nothing):
    """_gather() for an answer none of whose parts is required: every name
    answers None on a failure. When no part has data the security has none,
    NotFound(`nothing`); unless a part failed upstream: the service failed
    then, it did not say there is no data, and that failure is raised."""
    failures = []

    def noting(call):
        def run():
            try:
                return call()
            except MorningstarUpstreamError as error:
                failures.append(error)
                raise
        return run

    parts = _gather({name: noting(call) for name, call in mapping.items()}, optional=tuple(mapping))
    if not any(parts.values()):
        raise failures[0] if failures else MorningstarNotFound(nothing)
    return parts


# ---- the symbol's record -------------------------------------------------------------

def _resolve(symbol):
    if refs.symbol_form(symbol) == "ticker":
        row = parsers.best_ticker_match(fetch_suggestions(symbol), symbol)
        if row is None:
            raise MorningstarNotFound(f"no security with the ticker {symbol}; pass exchange:ticker (xnas:aapl) "
                                      "or a Morningstar id where a ticker is listed on several exchanges")
        # the search row names the listing; the id lookup has the full record (CUSIP, both ids)
        listed = row.get("performanceID") or row.get("securityID")
        try:
            full = fetch_ids(listed) if listed else None
        except MorningstarUpstreamError:
            full = None     # the id lookup's own backend timing out (see below): the search row is the record
        return parsers.security_record(full) or parsers.security_record(row)
    try:
        record = parsers.security_record(fetch_ids(symbol))
    except MorningstarUpstreamError:
        # the id lookup's own backend times out at times (HTTP 504 on 3 tries of 3 for an id while
        # the search answered, 2026-12-10): the search finds a security by its id or its ticker too
        query = symbol.partition(":")[2] or symbol
        record = parsers.security_record(parsers.suggestion_match(fetch_suggestions(query), symbol))
        if record is None:
            raise
    if record is None:
        raise MorningstarNotFound(f"security {symbol} not found")
    return record


def _security(symbol):
    """The symbol's record (cached). Unknown symbol -> NotFound."""
    return cached_call("morningstar.security", {"symbol": symbol}, _resolve, ttl.SECURITY_CACHE)


def _label(security):
    return security.get("ticker") or security.get("security_id") or security.get("name")


def _stock(symbol):
    security = _security(symbol)
    kind = security.get("investment_type")
    if kind not in refs.STOCK_TYPES:
        what = (refs.kind_name(kind) or "security of another kind").replace("_", " ")
        raise ValueError(f"symbol: {_label(security)} is a {what}, not a stock; "
                         + ("use the /morningstar/funds/* endpoints." if kind in refs.FUND_TYPES
                            else "the stock endpoints take stocks only."))
    return security


def _fund(symbol):
    security = _security(symbol)
    kind = security.get("investment_type")
    if kind not in refs.FUND_TYPES:
        what = (refs.kind_name(kind) or "security of another kind").replace("_", " ")
        raise ValueError(f"symbol: {_label(security)} is a {what}, not a fund; "
                         + ("use the /morningstar/stocks/* endpoints." if kind in refs.STOCK_TYPES
                            else "the fund endpoints take funds, ETFs and closed-end funds."))
    return security


def _stock_data(security, path, params=None, what="data", timeout=None):
    """One data-service call of a stock tab; `{id}` in the path is the stock's id."""
    sid = security.get("performance_id") or security.get("security_id")
    extra = {"timeout": timeout} if timeout else {}
    return fetch_data("stock", path.format(id=sid), sid, params, security_type="ST",
                      label=f"{what} of {_label(security)}", **extra)


def _fund_data(security, path, params=None, what="data", timeout=None):
    """One data-service call of a fund tab; `{id}` in the path is the fund's security id."""
    sid = security["security_id"]
    kind = security["investment_type"]
    extra = {"timeout": timeout} if timeout else {}
    return fetch_data(refs.data_kind(kind), path.format(id=sid), sid, params, security_type=kind, benchmark=True,
                      label=f"{what} of {_label(security)}", **extra)


def _share(security, **params):
    """The params of a call that names the security as shareClassId."""
    sid = (security.get("performance_id") if security.get("investment_type") in refs.STOCK_TYPES else None) \
        or security["security_id"]
    return {"shareClassId": sid, **params}


def _head(security, **extra):
    return {**parsers.identity(security), **extra}


# ---- symbols -------------------------------------------------------------------------

def _symbols_search(query, type, country, page):
    filters = {"investmentType": refs.SEARCH_TYPES[type]}
    if country:
        filters["exchangeCountry"] = country
    payload = fetch_search(query, page, SEARCH_LIMIT, filters)
    return {"query": query, "type": type, "country": country, **parsers.parse_symbol_search(payload, page, SEARCH_LIMIT)}


def symbols_search(**data):
    return cached_call("morningstar.symbols_search", data, _symbols_search, ttl.SEARCH_CACHE)


def _symbols_suggestions(query):
    return {"query": query, "symbols": parsers.parse_suggestions(fetch_suggestions(query))}


def symbols_suggestions(**data):
    return cached_call("morningstar.symbols_suggestions", data, _symbols_suggestions, ttl.SUGGESTIONS_CACHE)


def _history_from_page(security, interval, start, end):
    """The site's own one-year history, cut to the asked days. None when the
    page cannot serve the range (older than a year) or the security has no page."""
    path = refs.page_path(security.get("investment_type"), security.get("exchange"), security.get("ticker"), tab="")
    if not path or start < (date.today() - timedelta(days=366)).isoformat():
        return None
    rows = parsers.parse_history_page(fetch_history_page(path, interval))
    return [r for r in rows if r["date"] and start <= r["date"] <= end]


def _symbols_history(symbol, interval, start, end):
    security = _security(symbol)
    today = date.today()
    end = end or today.isoformat()
    year_before = (date.fromisoformat(end) - timedelta(days=365)).isoformat()
    start = start or year_before
    if not config.MORNINGSTAR_FULL_HISTORY:
        start = max(start, (today - timedelta(days=365)).isoformat())
    sid = security.get("performance_id") or security.get("security_id")
    try:
        prices = parsers.parse_timeseries(fetch_timeseries(sid, refs.INTERVALS[interval], start, end))
    except MorningstarUpstreamError as error:
        try:
            prices = _history_from_page(security, interval, start, end)
        except _OPTIONAL:
            prices = None
        if prices is None:
            raise error
    return _head(security, interval=interval, start=start, end=end, prices=prices)


def symbols_history(**data):
    return cached_call("morningstar.symbols_history", data, _symbols_history, ttl.HISTORY_CACHE)


# ---- stocks --------------------------------------------------------------------------

def _quote(security):
    quote = parsers.parse_quote(_stock_data(security, "realTime/v3/{id}/data", {"secExchangeList": ""}, "the quote",
                                            timeout=QUOTE_TIMEOUT))
    if quote is None:
        raise MorningstarNotFound(f"no quote for {_label(security)}")
    return quote


def _stocks_quote(symbol):
    security = _stock(symbol)
    return _head(security, **_quote(security))


def stocks_quote(**data):
    return cached_call("morningstar.stocks_quote", data, _stocks_quote, ttl.QUOTE_CACHE)


def _stock_page(security):
    path = refs.page_path("EQ", security.get("exchange"), security.get("ticker"))
    if not path:
        raise MorningstarNotFound(f"{_label(security)} has no page")
    return parsers.parse_stock_page(fetch_page(path))


def _stocks_details(symbol):
    security = _stock(symbol)
    parts = _gather({
        "profile": lambda: parsers.parse_company_profile(
            _stock_data(security, "data/companyProfile", _share(security), "the company profile")),
        "page": lambda: _stock_page(security),
        "quote": lambda: _quote(security),
    }, optional=("profile", "page", "quote"))
    profile, page = parts["profile"] or {}, parts["page"] or {}
    if not parts["profile"] and not parts["page"]:
        raise MorningstarUpstreamError(f"neither the profile nor the page of {_label(security)} answered")
    pick = lambda key: profile.get(key) if profile.get(key) is not None else page.get(key)
    return _head(
        security,
        description=pick("description"),
        sector=pick("sector"),
        industry=pick("industry"),
        style_box=page.get("style_box"),
        stock_type=profile.get("stock_type"),
        employees=pick("employees"),
        fiscal_year_end=profile.get("fiscal_year_end"),
        most_recent_earnings_date=profile.get("most_recent_earnings_date"),
        shares_outstanding=page.get("shares_outstanding"),
        website=page.get("website") or profile.get("website"),
        email=profile.get("email"),
        phone=profile.get("phone"),
        fax=profile.get("fax"),
        address=profile.get("address"),
        country=profile.get("country"),
        quote=parts["quote"],
        key_statistics=page.get("key_statistics"),
        comparisons=page.get("comparisons") or [],
        competitors=page.get("competitors") or [],
        industry_peers_count=page.get("industry_peers_count"),
        industry_peers=page.get("industry_peers") or [],
    )


def stocks_details(**data):
    return cached_call("morningstar.stocks_details", data, _stocks_details, ttl.STOCK_DETAILS_CACHE)


def _stocks_financials(symbol, statement, period, restated):
    security = _stock(symbol)
    params = _share(security, statementType=refs.STATEMENTS[statement], dataType=refs.PERIODS[period],
                    reportType="R" if restated else "A", locale="en")
    raw = _stock_data(security, "data/financials/detail", params, f"the {statement} statement")
    return _head(security, statement=statement, period=period, is_restated=bool(restated),
                 **parsers.parse_financials(raw))


def stocks_financials(**data):
    return cached_call("morningstar.stocks_financials", data, _stocks_financials, ttl.FUNDAMENTALS_CACHE)


def _stocks_key_metrics(symbol):
    security = _stock(symbol)
    share = _share(security)
    calls = {
        "summary": lambda: _stock_data(security, "data/keyMetrics/summary", {**share, "reportType": "A"},
                                       "the financial summary"),
        "growth": lambda: _stock_data(security, "data/keyStats/growthTable", share, "the growth table"),
        "profitability": lambda: _stock_data(security, "data/keyMetrics/profitabilityAndEfficiency", share,
                                             "the profitability table"),
        "health": lambda: _stock_data(security, "data/keyMetrics/financialHealth", share,
                                      "the financial-health table"),
        "cash_flow": lambda: _stock_data(security, "keyMetrics/cashFlow/{id}", None, "the cash-flow table"),
    }
    parts = _gather_any(calls, f"no key metrics for {_label(security)}")
    return _head(security, **parsers.parse_key_metrics(parts["summary"], parts["growth"], parts["profitability"],
                                                       parts["health"], parts["cash_flow"]))


def stocks_key_metrics(**data):
    return cached_call("morningstar.stocks_key_metrics", data, _stocks_key_metrics, ttl.FUNDAMENTALS_CACHE)


def _stocks_valuation(symbol):
    security = _stock(symbol)
    return _head(security, **parsers.parse_valuation(
        _stock_data(security, "data/valuation", _share(security), "the valuation table")))


def stocks_valuation(**data):
    return cached_call("morningstar.stocks_valuation", data, _stocks_valuation, ttl.DAILY_CACHE)


def _stocks_dividends(symbol):
    security = _stock(symbol)
    parts = _gather({
        "dividends": lambda: _stock_data(security, "data/dividends", _share(security), "the dividends"),
        "splits": lambda: _stock_data(security, "data/split", _share(security, locale="en"), "the splits"),
    }, optional=("splits",))
    return _head(security, **parsers.parse_dividends(parts["dividends"], parts["splits"]))


def stocks_dividends(**data):
    return cached_call("morningstar.stocks_dividends", data, _stocks_dividends, ttl.FUNDAMENTALS_CACHE)


def _stocks_ownership(symbol, holder, view):
    security = _stock(symbol)
    path = f"ownership/v1/{{id}}/{refs.OWNERSHIP_VIEWS[view]}/{refs.HOLDERS[holder]}/{OWNERSHIP_ROWS}/data"
    raw = _stock_data(security, path, None, f"the {view} {holder}")
    return _head(security, holder=holder, view=view, **parsers.parse_ownership(raw))


def stocks_ownership(**data):
    return cached_call("morningstar.stocks_ownership", data, _stocks_ownership, ttl.OWNERSHIP_CACHE)


def _stocks_executives(symbol):
    security = _stock(symbol)
    parts = _gather_any({
        "executives": lambda: _stock_data(security, "insiders/keyExecutives/{id}/data", None, "the executives"),
        "board": lambda: _stock_data(security, "insiders/boardOfDirectors/{id}/data", None, "the board"),
    }, f"no executives for {_label(security)}")
    executives, board = parsers.parse_people(parts["executives"]), parsers.parse_people(parts["board"])
    return _head(security, currency=executives["currency"] or board["currency"],
                 executives=executives["people"], board=board["people"])


def stocks_executives(**data):
    return cached_call("morningstar.stocks_executives", data, _stocks_executives, ttl.PEOPLE_CACHE)


def _stocks_insider_transactions(symbol):
    security = _stock(symbol)
    raw = _stock_data(security, "insiders/transactionHistory/{id}/data", None, "the insider transactions")
    return _head(security, transactions=parsers.parse_insider_transactions(raw))


def stocks_insider_transactions(**data):
    return cached_call("morningstar.stocks_insider_transactions", data, _stocks_insider_transactions,
                       ttl.INSIDER_CACHE)


def _stocks_performance(symbol, period):
    security = _stock(symbol)
    raw = _stock_data(security, "trailingTotalReturns/{id}/data", {"dataType": refs.RETURN_PERIODS[period]},
                      "the trailing returns")
    return _head(security, period=period, **parsers.parse_trailing_returns(raw))


def stocks_performance(**data):
    return cached_call("morningstar.stocks_performance", data, _stocks_performance, ttl.DAILY_CACHE)


def _stocks_sustainability(symbol):
    security = _stock(symbol)
    return _head(security, **parsers.parse_stock_esg(
        _stock_data(security, "esgRisk/{id}/data", None, "the ESG risk rating")))


def stocks_sustainability(**data):
    return cached_call("morningstar.stocks_sustainability", data, _stocks_sustainability, ttl.PEOPLE_CACHE)


def _stocks_earnings(symbol):
    security = _stock(symbol)
    raw = _stock_data(security, "earningFilings/{id}/data", None, "the earnings summary")
    document = None
    if isinstance(raw, dict) and raw.get("documentId"):
        try:
            document = _stock_data(security, f"earningFilings/detailDocument/{raw['documentId']}", None,
                                   "the earnings document")
        except _OPTIONAL:
            document = None
    return _head(security, **parsers.parse_earnings(raw, document))


def stocks_earnings(**data):
    return cached_call("morningstar.stocks_earnings", data, _stocks_earnings, ttl.FUNDAMENTALS_CACHE)


def _stocks_news(symbol):
    security = _stock(symbol)
    path = refs.page_path("EQ", security.get("exchange"), security.get("ticker"), tab="news")
    if not path:
        raise MorningstarNotFound(f"{_label(security)} has no news page")
    return _head(security, news=parsers.parse_news_rows(fetch_component(path, "news")))


def stocks_news(**data):
    return cached_call("morningstar.stocks_news", data, _stocks_news, ttl.NEWS_LIST_CACHE)


# ---- funds ---------------------------------------------------------------------------

_QUOTE_PARAMS = {"fundServCode": "", "showAnalystRatingChinaFund": "false", "showAnalystRating": "false",
                 "hideesg": "false", "region": ""}


def _funds_details(symbol):
    security = _fund(symbol)
    parts = _gather({
        "quote": lambda: _fund_data(security, "quote/v5/{id}/data", _QUOTE_PARAMS, "the quote"),
        "realtime": lambda: _fund_data(security, "quote/realTime/v1/{id}/data", {"secExchangeList": ""}, "the NAV"),
        "meta": lambda: _fund_data(security, "securityMetaData/{id}", None, "the fund record"),
    }, optional=("realtime", "meta"))
    return _head(security, **parsers.parse_fund_quote(parts["quote"], parts["realtime"], parts["meta"]))


def funds_details(**data):
    return cached_call("morningstar.funds_details", data, _funds_details, ttl.FUND_DETAILS_CACHE)


def _funds_performance(symbol):
    security = _fund(symbol)
    parts = _gather_any({
        "table": lambda: _fund_data(security, "data/performance/table",
                                    _share(security, secExchangeList="", limitAge="", hideYTD="false"),
                                    "the yearly returns"),
        "trailing": lambda: _fund_data(security, "data/trailingReturn",
                                       _share(security, duration="daily", limitAge=""), "the trailing returns"),
    }, f"no performance data for {_label(security)}")
    return _head(security, **parsers.parse_fund_performance(parts["table"], parts["trailing"]))


def funds_performance(**data):
    return cached_call("morningstar.funds_performance", data, _funds_performance, ttl.FUND_DAILY_CACHE)


def _fund_parts(security, calls, what):
    """Several answers of one fund tab at once, each cleaned; the endpoint
    is not found when none of them has data."""
    return _gather_any({name: (lambda c=call: parsers.parse_fund_part(c())) for name, call in calls.items()},
                       f"no {what} for {_label(security)}")


def _funds_risk(symbol):
    security = _fund(symbol)
    tenure = {"longestTenure": "false"}
    parts = _fund_parts(security, {
        "risk_score": lambda: _fund_data(security, "performance/riskScore/{id}/data", None, "the risk score"),
        "risk_vs_category": lambda: _fund_data(security, "performance/riskReturnSummary/{id}/data", None,
                                               "the risk summary"),
        "volatility": lambda: _fund_data(security, "performance/riskVolatility/{id}/data", tenure,
                                         "the volatility measures"),
        "market_volatility": lambda: _fund_data(security, "performance/marketVolatilityMeasure/{id}/data",
                                                {"year": 3, **tenure}, "the market volatility measures"),
    }, "risk data")
    return _head(security, **parts)


def funds_risk(**data):
    return cached_call("morningstar.funds_risk", data, _funds_risk, ttl.FUND_DAILY_CACHE)


def _funds_fees(symbol):
    security = _fund(symbol)
    region = {"region": ""}
    parts = _fund_parts(security, {
        "fee_level": lambda: _fund_data(security, "price/feeLevel/v1/{id}/data", region, "the fee level"),
        "other_fees": lambda: _fund_data(security, "price/otherFee/{id}/data", region, "the other fees"),
        "sales_fees": lambda: _fund_data(security, "price/salesFees/{id}/data", None, "the sales fees"),
        "expense_history": lambda: _fund_data(security, "price/historicalExpenses/{id}/data", None,
                                              "the expense history"),
        "cost_illustration": lambda: _fund_data(security, "price/costIllustration/{id}/data", None,
                                                "the cost illustration"),
        "taxes": lambda: _fund_data(security, "price/taxes/{id}/data", None, "the tax figures"),
    }, "fee data")
    return _head(security, **parts)


def funds_fees(**data):
    return cached_call("morningstar.funds_fees", data, _funds_fees, ttl.FUND_MONTHLY_CACHE)


def _funds_portfolio(symbol):
    security = _fund(symbol)
    share = _share(security)
    part = lambda call: (lambda: parsers.parse_fund_part(call()))
    calls = {
        "asset_allocation": lambda: parsers.parse_allocation(
            _fund_data(security, "data/process/asset", share, "the asset allocation")),
        "sectors": lambda: parsers.parse_sectors(
            _fund_data(security, "data/portfolio/sector", share, "the sector weights")),
        "stock_style": part(lambda: _fund_data(security, "process/stockStyle/v2/{id}/data", None, "the stock style")),
        "market_cap": part(lambda: _fund_data(security, "process/marketCap/{id}/data", None, "the market-cap mix")),
        "style_weights": part(lambda: _fund_data(security, "process/weighting/{id}/data", None,
                                                 "the style-box weights")),
        "ownership_zone": part(lambda: _fund_data(security, "data/process/ownershipZone", share,
                                                  "the ownership zone")),
        "factor_profile": part(lambda: _fund_data(security, "factorProfile/{id}/data", None, "the factor profile")),
    }
    parts = _gather_any(calls, f"no portfolio data for {_label(security)}")
    return _head(security, **parts)


def funds_portfolio(**data):
    return cached_call("morningstar.funds_portfolio", data, _funds_portfolio, ttl.FUND_MONTHLY_CACHE)


def _funds_holdings(symbol, limit):
    security = _fund(symbol)
    asked = limit if config.MORNINGSTAR_FULL_HOLDINGS else min(limit, PAGE_HOLDINGS)
    raw = _fund_data(security, "portfolio/holding/v2/{id}/data",
                     {"premiumNum": max(asked, 100), "freeNum": asked, "hideesg": "false"}, "the holdings",
                     timeout=HOLDINGS_TIMEOUT)
    return _head(security, **parsers.parse_holdings(raw, asked))


def funds_holdings(**data):
    return cached_call("morningstar.funds_holdings", data, _funds_holdings, ttl.FUND_MONTHLY_CACHE)


def _funds_people(symbol):
    security = _fund(symbol)
    raw = _fund_data(security, "people/{id}/data", {"locale": "en"}, "the managers")
    return _head(security, **parsers.parse_fund_people(raw))


def funds_people(**data):
    return cached_call("morningstar.funds_people", data, _funds_people, ttl.FUND_MONTHLY_CACHE)


def _funds_parent(symbol):
    security = _fund(symbol)
    parts = _gather({
        "summary": lambda: _fund_data(security, "parent/parentSummary/{id}/data", None, "the fund company"),
        "ratings": lambda: _fund_data(security, "parent/medalistRating/{id}/data", None,
                                      "the fund company's ratings"),
        "flows": lambda: _fund_data(security, "parent/graphData/{id}/data", None, "the fund company's flows"),
    }, optional=("ratings", "flows"))
    return _head(security, parent=parsers.parse_fund_parent(parts["summary"], parts["ratings"], parts["flows"]))


def funds_parent(**data):
    return cached_call("morningstar.funds_parent", data, _funds_parent, ttl.FUND_MONTHLY_CACHE)


def _funds_sustainability(symbol):
    security = _fund(symbol)
    part = parsers.parse_fund_part(_fund_data(security, "esgRisk/{id}/data", None, "the sustainability data"),
                                   drop={"category_id"})
    if part is None:
        raise MorningstarNotFound(f"no sustainability data for {_label(security)}")
    return _head(security, **part)


def funds_sustainability(**data):
    return cached_call("morningstar.funds_sustainability", data, _funds_sustainability, ttl.FUND_MONTHLY_CACHE)


# ---- news and articles ---------------------------------------------------------------

def _news_list():
    payload = fetch_page("/news")
    return {"news": parsers.parse_news_rows(payload.get("page"))}


def news_list(**data):
    return cached_call("morningstar.news_list", data, _news_list, ttl.NEWS_LIST_CACHE)


def _news_details(news):
    item = parsers.parse_news_item(fetch_news_item(news))
    if item is None:
        raise MorningstarNotFound(f"news {news} not found")
    return item


def news_details(**data):
    return cached_call("morningstar.news_details", data, _news_details, ttl.ARTICLE_CACHE)


def _articles_search(query, format, section, author, page):
    if not format and not section and not author:
        format = "article"
    filters = {}
    if format:
        filters["format"] = refs.ARTICLE_FORMATS[format]
    if section:
        filters["section"] = section
    if author:
        filters["author"] = author
    payload = fetch_search(query, page, SEARCH_LIMIT, filters)
    return {"query": query, "format": format, "section": section, "author": author,
            **parsers.parse_article_search(payload, page, SEARCH_LIMIT)}


def articles_search(**data):
    return cached_call("morningstar.articles_search", data, _articles_search, ttl.SEARCH_CACHE)


def _articles_details(article):
    section, slug = refs.article_parts(article)
    item = parsers.parse_article(fetch_article(section, slug))
    if item is None:
        raise MorningstarNotFound(f"article {article} not found")
    return item


def articles_details(**data):
    return cached_call("morningstar.articles_details", data, _articles_details, ttl.ARTICLE_CACHE)


# ---- markets -------------------------------------------------------------------------

def _markets_fair_value():
    parts = _gather({
        "page": lambda: fetch_page("/markets/fair-value"),
        "chart": fetch_fair_value_chart,
    }, optional=("chart",))
    return parsers.parse_fair_value(parts["page"], parts["chart"])


def markets_fair_value(**data):
    return cached_call("morningstar.markets_fair_value", data, _markets_fair_value, ttl.MARKETS_CACHE)

