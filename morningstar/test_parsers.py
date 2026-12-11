"""Offline tests for the Morningstar parsers, reference resolvers and value
helpers: every parser against the answers captured from the site on
2026-12-10 (morningstar/fixtures/). At the end, the endpoint functions of
api.py that are made of several upstream answers, with the transport and
the cache replaced by stand-ins."""
import gzip
import json
import os

import pytest

from morningstar import api, parsers, refs
from morningstar.fetch import MorningstarNotFound, MorningstarUpstreamError

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


def load(name):
    path = os.path.join(FIXTURES, name + ".json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    with gzip.open(path + ".gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def keys_are_snake(value):
    if isinstance(value, dict):
        return all(isinstance(k, str) and k == k.lower() and " " not in k and keys_are_snake(v)
                   for k, v in value.items())
    if isinstance(value, list):
        return all(keys_are_snake(v) for v in value)
    return True


def no_placeholder(value):
    if isinstance(value, dict):
        return all(no_placeholder(v) for v in value.values())
    if isinstance(value, list):
        return all(no_placeholder(v) for v in value)
    return value not in (parsers.PAID, "")


# ---- value helpers -------------------------------------------------------------------

@pytest.mark.parametrize("raw, expected", [
    ("trailing1DayReturn", "trailing_1_day_return"), ("sECYield", "sec_yield"),
    ("tNAInShareClassCurrency", "tna_in_share_class_currency"), ("basicEPS", "basic_eps"),
    ("LastTurnoverDate", "last_turnover_date"), ("revenueGrowthPer", "revenue_growth_percent"),
    ("fundExpenseHistoryList", "fund_expense_history"), ("for3Year", "for_3_year"), ("secId", "security_id"),
    ("url", "link"), ("ePUsedFor1YearFlag", "ep_used_for_1_year_flag"), ("repurchase_offer_frequency",
                                                                        "repurchase_offer_frequency"),
])
def test_snake(raw, expected):
    assert parsers.snake(raw) == expected


@pytest.mark.parametrize("raw, expected", [
    ("2026-09-30T05:00:00.000", "2026-09-30"),          # midnight in Chicago: a date
    ("2026-12-08T00:00Z", "2026-12-08"),
    ("2026-12-09T16:00:01.000", "2026-12-09T16:00:01"),  # the exchange's own clock, no offset
    ("2026-12-09T09:47:00-06:00", "2026-12-09T15:47:00Z"),
    ("2026-11-03T01:41:00+0000", "2026-11-03T01:41:00Z"),
    ("2026-11-12", "2026-11-12"), ("soon", None), (None, None), (5, None),
])
def test_moment(raw, expected):
    assert parsers.moment(raw) == expected


@pytest.mark.parametrize("raw, key, expected", [
    ("_PO_", "", None), ("", "", None), ("  ", "", None), ("59567.0000", "", 59567), ("0.27", "", 0.27),
    ("2.098366709E7", "", 20983667.09), ("-0.50275", "", -0.50275), ("005930", "", "005930"),
    ("182724", "person_id", "182724"), ("8306", "ticker", "8306"), ("4:1", "", "4:1"),
    (0.30660000000000004, "", 0.3066), (2398.0, "", 2398), (7, "", 7), (True, "", True), (None, "", None),
    ("2026-09-30T05:00:00.000", "", "2026-09-30"), ("Large Core", "", "Large Core"), ("NA", "", None),
    ("N/A", "", None), ("--", "", None),
])
def test_value_of(raw, key, expected):
    assert parsers.value_of(raw, key) == expected


def test_tidy_cleans_a_whole_answer():
    raw = {"secId": "F1", "userType": "Free", "sECYield": "0.0105", "medalistRating": "_PO_",
           "asOfDate": "2026-10-31T05:00:00.000", "rows": [{"dayChangePer": -0.5, "template": "x"}]}
    assert parsers.tidy(raw) == {"security_id": "F1", "sec_yield": 0.0105, "medalist_rating": None,
                                 "as_of_date": "2026-10-31", "rows": [{"day_change_percent": -0.5}]}
    assert parsers.tidy(raw, drop={"security_id"}).get("security_id") is None


def test_table_rows_flattens_children_and_skips_columns():
    rows = [{"label": "Top", "subLevel": [{"label": "A", "datum": ["_PO_", "1.5", None],
                                           "subLevel": [{"label": "B", "datum": ["_PO_", "2", "3"]}]}]}]
    assert parsers.table_rows(rows, [None, "2025", "TTM"]) == [
        {"name": "A", "level": 0, "values": [{"period": "2025", "value": 1.5}, {"period": "TTM", "value": None}]},
        {"name": "B", "level": 1, "values": [{"period": "2025", "value": 2}, {"period": "TTM", "value": 3}]},
    ]
    assert parsers.table_rows(None, ["2025"]) == []


def test_data_points_null_a_locked_value():
    points = {"priceToEarnings[normalized]": {"value": 39.272018}, "stockStarRating": {"value": 24, "locked": True},
              "website": {"value": "https://www.apple.com"}, "junk": "x"}
    assert parsers.data_points(points) == {"price_to_earnings_normalized": 39.272018, "stock_star_rating": None,
                                           "website": "https://www.apple.com"}
    assert parsers.data_points(None) == {}


# ---- references ----------------------------------------------------------------------

@pytest.mark.parametrize("raw, expected", [
    ("https://www.morningstar.com/stocks/xnas/aapl/quote", "xnas:aapl"),
    ("www.morningstar.com/etfs/arcx/spy/performance", "arcx:spy"),
    ("/funds/xnas/vfiax", "xnas:vfiax"), ("XNAS:AAPL", "xnas:aapl"), ("xnys:brk.b", "xnys:brk.b"),
    ("0p000000gy", "0P000000GY"), ("FOUSA00L8W", "FOUSA00L8W"), ("aapl", "AAPL"), ("brk.b", "BRK.B"),
])
def test_resolve_symbol(raw, expected):
    assert refs.resolve_symbol(raw) == expected


@pytest.mark.parametrize("raw", ["", "a b", "https://example.com/stocks/xnas/aapl/quote",
                                 "https://www.morningstar.com/markets/fair-value", "x" * 30, "aapl!"])
def test_resolve_symbol_rejects(raw):
    with pytest.raises(ValueError):
        refs.resolve_symbol(raw)


def test_symbol_forms_and_links():
    assert [refs.symbol_form(s) for s in ("xnas:aapl", "0P000000GY", "AAPL")] == ["listing", "id", "ticker"]
    assert refs.security_link("EQ", "XNAS", "AAPL") == "https://www.morningstar.com/stocks/xnas/aapl/quote"
    assert refs.security_link("FC", "XNAS", "FUND") == "https://www.morningstar.com/cefs/xnas/fund/quote"
    assert refs.security_link("XI", "SPI", "SPX") is None and refs.security_link("EQ", None, "AAPL") is None
    assert refs.page_path("FE", "ARCX", "SPY", tab="") == "/etfs/arcx/spy"
    assert refs.data_kind("FC") == "fund" and refs.data_kind("FE") == "etf" and refs.kind_name("XI") is None
    assert refs.site_link("/news/x") == "https://www.morningstar.com/news/x" and refs.site_link(None) is None


def test_resolve_news_and_article():
    link = "https://www.morningstar.com/news/dow-jones/202612092088/apple-challenges-eus-2-billion-antitrust-fine"
    assert refs.resolve_news(link) == refs.resolve_news("dow-jones/202612092088") == "dow-jones/202612092088"
    article = "/markets/why-has-stock-market-gotten-so-volatile"
    assert refs.resolve_article("https://www.morningstar.com" + article) == refs.resolve_article(article) == article
    assert refs.article_parts(article) == ("/markets", "why-has-stock-market-gotten-so-volatile")
    for bad in ("zzz", "https://www.morningstar.com/stocks/xnas/aapl/quote", "https://example.com/news/a/123456"):
        with pytest.raises(ValueError):
            refs.resolve_news(bad)
    for bad in ("nope", "https://www.morningstar.com/stocks/xnas/aapl/quote", "/news/dow-jones/202612092088"):
        with pytest.raises(ValueError):
            refs.resolve_article(bad)


def test_resolve_filters():
    assert refs.resolve_country("us") == refs.resolve_country("USA") == "USA" and refs.resolve_country("de") == "DEU"
    assert refs.resolve_section("Stocks") == "/stocks" and refs.resolve_section("/podcasts/the-long-view") == \
        "/podcasts/the-long-view"
    assert refs.resolve_author("7hatngx6t4qqy56nvlilp5p7ui") == "7HATNGX6T4QQY56NVLILP5P7UI"
    for call, bad in ((refs.resolve_country, "zzzz"), (refs.resolve_country, "zz"), (refs.resolve_section, "a b"),
                      (refs.resolve_author, "x")):
        with pytest.raises(ValueError):
            call(bad)


# ---- securities, search --------------------------------------------------------------

def test_security_record_of_a_stock_a_fund_an_etf_and_a_closed_end_fund():
    stock = parsers.security_record(load("ids_aapl")[0])
    assert stock == {**stock, "name": "Apple Inc", "ticker": "AAPL", "exchange": "XNAS", "type": "stock",
                     "security_id": "0P000000GY", "performance_id": "0P000000GY", "isin": "US0378331005",
                     "investment_type": "EQ", "link": "https://www.morningstar.com/stocks/xnas/aapl/quote"}
    fund = parsers.security_record(load("ids_vfiax")[0])
    assert (fund["type"], fund["security_id"], fund["performance_id"], fund["cusip"]) == \
        ("fund", "FOUSA00L8W", "0P00002YHQ", "922908710")
    assert list(parsers.identity(fund)) == ["name", "ticker", "exchange", "exchange_country", "type", "security_id",
                                            "performance_id", "isin", "cusip", "link"]
    assert parsers.security_record(load("ids_spy")[0])["type"] == "etf"
    closed = parsers.security_record(load("ids_closed_end_fund")[0])
    assert closed["type"] == "closed_end_fund" and closed["link"].endswith("/cefs/xnas/fund/quote")
    assert "investment_type" not in parsers.identity(stock)
    assert load("ids_not_found") == [] and parsers.security_record(None) is None


def test_symbol_search_page():
    out = parsers.parse_symbol_search(load("search_symbols_apple"), 1, 50)
    assert len(out["symbols"]) == 10 and out["symbols"][0]["ticker"] == "AAPL"
    assert out["symbols"][0]["has_analyst_report"] is True and out["symbols"][0]["exchange_name"] == "Nasdaq"
    assert out["pagination"] == {"page": 1, "items_per_page": 50, "total_pages": 8, "total_count": 355}
    assert keys_are_snake(out)
    empty = parsers.parse_symbol_search(load("search_no_result"), 1, 50)
    assert empty == {"symbols": [], "pagination": {"page": 1, "items_per_page": 50, "total_pages": 0,
                                                   "total_count": 0}}


def test_suggestions_and_the_ticker_match():
    rows = parsers.parse_suggestions(load("suggestions_apple"))
    assert rows[0]["ticker"] == "AAPL" and all(r["security_id"] or r["performance_id"] for r in rows)
    assert "cusip" not in rows[0] and "fund_id" not in rows[0]        # the search sends neither
    match = parsers.best_ticker_match(load("suggestions_ticker_aapl"), "aapl")
    assert match["ticker"] == "AAPL" and match["exchange"] == "XNAS"
    assert parsers.best_ticker_match(load("suggestions_ticker_aapl"), "ZZZZ") is None
    by_listing = parsers.suggestion_match(load("suggestions_ticker_aapl"), "xnas:aapl")
    by_id = parsers.suggestion_match(load("suggestions_ticker_aapl"), "0P000000GY")
    assert by_listing["ticker"] == by_id["ticker"] == "AAPL"
    assert parsers.suggestion_match(load("suggestions_ticker_aapl"), "xnys:aapl") is None
    assert parsers.suggestion_match(load("suggestions_no_result"), "0P000000GY") is None
    assert parsers.parse_suggestions(load("suggestions_no_result")) == []
    assert parsers.best_ticker_match(load("suggestions_no_result"), "AAPL") is None


# ---- articles, news ------------------------------------------------------------------

def test_article_search_page_and_a_page_past_the_end():
    out = parsers.parse_article_search(load("search_articles_apple"), 1, 50)
    first = out["articles"][0]
    assert len(out["articles"]) == 3 and first["format"] == "article" and first["link"].startswith(refs.SITE + "/")
    assert first["authors"][0]["name"] and first["image"]["link"].startswith("https://")
    assert first["published_at"] == "2026-11-12" and out["pagination"]["total_count"] > 2000
    past = parsers.parse_article_search(load("search_articles_past_end"), 60, 50)
    assert past["articles"] == [] and past["pagination"]["total_pages"] == 44


def test_article():
    out = parsers.parse_article(load("article"))
    assert out["title"] == "Why Has the Stock Market Gotten so Volatile?"
    assert out["link"] == "https://www.morningstar.com/markets/why-has-stock-market-gotten-so-volatile"
    assert out["published_at"] == "2026-11-27T17:58:17Z" and out["authors"][0]["name"] == "Tom Lauricella"
    # the fixture's text is cut to placeholders (the public kit ships it): its structure is the site's
    assert out["text"].startswith("Key Takeaways\n\n- The first point of the article.\n- The second point") and "<" not in out["text"]
    assert out["sections"][0] == "Key Takeaways" and "Stock Market" in out["tags"]
    assert out["securities"][0]["ticker"] and set(out["securities"][0]) == {"name", "ticker", "exchange", "type",
                                                                           "security_id", "link"}
    assert parsers.parse_article({"page": {}, "components": {}}) is None


def test_news_rows_and_item():
    rows = parsers.parse_news_rows(load("news_list")["page"])
    assert len(rows) == 50 and rows[0]["source_id"] == "dow-jones" and rows[0]["published_at"].endswith("Z")
    assert rows[0]["link"].startswith("https://www.morningstar.com/news/dow-jones/")
    stock_news = parsers.parse_news_rows(load("stock_news_aapl")["components"]["news"]["payload"])
    assert len(stock_news) == 20 and all(r["title"] for r in stock_news)
    item = parsers.parse_news_item(load("news_item"))
    assert item["id"] == "202612092088" and item["text"] == "By A Reporter\n\nThe first paragraph of the story."
    assert item["securities"][0]["ticker"] == "AAPL" and parsers.parse_news_item({"page": {}}) is None
    assert parsers.parse_news_rows(None) == []


# ---- stocks --------------------------------------------------------------------------

def test_stock_page_keeps_what_is_shown_and_drops_what_is_locked():
    out = parsers.parse_stock_page(load("stock_page_aapl"))
    assert out["sector"] == "Technology" and out["industry"] == "Consumer Electronics"
    assert out["website"] == "https://www.apple.com" and out["employees"] == 167000
    assert out["shares_outstanding"] == 14532182000 and out["key_statistics"]["price_to_sales"] == 10.829478
    assert out["key_statistics"]["dividend_payment_schedule"] == [2, 5, 8, 11]
    assert [c["ticker"] for c in out["comparisons"]] == ["AAPL", "005930", "MSFT"]
    assert out["comparisons"][0]["financial_strength"]["current_ratio"] == 1.0232
    assert out["competitors"][0]["name"] == "Samsung Electronics Co Ltd" and out["industry_peers_count"] == 67
    for row in out["competitors"] + out["industry_peers"]:
        assert not set(row) & {"stock_star_rating", "economic_moat", "fair_value"}
    assert out["industry_peers"][0]["market_cap"] > 0 and keys_are_snake(out)


def test_stock_page_of_a_sparse_listing_and_of_failed_components():
    sparse = parsers.parse_stock_page(load("stock_page_sparse_tclhf"))
    assert sparse["industry"] == "Consumer Electronics" and sparse["description"]
    failed = parsers.parse_stock_page(load("page_components_failed"))     # every component 500 / 504
    assert failed["description"] is None and failed["competitors"] == [] and failed["key_statistics"] is None


def test_company_profile():
    out = parsers.parse_company_profile(load("stock_company_profile_aapl"))
    assert out["website"] == "https://www.apple.com" and out["phone"] == "+1 408 996-1010"
    assert out["email"] == "tgala@apple.com" and out["address"].startswith("One Apple Park Way")
    assert out["country"] == "United States of America" and out["employees"] == 167000
    assert out["fiscal_year_end"] == "2027-09-25" and out["most_recent_earnings_date"] == "2026-09-30"
    assert parsers.parse_company_profile({})["website"] is None


def test_quote_of_a_us_stock_a_london_stock_and_an_unknown_id():
    out = parsers.parse_quote(load("stock_quote_aapl"))
    assert out["price"] == 352.27 and out["currency"] == "USD" and out["change_percent"] == -0.5028
    assert out["volume"] == 31715296 and out["market_cap"] == 5119251753140
    assert out["last_update_time"] == "2026-12-09T16:00:01" and out["last_trading_day"] == "2026-12-09"
    london = parsers.parse_quote(load("stock_quote_london_vod"))
    assert london["price"] == 502 and london["dividend_yield"] is None
    assert parsers.parse_quote(load("stock_quote_not_found")) is None      # status "NA", every value null


def test_financials_drop_the_paid_periods():
    out = parsers.parse_financials(load("stock_financials_income_annual_aapl"))
    assert out["periods"] == ["2022", "2023", "2024", "2025", "2026", "TTM"]     # 2017-2021 are paid-only
    assert (out["currency"], out["unit"], out["fiscal_year_end"]) == ("USD", "million", "09-25")
    gross = out["rows"][0]
    assert gross["name"] == "Gross Profit" and gross["level"] == 0
    assert gross["values"][0] == {"period": "2022", "value": 170782} and len(gross["values"]) == 6
    assert out["rows"][1]["level"] == 1 and no_placeholder(out)
    quarterly = parsers.parse_financials(load("stock_financials_income_quarterly_aapl"))
    assert quarterly["periods"][-2:] == ["Q4 2026", "TTM"]
    balance = parsers.parse_financials(load("stock_financials_balance_annual_aapl"))
    assert any(r["name"] == "Total Assets" for r in balance["rows"])
    assert parsers.parse_financials({}) == {"currency": None, "unit": None, "fiscal_year_end": None, "periods": [],
                                            "rows": []}


def test_valuation():
    out = parsers.parse_valuation(load("stock_valuation_aapl"))
    sales = out["ratios"][0]
    assert sales["name"] == "Price/Sales" and sales["current"] == 10.8295 and sales["index"] == 3.15
    assert sales["five_year_average"] == 7.9093 and sales["values"][0] == {"period": "2016", "value": 2.9542}
    assert len(out["ratios"]) == 10 and out["index_name"] == "Morningstar US Market TR USD"
    assert out["as_of_date"] == "2026-12-09"


def test_key_metrics():
    out = parsers.parse_key_metrics(load("stock_key_metrics_summary_aapl"), load("stock_key_metrics_growth_aapl"),
                                    load("stock_key_metrics_profitability_aapl"),
                                    load("stock_key_metrics_financial_health_aapl"),
                                    load("stock_key_metrics_cash_flow_aapl"))
    assert (out["currency"], out["unit"], out["as_of_date"]) == ("USD", "billion", "2026-09-30")
    last = out["income_statement"][-1]
    assert last["period"] == "TTM" and last["revenue"] == 478.83 and last["operating_income"] == 158.06
    assert last["dividend_per_share"] == 1.06 and "divident_per_share" not in last
    assert out["growth"][-1]["revenue"]["year_over_year"] == 15.06
    assert out["profitability"][0]["return_on_equity"] == 36.56
    assert out["cash_flow"][-1]["cash_from_operating_activities"] == 145.1
    assert keys_are_snake(out)
    only = parsers.parse_key_metrics(None, None, load("stock_key_metrics_profitability_aapl"), None, None)
    assert only["income_statement"] == [] and only["profitability"] and only["currency"] == "USD"


def test_dividends_and_splits():
    out = parsers.parse_dividends(load("stock_dividends_aapl"), load("stock_splits_aapl"))
    assert out["currency"] == "USD" and out["dividend_yield"] == 0.003
    assert out["has_dividend_reinvestment_plan"] is False
    assert out["yearly"][0]["name"] == "Dividend Per Share"
    assert out["yearly"][0]["values"][-3:] == [{"period": "current", "value": 1.05},
                                              {"period": "trailing_12_months", "value": 1.05},
                                              {"period": "five_year_average", "value": None}]
    assert out["payments"][0] == {"ex_dividend_date": "2026-11-12", "declaration_date": "2026-11-02",
                                  "record_date": "2026-11-12", "payable_date": "2026-11-16",
                                  "type": "Cash Dividend", "amount": 0.27}
    assert out["splits"][0] == {"date": "2020-08-31", "ratio": "4:1", "type": "split"} and len(out["splits"]) == 5
    assert parsers.parse_dividends(load("stock_dividends_aapl"), None)["splits"] == []


@pytest.mark.parametrize("fixture, first, total_percent", [
    ("stock_ownership_major_funds_aapl", "Vanguard 500 Index Investor", 14.452975),
    ("stock_ownership_major_institutions_aapl", None, 40.86577),
    ("stock_ownership_buying_funds_aapl", "DFA U.S. Core Equity 2 Instl", None),
])
def test_ownership(fixture, first, total_percent):
    out = parsers.parse_ownership(load(fixture))
    assert out["holders"] and all(h["name"] for h in out["holders"])
    if first:
        assert out["holders"][0]["name"] == first
    if total_percent:
        assert out["total"]["percent_of_shares_held"] == total_percent
    assert no_placeholder(out) and keys_are_snake(out)


def test_people_and_their_pay():
    out = parsers.parse_people(load("stock_executives_aapl"))
    cfo = out["people"][1]
    assert out["currency"] == "USD" and cfo["name"] == "Kevan Parekh" and cfo["age"] == 54
    assert cfo["compensation"] == [{"year": 2025, "total": 22467309, "salary": 891519, "bonus": None,
                                    "other_annual_income": None, "restricted_stock_award": 18433135,
                                    "securities_options": None, "ltip_payout": None,
                                    "non_equity_compensation": 3120317, "other_compensation": 22338}]
    board = parsers.parse_people(load("stock_board_aapl"))
    assert len(board["people"]) == 10 and board["people"][0]["name"] == "Timothy D. Cook"
    assert parsers.parse_people(None) == {"currency": None, "people": []}


def test_insider_transactions():
    rows = parsers.parse_insider_transactions(load("stock_insider_transactions_aapl"))
    assert len(rows) == 189 and rows[0] == {
        "date": "2026-12-01", "name": "Jennifer G. Newstead",
        "title": "Senior Vice President, General Counsel and Secretary", "person_id": "PS0000BD4C", "type": "sale",
        "type_code": "S", "shares": 2398, "price": 350.93, "value": 841530.14, "currency": "USD"}
    assert {r["type"] for r in rows} == {"sale", "option_exercise", "award", "tax_withholding", "gift"}
    assert parsers.parse_insider_transactions(None) == []


def test_trailing_returns_esg_and_earnings():
    returns = parsers.parse_trailing_returns(load("stock_trailing_returns_aapl"))
    assert returns["as_of_date"] == "2026-12-09" and [r["name"] for r in returns["rows"]][:2] == \
        ["AAPL", "Consumer Electronics"]
    assert returns["rows"][0]["returns"][0] == {"period": "1_day", "value": -0.50275}
    esg = parsers.parse_stock_esg(load("stock_esg_risk_aapl"))
    assert esg["esg_risk_score"] == 16.63 and esg["esg_risk_category"] == "Low"
    assert esg["notable_issues"] == ["Human Capital", "Business Ethics", "Data Privacy & Cybersecurity"]
    earnings = parsers.parse_earnings(load("stock_earnings_aapl"), load("stock_earnings_document_aapl"))
    assert earnings["date"] == "2026-07-30" and earnings["summary"].startswith("Apple reported fiscal 2026")
    assert earnings["document_link"].startswith("https://") and len(earnings["earlier"]) == 6
    assert parsers.parse_earnings(load("stock_earnings_aapl"))["document_link"] is None


# ---- prices --------------------------------------------------------------------------

def test_price_series_and_the_history_page():
    rows = parsers.parse_timeseries(load("timeseries_1y_ko")[0]["series"])
    assert len(rows) == 249 and rows[-1] == {"date": "2026-12-09", "open": 97.15, "high": 97.185, "low": 95.3,
                                            "close": 96.08, "volume": 17047795, "previous_close": 97.05}
    monthly = parsers.parse_timeseries(load("timeseries_monthly_aapl")[0]["series"])
    assert len(monthly) == 13 and monthly[0]["date"] == "2025-12-31"
    assert "series" not in load("timeseries_not_found")[0] and parsers.parse_timeseries(None) == []
    page = parsers.parse_history_page(load("history_page_aapl")["components"]["historicalData"]["payload"])
    assert len(page) == 251 and page[-1]["date"] == "2026-12-09" and page[-1]["close"] == 352.27
    assert page[0]["date"] < page[-1]["date"] and page[-1]["previous_close"] is None


# ---- funds ---------------------------------------------------------------------------

def test_fund_quote_of_a_fund_an_etf_and_a_money_market_fund():
    out = parsers.parse_fund_quote(load("fund_quote_vfiax"), load("fund_realtime_vfiax"), load("fund_meta_vfiax"))
    assert out["nav"] == 671.22 and out["nav_date"] == "2026-12-09" and out["currency"] == "USD"
    assert out["category"] == "US Fund Large Blend" and out["star_rating"] == 4 and out["net_assets"] == 1724896118300
    assert out["expense_ratio"] == 0.0004 and out["minimum_initial_investment"] == 3000
    assert out["medalist_rating"] is None                     # paid-only on the site
    assert out["is_low_carbon"] is True and out["product_involvement"][0] == {"name": "animal_testing",
                                                                             "percent": 15.65527}
    etf = parsers.parse_fund_quote(load("fund_quote_etf_spy"))
    assert etf["total_assets"] == 768976011972 and etf["asset_type"] == "EQUITY"
    alone = parsers.parse_fund_quote(load("fund_quote_vfiax"))        # without the live NAV call
    assert alone["nav"] == 671.12 and alone["nav_date"] == "2026-12-08" and alone["day_return_percent"] == 0.4806
    money = parsers.parse_fund_quote(load("fund_quote_money_market_vmfxx"))
    assert money["category"] and money["net_assets"] and no_placeholder(money) and keys_are_snake(money)


def test_fund_performance():
    out = parsers.parse_fund_performance(load("fund_performance_table_vfiax"), load("fund_trailing_returns_vfiax"))
    assert out["yearly_returns"][0] == {"year": "2016", "fund_return": 11.92625, "category_return": 10.36891,
                                        "index_return": 11.747, "percentile_rank": 27, "funds_in_category": 1409}
    assert out["yearly_returns"][-1]["year"] == "year_to_date"
    assert out["star_rating"] == {"overall": 4, "three_year": 4, "five_year": 4, "ten_year": 4,
                                  "date": "2026-11-30"}
    assert [r["period"] for r in out["trailing_returns"]][:5] == ["1_day", "1_week", "1_month", "3_month",
                                                                 "year_to_date"]
    assert out["trailing_returns"][0]["return_nav"] == 0.4806 and out["trailing_returns"][-1]["period"] == \
        "since_inception"
    only_table = parsers.parse_fund_performance(load("fund_performance_table_vfiax"), None)
    assert only_table["trailing_returns"] == [] and only_table["yearly_returns"]


@pytest.mark.parametrize("fixture, key", [
    ("fund_risk_score_vfiax", "risk_score"), ("fund_risk_return_summary_vfiax", "for_3_year"),
    ("fund_risk_volatility_vfiax", "fund_risk_volatility"), ("fund_market_volatility_vfiax", "measures"),
    ("fund_sales_fees_vfiax", "min_initial_investment"), ("fund_historical_expenses_vfiax", "fund_expense_history"),
    ("fund_cost_illustration_vfiax", "cost_items"), ("fund_taxes_vfiax", "trailing_3_year_tax_cost_ratio"),
    ("fund_other_fees_vfiax", "actual_management_fee"), ("fund_fee_level_vfiax", "morningstar_fee_level"),
    ("fund_stock_style_vfiax", "fund"), ("fund_market_cap_vfiax", "fund"), ("fund_style_weights_vfiax", "large_blend"),
    ("fund_ownership_zone_vfiax", "fund"), ("fund_factor_profile_vfiax", "factors"),
    ("fund_esg_risk_vfiax", "sustainability_fund_quintile"),
])
def test_fund_parts(fixture, key):
    out = parsers.parse_fund_part(load(fixture))
    assert out[key] is not None and keys_are_snake(out) and no_placeholder(out)
    assert not any("ep_used" in k or k == "user_type" for k in out)


def test_fund_part_without_data():
    assert parsers.parse_fund_part(None) is None and parsers.parse_fund_part({"userType": "Free"}) is None


def test_allocation_and_sectors():
    out = parsers.parse_allocation(load("fund_asset_allocation_vfiax"))
    names = [r["asset_class"] for r in out["allocations"]]
    assert "us_equity" in names and "cash" in names and out["portfolio_date"] == "2026-10-31"
    us = next(r for r in out["allocations"] if r["asset_class"] == "us_equity")
    assert us["net"] == 99.40861 and us["long"] == 99.40861
    sectors = parsers.parse_sectors(load("fund_sectors_vfiax"))
    assert sectors["equity"]["fund"]["technology"] == 38.25354 and "category" in sectors["equity"]
    assert parsers.parse_allocation({}) is None and parsers.parse_sectors({}) is None


def test_holdings_of_an_equity_fund_and_a_bond_fund():
    out = parsers.parse_holdings(load("fund_holdings_vfiax_30"), 30)
    top = out["holdings"][0]
    assert len(out["holdings"]) == 30 and out["total_holdings"] == 516 and out["portfolio_date"] == "2026-10-31"
    assert (top["name"], top["ticker"], top["weight_percent"], top["isin"]) == \
        ("Apple Inc", "AAPL", 7.69989, "US0378331005")
    assert top["first_bought_date"] == "1984-06-30" and top["type"] == "Equity"
    for row in out["holdings"]:        # the page locks a holding's star rating and moat
        assert not set(row) & {"stock_rating", "economic_moat", "assessment", "quant_rating", "medalist_rating"}
    assert len(parsers.parse_holdings(load("fund_holdings_vfiax_30"), 5)["holdings"]) == 5
    bonds = parsers.parse_holdings(load("fund_holdings_vbtlx_5"), 5)
    assert bonds["bond_holdings"] > 16000 and len(bonds["holdings"]) == 5
    assert any(r["type"] == "Bond" and r["bond_sector"] for r in bonds["holdings"])
    weights = [r["weight_percent"] for r in bonds["holdings"]]
    assert weights == sorted(weights, reverse=True)
    empty = parsers.parse_holdings(load("fund_holdings_not_found"), 25)
    assert empty["holdings"] == []


def test_fund_people_and_parent():
    people = parsers.parse_fund_people(load("fund_people_vfiax"))
    assert people["manager_count"] == 3 and people["managers"][0] == {"id": "182724", "name": "Michelle Louie",
                                                                      "start_date": "2017-11-30", "end_date": None}
    assert people["past_managers"][0]["name"] == "George U. Sauter" and people["is_subadvised"] is False
    parent = parsers.parse_fund_parent(load("fund_parent_summary_vfiax"), load("fund_parent_ratings_vfiax"),
                                       load("fund_parent_flows_vfiax"))
    assert parent["name"] == "Vanguard" and parent["funds"] == 149 and parent["net_assets"] == 5782428797419
    assert parent["rating_breakdown"][0] == {"medalist_rating": "GOLD", "share_classes": 177, "percent": 0.894693}
    assert parent["yearly"][-1]["year"] == 2026 and parent["yearly"][-1]["net_assets_unit"] == "trillion"
    bare = parsers.parse_fund_parent(load("fund_parent_summary_vfiax"), None, None)
    assert bare["rating_breakdown"] == [] and bare["yearly"] == []


# ---- markets -------------------------------------------------------------------------

def test_fair_value_page():
    out = parsers.parse_fair_value(load("markets_fair_value"), load("markets_fair_value_chart"))
    assert len(out["sectors"]) == 11 and out["sectors"][0]["link"] == "https://www.morningstar.com/sectors/basic-materials"
    assert out["undervalued_count"] == 297 and out["overvalued_count"] == 149
    assert out["undervalued_stocks"][0] == {
        "name": "Ionis Pharmaceuticals Inc", "ticker": "IONS", "exchange": "XNAS", "security_id": "0P0000030Q",
        "link": "https://www.morningstar.com/stocks/xnas/ions/quote", "price": 29.66, "fair_value": 80,
        "price_to_fair_value": 0.37075, "star_rating": 5}
    assert out["market_valuation"][-1] == {"date": "2026-12-08", "premium_to_fair_value": -0.11409}
    assert out["market_valuation"][0]["date"] < out["market_valuation"][-1]["date"]
    without = parsers.parse_fair_value(load("markets_fair_value"), None)
    assert without["market_valuation"] == [] and without["sectors"]


def test_a_paid_only_answer_comes_back_null():
    out = parsers.parse_fund_part(load("fund_financial_metrics_paid_vfiax"))     # every figure is "_PO_"
    assert out["fund"]["wide_moat_percentage"] is None and out["category"]["roic"] is None
    assert no_placeholder(out)


# ---- endpoints (the transport and the cache replaced by stand-ins) ---------------------

@pytest.fixture
def offline(monkeypatch):
    records = {"xnas:aapl": "ids_aapl", "xnas:vfiax": "ids_vfiax"}
    monkeypatch.setattr(api, "cached_call", lambda namespace, data, fn, ttl: fn(**data))
    monkeypatch.setattr(api, "fetch_ids", lambda symbol: load(records[symbol])[0])
    return monkeypatch


_MADE_OF_PARTS = ((api._stocks_key_metrics, "xnas:aapl"), (api._stocks_executives, "xnas:aapl"),
                  (api._funds_performance, "xnas:vfiax"), (api._funds_risk, "xnas:vfiax"),
                  (api._funds_fees, "xnas:vfiax"), (api._funds_portfolio, "xnas:vfiax"))


def test_an_endpoint_made_of_parts_fails_when_the_service_failed_and_is_not_found_when_it_has_no_data(offline):
    def failing(error):
        def fetch_data(kind, path, security_id, params=None, **kwargs):
            raise error(path)
        return fetch_data

    offline.setattr(api, "fetch_data", failing(MorningstarUpstreamError))     # every part: HTTP 500
    for endpoint, symbol in _MADE_OF_PARTS:
        with pytest.raises(MorningstarUpstreamError):                         # a 502, not "no data for AAPL"
            endpoint(symbol)
    offline.setattr(api, "fetch_data", failing(MorningstarNotFound))          # every part: no such data
    for endpoint, symbol in _MADE_OF_PARTS:
        with pytest.raises(MorningstarNotFound):
            endpoint(symbol)

    def one_part(kind, path, security_id, params=None, **kwargs):
        if "boardOfDirectors" in path:
            return load("stock_board_aapl")
        raise MorningstarUpstreamError(path)
    offline.setattr(api, "fetch_data", one_part)                              # a part that answered is the answer
    out = api._stocks_executives("xnas:aapl")
    assert out["executives"] == [] and len(out["board"]) == 10 and out["ticker"] == "AAPL"


def test_a_symbol_is_resolved_from_the_search_when_the_id_lookup_fails(offline):
    def lookup_down(symbol):
        raise MorningstarUpstreamError(f"HTTP 504 for security {symbol}")
    offline.setattr(api, "fetch_ids", lookup_down)
    offline.setattr(api, "fetch_suggestions", lambda query: load("suggestions_ticker_aapl"))
    for symbol in ("AAPL", "xnas:aapl", "0P000000GY"):
        record = api._resolve(symbol)
        assert (record["ticker"], record["security_id"], record["investment_type"]) == ("AAPL", "0P000000GY", "EQ")
    offline.setattr(api, "fetch_suggestions", lambda query: load("suggestions_no_result"))
    with pytest.raises(MorningstarNotFound):
        api._resolve("ZZZZ")
    with pytest.raises(MorningstarUpstreamError):       # the lookup failed and the search does not know it either
        api._resolve("xnas:zzzz")
