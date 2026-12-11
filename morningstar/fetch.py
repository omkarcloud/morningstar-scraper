"""Morningstar transport: plain curl_cffi with chrome TLS on the JSON calls
the site's own pages make. No browser, no login, no cookie.

Two upstreams, each on its own exit (measured 2026-12-10):

  the site      https://www.morningstar.com/api/v2/<the page's own path>
                and /api/v2/stores/<store>/<action>. Behind a WAF that lets
                one address make about 6 calls in 5 minutes without a
                browser's token; the next one is answered HTTP 202 with an
                empty body (or 405). So every site call rides a proxy exit
                (config.MORNINGSTAR_EXIT), a session makes at most
                config.MORNINGSTAR_SITE_CALLS_PER_EXIT calls and is then
                replaced by one on a new address, and a refusal drops it at
                once. A browser-earned WAF token is no way around this: it
                stopped working 5 to 9 minutes after the browser earned it.
    /search?q&limit&page[&investmentType|exchangeCountry|format|author|section]
                securities and the site's own articles; 50 a page at most,
                100 pages at most. A filter the site does not know answers
                no rows; a filter sent twice is ignored.
    /stores/search/securities?q        up to 20 securities, best first
    /stores/ids?securities=<exchange:ticker or an id>
                the security's record; unknown: []
    /stocks/<exchange>/<ticker>/quote  the stock page's data, as components
                {name: {status, payload}}; a component whose own backend
                failed carries status 500 / 504 and no payload, a paid one 401
    /stocks/<exchange>/<ticker>/news   the stock's latest news
    /news                              the latest news of the whole site
    /news/<source>/<id>                one news item with its text
    /stories?section=/markets&slug=<slug>   one of the site's own articles
    /markets/fair-value                the market valuation page
    /markets/fair-value/_chart?interval=1y   its chart's points
    /<folder>/<exchange>/<ticker>/historical-data?interval=1y&frequency=daily
                one year of prices at most (the fallback of the price history)
    /stores/maas/token                 the anonymous token of the data service

  the data service   https://www.us-api.morningstar.com
    /sal/sal-service/<stock|fund|etf>/...   what a page's data components
                call: quote, financials, ownership, holdings and so on.
    /QS-markets/chartservice/v2/timeseries   the price series of the chart.
                Both take `authorization: Bearer <token>` and nothing else
                (401 with an empty body without it). The token is the same
                anonymous account for every visitor, lives 60 minutes and
                works from any address; it is kept in an identity_pool.Pool
                and replaced 5 minutes before it ends, or when it is refused.
                No request limit was found here (30 calls in a row on one
                session), so these calls leave from the server's own address
                (config.MORNINGSTAR_DATA_EXIT) and the last retry rides the
                site calls' exit.

A security the data service does not know is answered in several ways,
all read here as "no such data": 404; 400 or 204 with an empty body; 206
with a text ("202102 No company Id for secId ..."); 500 "Can't get
SecurityInfo with null". A 206 with another text ("200911
upstream_host=...") is one of the service's own backends failing: the live
quote answered it on 2 tries of 3 on 2026-12-10, while the site's own
quote pages showed an error. It is retried.

Failure taxonomy (scraper_errors, mapped to HTTP by route_glue):
  MorningstarUpstreamError  transport failure / 5xx / unexpected body   retryable
  MorningstarBlocked        the WAF's 202 / 405, 401 / 403 / 429        retryable
  MorningstarBadRequest     the site rejected the parameters (400)      never retried
  MorningstarNotFound       no such security, news item or article      never retried
"""
import base64
import json
import threading
import time
import uuid

import config
import egress
import identity_pool
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError
from morningstar.refs import SITE
from scraper_utils import retry, sessions

IMPERSONATE = "chrome"
SITE_TIMEOUT = 30
DATA_TIMEOUT = 20
QUOTE_TIMEOUT = 8               # the live quote answers in under 2 s, or its backend hangs (20 s timeouts, 2026-12-10)
HOLDINGS_TIMEOUT = 90           # 5,000 holdings took 15 s, 16,162 took 34 s (2026-12-10)

SITE_API = SITE + "/api/v2"
DATA_HOST = "https://www.us-api.morningstar.com"
DATA_API = DATA_HOST + "/sal/sal-service"
TIMESERIES = DATA_HOST + "/QS-markets/chartservice/v2/timeseries"

MAX_SEARCH_LIMIT = 50           # the site serves 50 rows for any larger limit
MAX_SEARCH_PAGE = 100           # a page past 100 is answered as page 100
TOKEN_MARGIN = 300              # seconds before its end at which a token is replaced
TOKEN_WAIT = 40
TOKEN_REFRESH_INTERVAL = 60     # seconds between two tokens asked for because one was refused

# What the page's script sends with a same-origin call to /api/v2 (the
# session adds the browser's own user-agent, client hints and languages).
SITE_HEADERS = {
    "accept": "*/*",
    "priority": "u=1, i",
    "referer": SITE + "/",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}

# What a page's data component sends to the data service. The three x-
# values are the same for every visitor and every call (62 captured calls,
# 2026-12-10); the service answers without them too, they are sent because
# the page sends them.
DATA_VERSION = "5.23.0"
DATA_CONTENT_TYPE = "e7FDDltrTy+tA2HnLovvGL0LFMwT+KkEptGju5wXVTU="
DATA_REALTIME = (
    "eyJlbmMiOiJBMTI4R0NNIiwiYWxnIjoiUlNBLU9BRVAifQ.rtBncpmamWpMWFNBIKu17ML3R8c4UhR9FLTrtm-4q682YKJgPwirW"
    "zkde2BHKedGyVdNJKJFlethTGcoWC4mvczMtWBAE84xVRKhA8h3HpDvFIwzn1VimSnT6UQHC6x3ofe2EgmWE_x8Hh7II-x6VwEhW"
    "9Qi62bWbbiCnKycrCk.Ws7NuJ0cGESznvfW.Bd8lY6Dy8EpOYV0tU7gz-l3XPVapjWvmasSELixqUCdmvJxQhKPqYCTQykKiCEdQ"
    "12fD35tgwglGl-eKMzgGluyvr35hnHhTr6GqnaUXVmuuqV0UwNov4IVtKB4ayVVo1ENeBndkI0waCXbvzqyULijOaemedSJY6Xrz"
    "jsJvYaTl8lr9TywMikESEjGSKZKD6icx18O4fhG_Q2A_UuZ8KBw6Zo9Be98EKa4A.OhkACZuCr9JQ70Nx-TVVWQ")
DATA_HEADERS = {
    "accept": "*/*",
    "credentials": "omit",
    "origin": SITE,
    "priority": "u=1, i",
    "referer": SITE + "/",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-site",
    "x-api-realtime-e": DATA_REALTIME,
    "x-sal-contenttype": DATA_CONTENT_TYPE,
}
# The chart's script: a plain-text accept and no cache.
TIMESERIES_HEADERS = {
    "accept": "text/plain",
    "cache-control": "no-cache",
    "origin": SITE,
    "priority": "u=1, i",
    "referer": SITE + "/",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-site",
}
TIMESERIES_FIELDS = "open,high,low,close,volume,previousClose"
TIMESERIES_TAIL = {"trackMarketData": "3.6.3", "instid": "DOTCOM"}

_NO_DATA_STATUSES = (204, 400, 404)


class MorningstarUpstreamError(UpstreamError):
    """Transport failure, 5xx or an unexpected payload — retryable."""


class MorningstarBlocked(MorningstarUpstreamError, Blocked):
    """The WAF's 202 / 405, or 401 / 403 / 429 — retryable on a new exit or token."""


class MorningstarBadRequest(BadRequest):
    """The site rejected the parameters (HTTP 400) — never retried."""


class MorningstarNotFound(NotFound):
    """No such security, news item or article — never retried."""


# ---- sessions ------------------------------------------------------------------------

# Two curl sessions per request thread (a curl handle must not be shared
# across threads): one for the site, counted and replaced; one for the data
# service. Nothing else is kept per thread: the token lives in a Pool.
_local = threading.local()
_SITE, _DATA, _DATA_FALLBACK = "site", "data", "data-fallback"


def _store():
    return sessions.thread_store(_local)


def _site_session():
    """The thread's site session, replaced by one on a new address after
    MORNINGSTAR_SITE_CALLS_PER_EXIT calls."""
    if getattr(_local, "site_calls", 0) >= config.MORNINGSTAR_SITE_CALLS_PER_EXIT:
        _drop_site_session()
    sess = sessions.keyed(_store(), _SITE, lambda: egress.exit_session(config.MORNINGSTAR_EXIT,
                                                                       impersonate=IMPERSONATE), 3)
    _local.site_calls = getattr(_local, "site_calls", 0) + 1
    return sess


def _drop_site_session():
    """Close the thread's site session so the next call rides a new address."""
    sessions.drop_keyed(_store(), _SITE)
    _local.site_calls = 0


def _data_session():
    """The thread's data-service session: on MORNINGSTAR_DATA_EXIT, and on
    the site calls' exit for the last retry of a call (_local.past_direct)."""
    if getattr(_local, "past_direct", False):
        return sessions.keyed(_store(), _DATA_FALLBACK,
                              lambda: egress.exit_session(config.MORNINGSTAR_EXIT, impersonate=IMPERSONATE), 3)
    return sessions.keyed(_store(), _DATA,
                          lambda: egress.exit_session(config.MORNINGSTAR_DATA_EXIT, impersonate=IMPERSONATE), 3)


def _drop_data_session():
    store = _store()
    sessions.drop_keyed(store, _DATA_FALLBACK if getattr(_local, "past_direct", False) else _DATA)


def _retrying_site(fn):
    """fn() under the shared retry policy; each retry rides a new address."""
    return retry.run(fn, config, MorningstarUpstreamError, lambda e: _drop_site_session())


def _retrying_data(fn):
    """fn() under the shared retry policy; the last try may ride the site calls' exit."""
    return retry.run_flagged(fn, config, MorningstarUpstreamError, lambda e: _drop_data_session(), _local,
                             flag="past_direct")


# ---- the site --------------------------------------------------------------------------

def _site_once(path, params, label, referer, as_text):
    headers = dict(SITE_HEADERS)
    if referer:
        headers["referer"] = SITE + referer
    try:
        resp = _site_session().get(SITE_API + path, params=params, headers=headers, timeout=SITE_TIMEOUT)
    except Exception as e:
        raise MorningstarUpstreamError(f"request failed for {label}: {type(e).__name__}: {e}")
    status = resp.status_code
    if status in (202, 405) or resp.headers.get("x-amzn-waf-action"):
        raise MorningstarBlocked(f"the site's WAF refused {label} (HTTP {status})")
    if status == 404:
        raise MorningstarNotFound(f"{label} not found")
    if status == 400:
        raise MorningstarBadRequest(f"the site rejected {label}: {resp.text[:160]}")
    if status in (401, 403, 429):
        raise MorningstarBlocked(f"HTTP {status} for {label}")
    if status != 200:
        raise MorningstarUpstreamError(f"HTTP {status} for {label}")
    if as_text:
        return resp.text
    try:
        return resp.json()
    except Exception:
        raise MorningstarBlocked(f"non-JSON answer for {label}: {resp.text[:120]!r}")


def _site_get(path, params, label, referer=None, as_text=False):
    return _retrying_site(lambda: _site_once(path, params, label, referer, as_text))


def fetch_search(query, page, limit, filters=None):
    """One page of the site's search. `filters` are the site's own names
    (investmentType, exchangeCountry, format, author, section), one value each."""
    params = {"q": query, "limit": min(limit, MAX_SEARCH_LIMIT), "page": page, **(filters or {})}
    payload = _site_get("/search", params, f"search {query!r}", referer="/search")
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise MorningstarUpstreamError(f"search {query!r} answered no results: {str(payload)[:120]!r}")
    return payload


def fetch_suggestions(query):
    """Up to 20 securities for a text, best first."""
    payload = _site_get("/stores/search/securities", {"q": query}, f"suggestions {query!r}")
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise MorningstarUpstreamError(f"suggestions {query!r} answered no results: {str(payload)[:120]!r}")
    return payload


def fetch_ids(security):
    """The site's record of one security, asked by exchange:ticker or by
    either of its ids -> the record, or None when the site knows none."""
    payload = _site_get("/stores/ids", {"securities": security}, f"security {security}")
    if not isinstance(payload, list):
        raise MorningstarUpstreamError(f"security {security} answered no list: {str(payload)[:120]!r}")
    return payload[0] if payload and isinstance(payload[0], dict) else None


def fetch_page(path, params=None, label=None):
    """The data of one of the site's pages ({page, pageMeta, components}),
    asked by the page's own path (/stocks/xnas/aapl/quote, /news)."""
    payload = _site_get(path, params, label or f"page {path}", referer=path)
    if not isinstance(payload, dict) or "components" not in payload:
        raise MorningstarUpstreamError(f"page {path} answered no components: {str(payload)[:120]!r}")
    return payload


def fetch_article(section, slug):
    """One of the site's own articles. Unknown slug -> NotFound."""
    return fetch_page("/stories", {"section": section, "slug": slug}, f"article {section}/{slug}")


def fetch_news_item(news):
    """One news item with its text (`news` is '<source>/<id>'). Unknown -> NotFound."""
    return fetch_page(f"/news/{news}", None, f"news {news}")


def fetch_fair_value_chart():
    """The market's price / fair value by day over the last year, as the
    fair-value page's chart asks for it -> the list of points."""
    payload = _site_get("/markets/fair-value/_chart", {"interval": "1y"}, "the market valuation chart",
                        referer="/markets/fair-value")
    if not isinstance(payload, list):
        raise MorningstarUpstreamError(f"the market valuation chart answered no list: {str(payload)[:120]!r}")
    return payload


# ---- the data service's token ----------------------------------------------------------

def token_expiry(token):
    """The `exp` of the token (epoch seconds), or None when it cannot be read."""
    try:
        body = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        return float(claims["exp"])
    except Exception:
        return None


def _mint_token(key, hint):
    """The pool's mint function: the site's token call, through the site calls' exit."""
    token = (_site_get("/stores/maas/token", None, "the data service's token", as_text=True) or "").strip()
    expires = token_expiry(token)
    if token.count(".") != 2 or expires is None:
        raise MorningstarUpstreamError(f"the token call answered no token: {token[:60]!r}")
    return identity_pool.Identity(token, expires_at=expires - TOKEN_MARGIN)


# min_interval: a 401 is usually not the token's fault (the price service
# answered 401 and 500 in turns while its backend was failing, 2026-12-10),
# so a token refused again within a minute of its mint is kept.
_tokens = identity_pool.Pool("morningstar-token", _mint_token, mint_wait=TOKEN_WAIT, min_interval=TOKEN_REFRESH_INTERVAL)


def _token():
    return _tokens.get()


# ---- the data service ------------------------------------------------------------------

def _requested_with(security_type):
    """The page's x-requested-with value: a JSON text that names the visitor
    (a free one, no ids) and the kind of security the page shows."""
    return json.dumps({"userId": "", "sessionId": "", "applicationArea": "", "requestId": "", "action": "",
                       "component": "", "actionValue": "", "userType": "free", "viewMode": "", "env": "prod",
                       "subApplicationArea": "", "subComponent": "", "securityType": security_type},
                      separators=(",", ":"))


def _no_data(resp):
    """True for the answers the data service gives when it has nothing for
    a security. A 206 is one only with the "no such id" text (code 202102):
    a 206 that names an upstream host (code 200911) is a backend of the
    service failing, and is retried."""
    status = resp.status_code
    if status == 206:
        return "202102" in (resp.text or "")[:300] or "No company" in (resp.text or "")[:300]
    if status in _NO_DATA_STATUSES:
        return True
    return status == 500 and "SecurityInfo" in (resp.text or "")[:300]


def _data_once(url, params, headers, label, timeout):
    token = _token()
    try:
        resp = _data_session().get(url, params=params, timeout=timeout,
                                   headers={**headers, "authorization": "Bearer " + token.value})
    except Exception as e:
        raise MorningstarUpstreamError(f"request failed for {label}: {type(e).__name__}: {e}")
    status = resp.status_code
    if status == 401:
        _tokens.get(replace=token)      # one new token for every thread, at most one a minute
        raise MorningstarBlocked(f"the data service refused the token for {label}")
    if status in (403, 429):
        raise MorningstarBlocked(f"HTTP {status} for {label}")
    if _no_data(resp):
        raise MorningstarNotFound(f"{label} not found")
    if status != 200:
        raise MorningstarUpstreamError(f"HTTP {status} for {label}")
    try:
        return resp.json()
    except Exception:
        raise MorningstarUpstreamError(f"non-JSON answer for {label}: {resp.text[:120]!r}")


def fetch_data(kind, path, security_id, params=None, security_type="ST", benchmark=False, label=None,
               timeout=DATA_TIMEOUT):
    """One call of a page's data component: /sal/sal-service/<kind>/<path>
    with the query the component adds to every call. `benchmark` adds the
    fund pages' benchmarkId. No data for this security -> NotFound."""
    query = dict(params or {})
    query.update({"locale": "en", "clientId": "MDC"})
    if benchmark:
        query["benchmarkId"] = "mstarorcat"
    query.update({"version": DATA_VERSION, "secId": security_id})
    headers = {**DATA_HEADERS, "x-api-requestid": str(uuid.uuid4()),
               "x-requested-with": _requested_with(security_type)}
    label = label or f"{path.split('/{')[0]} of {security_id}"
    url = f"{DATA_API}/{kind}/{path}"
    return _retrying_data(lambda: _data_once(url, query, headers, label, timeout))


def fetch_timeseries(security_id, frequency, start, end):
    """The price series of one security: rows of open, high, low, close,
    volume and previousClose between two dates (YYYY-MM-DD), one per
    `frequency` (d, w, m). A security without prices answers []."""
    params = {"query": f"{security_id}:{TIMESERIES_FIELDS}", "frequency": frequency,
              "startDate": start, "endDate": end, **TIMESERIES_TAIL}
    label = f"prices of {security_id}"
    try:
        payload = _retrying_data(lambda: _data_once(TIMESERIES, params, TIMESERIES_HEADERS, label, HOLDINGS_TIMEOUT))
    except MorningstarNotFound:
        return []
    if not isinstance(payload, list):
        raise MorningstarUpstreamError(f"unexpected answer for {label}: {str(payload)[:120]!r}")
    series = payload[0].get("series") if payload and isinstance(payload[0], dict) else None
    return series if isinstance(series, list) else []


def fetch_component(path, name, params=None):
    """One component of a page's data. A component whose own backend failed
    (status 500 / 504 inside an HTTP 200) is asked again like any upstream
    failure, on a new address."""
    label = f"{name} of page {path}"

    def once():
        payload = _site_once(path, params, label, path, False)
        component = (payload.get("components") or {}).get(name) if isinstance(payload, dict) else None
        if not isinstance(component, dict) or component.get("status") != 200:
            raise MorningstarUpstreamError(f"{label} answered status {(component or {}).get('status')}")
        return component.get("payload")
    return _retrying_site(once)


def fetch_history_page(page_path, frequency):
    """The site's own historical-data call: one year at most, the fallback
    of fetch_timeseries. `page_path` is the security's page without a tab
    (/stocks/xnas/aapl); `frequency` daily, weekly or monthly."""
    payload = fetch_component(f"{page_path}/historical-data", "historicalData",
                              {"interval": "1y", "frequency": frequency})
    if not isinstance(payload, dict):
        raise MorningstarUpstreamError(f"price history page {page_path} answered no data")
    return payload
