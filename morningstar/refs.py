"""Reference resolvers, link builders and the choice tables for /morningstar/*.

ONE param per input. Resolvers raise ValueError with a user-facing message
(RefField turns it into a 400).

    symbol    a security, in any of four forms:
                a morningstar.com page link   https://www.morningstar.com/stocks/xnas/aapl/quote
                exchange:ticker               xnas:aapl, arcx:spy, xlon:vod
                a Morningstar id              0P000000GY, FOUSA00L8W
                a bare ticker                 AAPL (the best match of the site's own search)
    news      a news link (https://www.morningstar.com/news/dow-jones/202612092088/...)
              or <source>/<id> (dow-jones/202612092088)
    article   an article link (https://www.morningstar.com/markets/why-has-...)
              or its path (/markets/why-has-...)

Identifier shapes (www.morningstar.com, 2026-12-10):
  * exchange   the site's own exchange code in a page link, lower case
               there: xnas, xnys, arcx (NYSE Arca, most ETFs), xlon, otcm.
  * ids        ten characters, upper case. A stock has one id for both
               roles (0P000000GY). A fund has two: the performance id
               (0P00002YHQ, the price series) and the security id
               (FOUSA00L8W; FEUSA... an ETF, FCUSA... a closed-end fund,
               F0000... newer share classes). The site's id lookup takes
               either one, and exchange:ticker in any case.
  * kinds      the site's `investmentType`: EQ a stock, FO an open-end
               fund (money-market funds included), FE an ETF, FC a
               closed-end fund. Each has its own page folder (stocks,
               funds, etfs, cefs).
"""
import re
from urllib.parse import unquote, urlparse

SITE = "https://www.morningstar.com"
HOSTS = ("morningstar.com", "www.morningstar.com")

# investmentType -> (public name, page folder, kind in a data-service path)
# The data service has a `cef` folder too, but 7 of the 34 fund calls answer
# 400 there while all 34 answer under `fund` (FCUSA0002F, 2026-12-10).
KINDS = {
    "EQ": ("stock", "stocks", "stock"),
    "FO": ("fund", "funds", "fund"),
    "FE": ("etf", "etfs", "etf"),
    "FC": ("closed_end_fund", "cefs", "fund"),
}
FOLDERS = {folder: code for code, (_, folder, _) in KINDS.items()}
STOCK_TYPES = ("EQ",)
FUND_TYPES = ("FO", "FE", "FC")

# symbols/search `type` -> the site's investmentType filter
SEARCH_TYPES = {"stock": "EQ", "etf": "FE", "fund": "FO", "closed_end_fund": "FC"}
# articles/search `format` -> the site's format filter
ARTICLE_FORMATS = {"article": "Article", "video": "Video"}

# symbols/history `interval` -> the chart service's frequency
INTERVALS = {"daily": "d", "weekly": "w", "monthly": "m"}
# stocks/financials
STATEMENTS = {"income": "incomeStatement", "balance": "balanceSheet", "cash_flow": "cashFlow"}
PERIODS = {"annual": "A", "quarterly": "Q"}
# stocks/ownership
HOLDERS = {"funds": "mutualfund", "institutions": "institution"}
OWNERSHIP_VIEWS = {"major": "OwnershipData", "concentrated": "ConcentratedOwners", "buying": "Buyers",
                   "selling": "Sellers"}
# stocks/performance `period` -> how recent the returns end
RETURN_PERIODS = {"daily": "d", "monthly": "m", "quarterly": "q"}

ID_RE = re.compile(r"^(0P[0-9A-Z]{8}|F[0-9A-Z]{9})$")
LISTING_RE = re.compile(r"^[A-Za-z0-9]{2,6}:[A-Za-z0-9][A-Za-z0-9.\-]{0,19}$")
TICKER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,11}$")
_PAGE_RE = re.compile(r"^/(stocks|funds|etfs|cefs)/([A-Za-z0-9]{2,6})/([A-Za-z0-9][A-Za-z0-9.\-]{0,19})(?:/|$)")
_NEWS_RE = re.compile(r"^/?(?:news/)?([a-z0-9][a-z0-9-]{1,40})/([A-Za-z0-9]{6,40})(?:/[^/]*)?/?$")
_ARTICLE_RE = re.compile(r"^(/[a-z0-9][a-z0-9-]*(?:/[a-z0-9][a-z0-9-]*){0,3})/([a-z0-9][a-z0-9-]{2,200})/?$")
SECTION_RE = re.compile(r"^/?[a-z0-9][a-z0-9-]*(?:/[a-z0-9][a-z0-9-]*){0,3}$")
AUTHOR_RE = re.compile(r"^[A-Z0-9]{20,32}$")
# first path segments that are not article sections
_NOT_SECTIONS = ("news", "api", "search", "tools", "people", "authors", "topics",
                 "asset-management-companies")

_SYMBOL_HELP = ("Must be a morningstar.com page link (https://www.morningstar.com/stocks/xnas/aapl/quote), "
                "exchange:ticker (xnas:aapl), a Morningstar id (0P000000GY) or a ticker (AAPL).")
_NEWS_HELP = ("Must be a morningstar.com news link (https://www.morningstar.com/news/dow-jones/202612092088/...) "
              "or <source>/<id> (dow-jones/202612092088).")
_ARTICLE_HELP = ("Must be a morningstar.com article link "
                 "(https://www.morningstar.com/markets/why-has-stock-market-gotten-so-volatile) or its path.")

# The exchange countries the site's search filter knows are written with
# three letters (USA, DEU). `country` takes those, and the two-letter code
# of the markets listed here.
COUNTRY_CODES = {
    "AE": "ARE", "AR": "ARG", "AT": "AUT", "AU": "AUS", "BE": "BEL", "BR": "BRA", "CA": "CAN", "CH": "CHE",
    "CL": "CHL", "CN": "CHN", "CO": "COL", "CZ": "CZE", "DE": "DEU", "DK": "DNK", "EG": "EGY", "ES": "ESP",
    "FI": "FIN", "FR": "FRA", "GB": "GBR", "GR": "GRC", "HK": "HKG", "HU": "HUN", "ID": "IDN", "IE": "IRL",
    "IL": "ISR", "IN": "IND", "IT": "ITA", "JP": "JPN", "KR": "KOR", "LU": "LUX", "MX": "MEX", "MY": "MYS",
    "NL": "NLD", "NO": "NOR", "NZ": "NZL", "PE": "PER", "PH": "PHL", "PK": "PAK", "PL": "POL", "PT": "PRT",
    "QA": "QAT", "RO": "ROU", "RU": "RUS", "SA": "SAU", "SE": "SWE", "SG": "SGP", "TH": "THA", "TR": "TUR",
    "TW": "TWN", "US": "USA", "VN": "VNM", "ZA": "ZAF",
}


def _site_path(value):
    """The path of a morningstar.com link or of a bare site path (None when
    the value is neither); a link to another host raises ValueError."""
    if value.startswith("/") and not value.startswith("//"):
        return unquote(value.split("?", 1)[0].split("#", 1)[0])
    if not value.lower().startswith(("http://", "https://", "//", "www.morningstar.com/", "morningstar.com/")):
        return None
    url = value
    if url.startswith("//"):
        url = "https:" + url
    elif not url.lower().startswith("http"):
        url = "https://" + url
    parsed = urlparse(url)
    if (parsed.hostname or "").lower() not in HOSTS:
        raise ValueError("Must be a link on www.morningstar.com.")
    return unquote(parsed.path or "/")


# ---- symbol --------------------------------------------------------------------------

def resolve_symbol(value):
    """Any of the four forms -> one canonical text: 'xnas:aapl' (a listing),
    '0P000000GY' (an id) or 'AAPL' (a bare ticker, looked up by the API)."""
    value = (value or "").strip()
    path = _site_path(value)
    if path is not None:
        found = _PAGE_RE.match(path)
        if not found:
            raise ValueError(_SYMBOL_HELP)
        return f"{found.group(2)}:{found.group(3)}".lower()
    if ID_RE.match(value.upper()) and any(c.isdigit() for c in value):
        return value.upper()
    if LISTING_RE.match(value):
        return value.lower()
    if TICKER_RE.match(value):
        return value.upper()
    raise ValueError(_SYMBOL_HELP)


def symbol_form(symbol):
    """What resolve_symbol() returned: 'listing', 'id' or 'ticker'."""
    if ":" in symbol:
        return "listing"
    return "id" if ID_RE.match(symbol) else "ticker"


def kind_name(investment_type):
    """EQ -> 'stock', FE -> 'etf'; a type the table does not have -> None."""
    return KINDS[investment_type][0] if investment_type in KINDS else None


def data_kind(investment_type):
    """The folder of a data-service path for this kind of security."""
    return KINDS[investment_type][2] if investment_type in KINDS else "fund"


def page_path(investment_type, exchange, ticker, tab="quote"):
    """/stocks/xnas/aapl/quote; None when a part is missing or the kind has no pages."""
    if investment_type not in KINDS or not exchange or not ticker:
        return None
    path = f"/{KINDS[investment_type][1]}/{str(exchange).lower()}/{str(ticker).lower()}"
    return f"{path}/{tab}" if tab else path


def security_link(investment_type, exchange, ticker):
    path = page_path(investment_type, exchange, ticker)
    return SITE + path if path else None


def site_link(path):
    """A site path ('/news/...') -> the full link; a full link stays; None for None."""
    if not path or not isinstance(path, str):
        return None
    if path.startswith("http"):
        return path
    return SITE + (path if path.startswith("/") else "/" + path)


# ---- news / articles -----------------------------------------------------------------

def resolve_news(value):
    """A news link or '<source>/<id>' -> 'dow-jones/202612092088'."""
    value = (value or "").strip()
    path = _site_path(value)
    if path is not None and not path.startswith("/news/"):
        raise ValueError(_NEWS_HELP)
    found = _NEWS_RE.match(path if path is not None else value)
    if not found:
        raise ValueError(_NEWS_HELP)
    return f"{found.group(1)}/{found.group(2)}"


def resolve_article(value):
    """An article link or path -> '/markets/why-has-stock-market-gotten-so-volatile'."""
    value = (value or "").strip()
    path = _site_path(value)
    if path is None:
        raise ValueError(_ARTICLE_HELP)
    found = _ARTICLE_RE.match(path.rstrip("/"))
    if not found or _PAGE_RE.match(path) or found.group(1).strip("/").split("/")[0] in _NOT_SECTIONS:
        raise ValueError(_ARTICLE_HELP)
    return f"{found.group(1)}/{found.group(2)}"


def article_parts(article):
    """'/markets/why-...' -> ('/markets', 'why-...')."""
    section, _, slug = article.rpartition("/")
    return section, slug


def resolve_section(value):
    """'stocks' / '/stocks' / 'podcasts/the-long-view' -> '/stocks'."""
    value = (value or "").strip().lower()
    if not SECTION_RE.match(value):
        raise ValueError("Must be a section of the site as its links write it (stocks, funds, markets, "
                         "podcasts/the-long-view).")
    return "/" + value.strip("/")


def resolve_author(value):
    """An author id as a result's `author.id` gives it (7HATNGX6T4QQY56NVLILP5P7UI)."""
    value = (value or "").strip().upper()
    if not AUTHOR_RE.match(value):
        raise ValueError("Must be an author id as a result's author gives it (7HATNGX6T4QQY56NVLILP5P7UI).")
    return value


def resolve_country(value):
    """'us' / 'USA' -> 'USA' (the site writes exchange countries with three letters)."""
    value = (value or "").strip().upper()
    if len(value) == 2 and value in COUNTRY_CODES:
        return COUNTRY_CODES[value]
    if len(value) == 3 and value.isalpha():
        return value
    raise ValueError("Must be a country code: three letters as the site writes it (USA, DEU, GBR) "
                     "or two letters (US, DE, GB).")
