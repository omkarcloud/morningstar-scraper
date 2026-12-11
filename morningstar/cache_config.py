"""Cache TTL per /morningstar/* surface (cache.py, keyed on the validated
params). Fundamentals move with a filing or a month-end portfolio; prices
move through the trading day.
"""
from datetime import timedelta

# a symbol's record (name, ticker, exchange, ids, kind): changes with a
# listing change or a rename, a few times in a security's life
SECURITY_CACHE = timedelta(days=7)
# symbols/search, articles/search: the index follows new listings and new articles
SEARCH_CACHE = timedelta(hours=6)
# symbols/suggestions: the same index, asked as the visitor types
SUGGESTIONS_CACHE = timedelta(hours=12)
# symbols/history: yesterday's bar never changes, today's is added after the close
HISTORY_CACHE = timedelta(hours=1)
# stocks/quote: the live quote
QUOTE_CACHE = timedelta(minutes=1)
# stocks/details: the company profile with the live quote inside it
STOCK_DETAILS_CACHE = timedelta(minutes=15)
# stocks/financials, key-metrics, dividends, earnings: change with a
# quarterly filing or a declared dividend
FUNDAMENTALS_CACHE = timedelta(hours=12)
# stocks/valuation, stocks/performance: ratios and returns as of the last close
DAILY_CACHE = timedelta(hours=3)
# stocks/ownership: holders report monthly or quarterly
OWNERSHIP_CACHE = timedelta(hours=24)
# stocks/executives, stocks/sustainability: change a few times a year
PEOPLE_CACHE = timedelta(hours=24)
# stocks/insider-transactions: a new filing appears within days of a trade
INSIDER_CACHE = timedelta(hours=6)
# stocks/news, news/list: new items through the day
NEWS_LIST_CACHE = timedelta(minutes=10)
# news/details, articles/details: a published text is rarely edited
ARTICLE_CACHE = timedelta(hours=24)
# funds/details: the NAV is struck once a day, after the close
FUND_DETAILS_CACHE = timedelta(hours=1)
# funds/performance, funds/risk: returns as of the last NAV, risk as of the last month end
FUND_DAILY_CACHE = timedelta(hours=3)
# funds/fees, portfolio, holdings, people, parent, sustainability: the
# portfolio is reported monthly, fees and managers change a few times a year
FUND_MONTHLY_CACHE = timedelta(hours=24)
# markets/fair-value: one new point a day, the lists follow the daily prices
MARKETS_CACHE = timedelta(hours=1)
