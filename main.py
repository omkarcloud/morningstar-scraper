"""Use the scraper straight from Python, no server needed.

    python main.py

Each call validates its params with the same schema the API uses (so the
defaults apply) and returns the same JSON the API does, except that a list
keeps its `pagination` block instead of next / previous links. The results
are written to output/*.json.
"""
import json
import os

from morningstar import api, schemas
from schema_fields import load_query

os.makedirs("output", exist_ok=True)


def run(schema_cls, impl, **params):
    data, error = load_query(schema_cls, {k: str(v) for k, v in params.items()})
    if error:
        raise ValueError(error)
    return impl(**data)


def save(name, data):
    path = os.path.join("output", name)
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"saved {path}")


if __name__ == "__main__":
    # Apple's full profile: description, sector, website, email, phone, live quote,
    # key ratios, competitors (a ticker, exchange:ticker, a Morningstar id or a page link)
    save("stocks_details.json", run(schemas.StockSchema, api.stocks_details, symbol='AAPL'))

    # up to 20 stocks, funds and ETFs that match "apple", best match first
    save("symbols_suggestions.json", run(schemas.SuggestionsSchema, api.symbols_suggestions, query='apple'))

    # stocks named "apple", 50 per page, with their exchange, country and Morningstar ids
    save("symbols_search.json", run(schemas.SymbolsSearchSchema, api.symbols_search, query='apple'))

    # Apple's income statement: every line item for the last 5 years and the trailing 12 months
    save("stocks_financials.json", run(schemas.FinancialsSchema, api.stocks_financials, symbol='AAPL'))

    # daily open, high, low, close and volume of the Vanguard 500 Index fund for the last 12 months
    save("symbols_history.json", run(schemas.HistorySchema, api.symbols_history, symbol='VFIAX'))

    # the fund's 100 largest holdings: name, ticker, weight, shares, market value, sector, ISIN
    save("funds_holdings.json", run(schemas.HoldingsSchema, api.funds_holdings, symbol='VFIAX'))
