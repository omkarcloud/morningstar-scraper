"""Offline tests for the /morningstar/* request schemas: the accepted
forms, the rejected forms and the error message a caller reads."""
from datetime import date, timedelta

import pytest

import config
from schema_fields import load_query
from morningstar import schemas


def ok(schema, **query):
    data, error = load_query(schema, query)
    assert error is None, error
    return data


def bad(schema, field, **query):
    data, error = load_query(schema, query)
    assert data is None and field in error["errors"], error
    return " ".join(error["errors"][field])


# ---- symbol --------------------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    ("https://www.morningstar.com/stocks/xnas/aapl/quote", "xnas:aapl"),
    ("https://www.morningstar.com/etfs/arcx/spy/performance?x=1", "arcx:spy"),
    ("xnas:AAPL", "xnas:aapl"), ("0P000000GY", "0P000000GY"), ("fousa00l8w", "FOUSA00L8W"), ("aapl", "AAPL"),
])
def test_symbol_accepts_a_link_a_listing_an_id_and_a_ticker(value, expected):
    assert ok(schemas.StockSchema, symbol=value) == {"symbol": expected}
    assert ok(schemas.FundSchema, symbol=value) == {"symbol": expected}


@pytest.mark.parametrize("value", ["a b", "aapl!", "https://www.morningstar.com/markets/fair-value"])
def test_symbol_rejects_other_text(value):
    assert "Morningstar id" in bad(schemas.StockSchema, "symbol", symbol=value)


def test_symbol_rejects_a_link_to_another_site():
    assert "www.morningstar.com" in bad(schemas.StockSchema, "symbol",
                                        symbol="https://example.com/stocks/xnas/aapl/quote")


def test_symbol_is_required_and_unknown_params_are_refused():
    assert bad(schemas.StockSchema, "symbol")
    assert bad(schemas.StockSchema, "symbol", symbol="")
    assert bad(schemas.StockSchema, "ticker", symbol="aapl", ticker="AAPL")
    assert bad(schemas.EmptySchema, "page", page="2")
    assert ok(schemas.EmptySchema) == {}


# ---- symbols -------------------------------------------------------------------------

def test_symbols_search_defaults_and_filters():
    assert ok(schemas.SymbolsSearchSchema, query=" apple ") == {"query": "apple", "type": "stock", "country": None,
                                                              "page": 1}
    assert ok(schemas.SymbolsSearchSchema, query="apple", type="ETF", country="de", page="3") == {
        "query": "apple", "type": "etf", "country": "DEU", "page": 3}
    assert ok(schemas.SymbolsSearchSchema, query="apple", type="")["type"] == "stock"
    assert ok(schemas.SymbolsSearchSchema, query="apple", country="USA")["country"] == "USA"


def test_symbols_search_rejects():
    assert bad(schemas.SymbolsSearchSchema, "query")
    assert "stock" in bad(schemas.SymbolsSearchSchema, "type", query="apple", type="bond")
    assert "three letters" in bad(schemas.SymbolsSearchSchema, "country", query="apple", country="zzzz")
    assert bad(schemas.SymbolsSearchSchema, "page", query="apple", page="101")
    assert bad(schemas.SymbolsSearchSchema, "page", query="apple", page="0")
    assert bad(schemas.SuggestionsSchema, "query", query=" ")
    assert ok(schemas.SuggestionsSchema, query="appl") == {"query": "appl"}


def test_history_defaults_and_range():
    assert ok(schemas.HistorySchema, symbol="aapl") == {"symbol": "AAPL", "interval": "daily", "start": None,
                                                       "end": None}
    data = ok(schemas.HistorySchema, symbol="xnas:aapl", interval="Weekly", start="2020-01-01", end="2020-12-31")
    assert data == {"symbol": "xnas:aapl", "interval": "weekly", "start": "2020-01-01", "end": "2020-12-31"}
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert "past" in bad(schemas.HistorySchema, "start", symbol="aapl", start=tomorrow)
    assert "past" in bad(schemas.HistorySchema, "end", symbol="aapl", end=tomorrow)
    assert "after" in bad(schemas.HistorySchema, "start", symbol="aapl", start="2026-06-01", end="2026-01-01")
    assert "1900" in bad(schemas.HistorySchema, "start", symbol="aapl", start="1800-01-01")
    assert "1900" in bad(schemas.HistorySchema, "end", symbol="aapl", end="0001-01-01")   # a year before it is no date
    assert ok(schemas.HistorySchema, symbol="aapl", end="1900-01-01")["end"] == "1900-01-01"
    assert "YYYY-MM-DD" in bad(schemas.HistorySchema, "start", symbol="aapl", start="01/02/2026")
    assert "daily" in bad(schemas.HistorySchema, "interval", symbol="aapl", interval="hourly")


# ---- stocks --------------------------------------------------------------------------

def test_financials():
    assert ok(schemas.FinancialsSchema, symbol="aapl") == {"symbol": "AAPL", "statement": "income",
                                                          "period": "annual", "restated": False}
    data = ok(schemas.FinancialsSchema, symbol="aapl", statement="Cash_Flow", period="quarterly", restated="true")
    assert data == {"symbol": "AAPL", "statement": "cash_flow", "period": "quarterly", "restated": True}
    assert "income" in bad(schemas.FinancialsSchema, "statement", symbol="aapl", statement="equity")
    assert "annual" in bad(schemas.FinancialsSchema, "period", symbol="aapl", period="monthly")
    assert "true or false" in bad(schemas.FinancialsSchema, "restated", symbol="aapl", restated="maybe")


def test_ownership_and_performance():
    assert ok(schemas.OwnershipSchema, symbol="aapl") == {"symbol": "AAPL", "holder": "funds", "view": "major"}
    assert ok(schemas.OwnershipSchema, symbol="aapl", holder="Institutions", view="selling") == {
        "symbol": "AAPL", "holder": "institutions", "view": "selling"}
    assert "funds" in bad(schemas.OwnershipSchema, "holder", symbol="aapl", holder="insiders")
    assert "major" in bad(schemas.OwnershipSchema, "view", symbol="aapl", view="top")
    assert ok(schemas.PerformanceSchema, symbol="aapl") == {"symbol": "AAPL", "period": "daily"}
    assert ok(schemas.PerformanceSchema, symbol="aapl", period="quarterly")["period"] == "quarterly"
    assert "daily" in bad(schemas.PerformanceSchema, "period", symbol="aapl", period="yearly")


# ---- funds ---------------------------------------------------------------------------

def test_holdings_limit():
    assert ok(schemas.HoldingsSchema, symbol="vfiax") == {"symbol": "VFIAX", "limit": schemas.DEFAULT_HOLDINGS}
    assert ok(schemas.HoldingsSchema, symbol="vfiax", limit="500")["limit"] == 500
    assert ok(schemas.HoldingsSchema, symbol="vfiax", limit=str(config.MORNINGSTAR_HOLDINGS_MAX))["limit"] == \
        config.MORNINGSTAR_HOLDINGS_MAX
    assert bad(schemas.HoldingsSchema, "limit", symbol="vfiax", limit="0")
    assert bad(schemas.HoldingsSchema, "limit", symbol="vfiax", limit=str(config.MORNINGSTAR_HOLDINGS_MAX + 1))
    assert bad(schemas.HoldingsSchema, "limit", symbol="vfiax", limit="many")


# ---- news, articles ------------------------------------------------------------------

def test_news_and_article_refs():
    link = "https://www.morningstar.com/news/dow-jones/202612092088/apple-challenges-eus-2-billion-antitrust-fine"
    assert ok(schemas.NewsSchema, news=link) == ok(schemas.NewsSchema, news="dow-jones/202612092088") == {
        "news": "dow-jones/202612092088"}
    assert "<source>/<id>" in bad(schemas.NewsSchema, "news", news="zzz")
    assert bad(schemas.NewsSchema, "news")
    path = "/markets/why-has-stock-market-gotten-so-volatile"
    assert ok(schemas.ArticleSchema, article="https://www.morningstar.com" + path) == {"article": path}
    assert ok(schemas.ArticleSchema, article=path) == {"article": path}
    assert "article link" in bad(schemas.ArticleSchema, "article", article="nope")
    assert bad(schemas.ArticleSchema, "article", article="https://www.morningstar.com/stocks/xnas/aapl/quote")


def test_articles_search():
    assert ok(schemas.ArticlesSearchSchema, query="apple") == {"query": "apple", "format": None, "section": None,
                                                              "author": None, "page": 1}
    data = ok(schemas.ArticlesSearchSchema, query="apple", format="Video", section="Stocks",
              author="7hatngx6t4qqy56nvlilp5p7ui", page="2")
    assert data == {"query": "apple", "format": "video", "section": "/stocks",
                    "author": "7HATNGX6T4QQY56NVLILP5P7UI", "page": 2}
    assert ok(schemas.ArticlesSearchSchema, query="apple", section="podcasts/the-long-view")["section"] == \
        "/podcasts/the-long-view"
    assert "article" in bad(schemas.ArticlesSearchSchema, "format", query="apple", format="podcast")
    assert "section" in bad(schemas.ArticlesSearchSchema, "section", query="apple", section="a b")
    assert "author id" in bad(schemas.ArticlesSearchSchema, "author", query="apple", author="x")
    assert bad(schemas.ArticlesSearchSchema, "page", query="apple", page="101")


def test_every_field_has_a_description():
    for name in dir(schemas):
        schema = getattr(schemas, name)
        if isinstance(schema, type) and issubclass(schema, schemas.BaseSchema) and schema is not schemas.BaseSchema:
            for field_name, field in schema().fields.items():
                assert field.metadata.get("description"), f"{name}.{field_name}"
