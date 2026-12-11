"""Marshmallow request schemas for every /morningstar/* route.

ONE param per input (never a sibling `url` / `id` pair):

    symbol    a security: a morningstar.com page link, exchange:ticker
              (xnas:aapl), a Morningstar id (0P000000GY, FOUSA00L8W) or a
              bare ticker (AAPL: the best match of the site's own search)
    news      a news link OR <source>/<id> (dow-jones/202612092088)
    article   an article link OR its path (/markets/why-has-...)

The stock endpoints take a stock, the fund endpoints an open-end fund, an
ETF or a closed-end fund; symbols/history takes any of them. The site's
search serves 50 rows a page and 100 pages at most.
"""
from datetime import date

from marshmallow import ValidationError, validates_schema

import config
from schema_fields import BaseSchema, ChoiceField, DateField, Flag, LimitField, PageField, QueryField, RefField
from morningstar import refs

SEARCH_LIMIT = 50           # the site serves 50 rows for any larger limit (2026-12-10)
MAX_SEARCH_PAGE = 100       # a page past 100 is answered as page 100
DEFAULT_HOLDINGS = 100
FIRST_PRICE_DATE = "1900-01-01"


class SymbolRefField(RefField):
    resolver = staticmethod(refs.resolve_symbol)


class NewsRefField(RefField):
    resolver = staticmethod(refs.resolve_news)


class ArticleRefField(RefField):
    resolver = staticmethod(refs.resolve_article)


class SectionField(RefField):
    resolver = staticmethod(refs.resolve_section)


class AuthorField(RefField):
    resolver = staticmethod(refs.resolve_author)


class CountryField(RefField):
    resolver = staticmethod(refs.resolve_country)


class DefaultedChoice(ChoiceField):
    """A choice whose empty value means its default, as a missing one does
    (StrippedString hands back None for `?interval=`)."""

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None and isinstance(self.load_default, str):
            return self.load_default
        return value


def _symbol(what):
    return SymbolRefField(required=True, metadata={"description": (
        f"{what}: a morningstar.com page link, exchange:ticker (xnas:aapl), a Morningstar id (0P000000GY) "
        "or a ticker (AAPL)")})


class EmptySchema(BaseSchema):
    """An endpoint without params."""


class SymbolsSearchSchema(BaseSchema):
    query = QueryField(metadata={"description": "name, ticker or ISIN to search for"})
    type = DefaultedChoice(list(refs.SEARCH_TYPES), load_default="stock", metadata={"description": (
        "kind of security: stock (default), etf, fund or closed_end_fund")})
    country = CountryField(required=False, load_default=None, metadata={"description": (
        "country of the exchange, as three letters (USA, DEU, GBR) or two (US, DE, GB)")})
    page = PageField(max_page=MAX_SEARCH_PAGE, metadata={"description": "page number, 50 results a page"})


class SuggestionsSchema(BaseSchema):
    query = QueryField(metadata={"description": "the start of a name or a ticker"})


class StockSchema(BaseSchema):
    symbol = _symbol("the stock")


class FundSchema(BaseSchema):
    symbol = _symbol("the fund, ETF or closed-end fund")


class HistorySchema(BaseSchema):
    symbol = _symbol("the stock, fund or ETF")
    interval = DefaultedChoice(list(refs.INTERVALS), load_default="daily", metadata={"description": (
        "one price row per: daily (default), weekly or monthly")})
    start = DateField(bound="past", metadata={"description": (
        "first day, YYYY-MM-DD (default: one year before `end`)")})
    end = DateField(bound="past", metadata={"description": "last day, YYYY-MM-DD (default: today)"})

    @validates_schema
    def _check_range(self, data, **kwargs):
        start, end = data.get("start"), data.get("end") or date.today().isoformat()
        if start and start > end:
            raise ValidationError("Must not be after `end`.", "start")
        if start and start < FIRST_PRICE_DATE:
            raise ValidationError(f"Must be {FIRST_PRICE_DATE} or later.", "start")
        if end < FIRST_PRICE_DATE:      # the default start is a year before `end`, and no date goes below year 1
            raise ValidationError(f"Must be {FIRST_PRICE_DATE} or later.", "end")


class FinancialsSchema(BaseSchema):
    symbol = _symbol("the stock")
    statement = DefaultedChoice(list(refs.STATEMENTS), load_default="income", metadata={"description": (
        "which statement: income (default), balance or cash_flow")})
    period = DefaultedChoice(list(refs.PERIODS), load_default="annual", metadata={"description": (
        "annual (default) or quarterly figures")})
    restated = Flag(load_default=False, metadata={"description": (
        "true for the figures as later restated, false (default) for the figures as first reported")})


class OwnershipSchema(BaseSchema):
    symbol = _symbol("the stock")
    holder = DefaultedChoice(list(refs.HOLDERS), load_default="funds", metadata={"description": (
        "who holds the shares: funds (default) or institutions")})
    view = DefaultedChoice(list(refs.OWNERSHIP_VIEWS), load_default="major", metadata={"description": (
        "which list: major (the largest holders, default), concentrated (the largest share of the "
        "holder's own assets), buying or selling")})


class PerformanceSchema(BaseSchema):
    symbol = _symbol("the stock")
    period = DefaultedChoice(list(refs.RETURN_PERIODS), load_default="daily", metadata={"description": (
        "returns up to the last trading day (daily, default), the last month end (monthly) or the "
        "last quarter end (quarterly)")})


class HoldingsSchema(BaseSchema):
    symbol = _symbol("the fund, ETF or closed-end fund")
    limit = LimitField(default=DEFAULT_HOLDINGS, max_size=config.MORNINGSTAR_HOLDINGS_MAX, metadata={"description": (
        f"how many holdings to return, largest first (default {DEFAULT_HOLDINGS}, "
        f"up to {config.MORNINGSTAR_HOLDINGS_MAX})")})


class NewsSchema(BaseSchema):
    news = NewsRefField(required=True, metadata={"description": (
        "the news item: its morningstar.com link or <source>/<id> (dow-jones/202612092088)")})


class ArticleSchema(BaseSchema):
    article = ArticleRefField(required=True, metadata={"description": (
        "the article: its morningstar.com link or its path (/markets/why-has-stock-market-gotten-so-volatile)")})


class ArticlesSearchSchema(BaseSchema):
    query = QueryField(metadata={"description": "words to search the site's own articles and videos for"})
    format = ChoiceField(list(refs.ARTICLE_FORMATS), metadata={"description": (
        "article or video (default: article, unless a section or an author is given)")})
    section = SectionField(required=False, load_default=None, metadata={"description": (
        "section of the site as its links write it: stocks, funds, markets, podcasts/the-long-view")})
    author = AuthorField(required=False, load_default=None, metadata={"description": "an author's id, as a result's authors give it"})
    page = PageField(max_page=MAX_SEARCH_PAGE, metadata={"description": "page number, 50 results a page"})
