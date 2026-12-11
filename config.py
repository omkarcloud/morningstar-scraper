"""Configuration for the Morningstar Scraper. Everything can be set with an environment
variable; the defaults work out of the box.

    PORT                port the API listens on (default 8000)
    MORNINGSTAR_PROXY   proxy URL for every request, e.g. http://user:pass@host:port
                        (default: none, requests go out from your own connection).
                        Morningstar's firewall (AWS WAF) lets one address make about
                        6 calls to the site every 5 minutes; its data service, which
                        serves quotes, statements, holdings and prices, has no such
                        limit. Your own connection is enough to try a few symbols.
                        For steady use, set a ROTATING datacenter proxy here (one that
                        gives a new address on every connection): the scraper opens a
                        new connection every 4 site calls and after every refusal.
    CACHE               0 fetches anew on every call (default 1: an answer is kept in memory for
                        a while)

Everything else below is a plain constant with a working default.
"""
import os

PORT = int(os.environ.get("PORT", "8000"))

MORNINGSTAR_PROXY = os.environ.get("MORNINGSTAR_PROXY") or None


# ---- what the code reads off config: defaults for a direct run ----
CACHE_ENABLED = os.environ.get("CACHE", "1").lower() not in ("0", "false", "no", "off")   # answers kept in memory for a while (cache.py)
MAX_RETRIES = 3
MORNINGSTAR_DATA_EXIT = MORNINGSTAR_PROXY      # the service's 'direct' exit: in a direct run, your proxy, or direct
MORNINGSTAR_EXIT = MORNINGSTAR_PROXY      # the exit every session leaves through: your proxy, or direct
MORNINGSTAR_FULL_HISTORY = True
MORNINGSTAR_FULL_HOLDINGS = True
MORNINGSTAR_HOLDINGS_MAX = 5000
MORNINGSTAR_SITE_CALLS_PER_EXIT = 4
RETRY_BACKOFF = 2
