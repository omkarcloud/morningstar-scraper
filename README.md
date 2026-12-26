# 🚀 Morningstar Scraper

Morningstar Scraper is a **free and open-source** scraper that gets you **unlimited** detailed Morningstar data for free.

## ✨ What Can I Get?

- 📈 **Full profiles of 111,000+ stocks** — live quote, website, email, phone, sector, employees, financial statements, key ratios & valuation
- 💼 **200,000+ mutual funds & ETFs** — NAV, star rating, expense ratio, returns vs category, risk, managers, fees and up to 5,000 holdings
- 📊 **Up to 46 years of daily prices** — open, high, low, close & volume, plus every dividend, split, insider trade and top holder
- 📰 **29,000+ Morningstar articles & videos** — full text, authors and the stocks they mention, plus live market news and fair value

## 📈 Example: A Full Morningstar Stock Profile

```json
{
  "name": "Apple Inc",
  "ticker": "AAPL",
  "exchange": "XNAS",
  "type": "stock",
  "isin": "US0378331005",
  "link": "https://www.morningstar.com/stocks/xnas/aapl/quote",
  "description": "Apple is among the largest companies in the world, with a broad portfolio of hardware and software products targeted at consumers and businesses. …",
  "sector": "Technology",
  "industry": "Consumer Electronics",
  "style_box": "Large Core",
  "employees": 167000,
  "website": "https://www.apple.com",
  "email": "tgala@apple.com",
  "phone": "+1 408 996-1010",
  "address": "One Apple Park Way, Cupertino, CA 95014",
  "quote": { "price": 341.43, "change_percent": -3.0772, "volume": 40289251, "market_cap": 4961722900260, "year_high": 360.83, "year_low": 243.42 },
  "key_statistics": { "price_to_earnings_normalized": 38.063545, "price_to_sales": 10.496235, "dividend_yield_forward": 0.3163 },
  "comparisons": [
    { "ticker": "AAPL", "profitability": { "return_on_equity_normalized": 147.1434, "return_on_capital_normalized": 77.5185 } }
  ],
  "competitors": [
    { "name": "Microsoft Corp", "ticker": "MSFT", "exchange": "XNAS", "link": "https://www.morningstar.com/stocks/xnas/msft/quote" }
  ],
  "industry_peers_count": 67
}
```

*Trimmed for readability.*

## 🚀 Unlimited Free Morningstar Data — Get It in 60 Seconds

1️⃣ Clone and install:
```bash
git clone https://github.com/omkarcloud/morningstar-scraper
cd morningstar-scraper
python -m pip install -r requirements.txt
```

2️⃣ Start the API:
```bash
python run.py
```

Morningstar sits behind AWS WAF, which lets one address make about 6 calls to the site every 5 minutes. Quotes, statements, holdings and prices come from Morningstar's data service, which has no such limit, so your own connection is enough to try it.

Running it all day? Set `MORNINGSTAR_PROXY=http://user:pass@host:port` to a rotating datacenter proxy (a new address on every connection) and keep going.

3️⃣ Get your first data:
```bash
curl "http://localhost:8000/stocks/details?symbol=AAPL"
```

```json
{
  "name": "Apple Inc",
  "ticker": "AAPL",
  "exchange": "XNAS",
  "type": "stock",
  "security_id": "0P000000GY",
  "link": "https://www.morningstar.com/stocks/xnas/aapl/quote",
  "sector": "Technology",
  "industry": "Consumer Electronics",
  "employees": 167000,
  "website": "https://www.apple.com",
  "phone": "+1 408 996-1010",
  "address": "One Apple Park Way, Cupertino, CA 95014",
  "quote": { "price": 341.43, "currency": "USD", "change": -10.84, "market_cap": 4961722900260 },
  "key_statistics": { "price_to_earnings_normalized": 38.063545, "price_to_sales": 10.496235 },
  "competitors": [
    { "name": "Samsung Electronics Co Ltd", "ticker": "005930", "exchange": "XKRX" }
  ],
  "industry_peers_count": 67
}
```

All 30 endpoints are now live at `http://localhost:8000`.

## 📚 Endpoints

30 endpoints cover everything you need.

| Endpoint | Path | Returns |
|---|---|---|
| Stock Details | `/stocks/details` | Company profile and live quote; website contacts on the hosted API only |
| Symbol Suggestions / Search | `/symbols/suggestions`, `/symbols/search` | Stocks, ETFs and funds by name, ticker or ISIN |
| Stock Quote | `/stocks/quote` | Live price, change, volume, 52-week range and market cap |
| Price History | `/symbols/history` | Daily, weekly or monthly prices, up to 46 years back |
| Financials / Key Metrics | `/stocks/financials`, `/stocks/key-metrics` | Every statement line item and 10 years of key ratios |
| Valuation / Dividends / Returns | `/stocks/valuation`, `/stocks/dividends`, `/stocks/performance` | P/E history, every dividend and split, trailing returns |
| Ownership / Executives / Insider Trades | `/stocks/ownership`, `/stocks/executives`, `/stocks/insider-transactions` | Top holders, executives' pay and every insider trade |
| Earnings / ESG Risk / News | `/stocks/earnings`, `/stocks/sustainability`, `/stocks/news` | Earnings-call summary, ESG risk score and the latest news |
| Fund Details | `/funds/details` | NAV, star rating, expense ratio, yield and net assets |
| Fund Performance / Risk | `/funds/performance`, `/funds/risk` | Returns vs category and index, alpha, beta and Sharpe ratio |
| Fund Fees / Portfolio / Holdings | `/funds/fees`, `/funds/portfolio`, `/funds/holdings` | Every fee, the asset and sector mix, up to 5,000 holdings |
| Fund Managers / Company / Sustainability | `/funds/people`, `/funds/parent`, `/funds/sustainability` | Managers and tenure, the fund company, ESG and carbon scores |
| News | `/news/list`, `/news/details` | Morningstar's latest market news, with the full text |
| Articles | `/articles/search`, `/articles/details` | 29,000+ Morningstar articles and videos, with the full text |
| Market Fair Value | `/markets/fair-value` | The market's price to fair value, undervalued and overvalued stocks |


## 🔍 Exploring Parameters

The same API is hosted on Omkar Cloud, and its playground is the easiest place to try parameters and see raw responses. Once a request looks right, run it locally for **unlimited free** data.

1. [Try the endpoints in the playground](https://www.omkar.cloud/tools/morningstar-scraper/playground?utm_source=github&utm_medium=readme&utm_campaign=morningstar-scraper&utm_content=exploring-parameters). Every parameter is pre-filled, so you see real data in one click. No sign-up needed.
2. [Sign up free](https://www.omkar.cloud/auth/sign-up?redirect=/tools/morningstar-scraper/playground&utm_source=github&utm_medium=readme&utm_campaign=morningstar-scraper&utm_content=exploring-parameters-sign-up) for 1,000 calls every month, no credit card.
3. Open the **Code** tab, copy the code, replace `https://morningstar-scraper.omkar.cloud` with `http://localhost:8000` and drop the `API-Key` header. It now runs against your local API.

```python
import requests

# copied from the playground, host swapped for the local API
response = requests.get(
    "http://localhost:8000/stocks/details",
    params={"symbol": "AAPL"},
)
print(response.json())
```

## 💬 Have Questions? We Have Answers.

You're a developer — we know how hard completing a project can be. So we offer full support: just message us and we'll reply ✅ with a solution within 1 working day.

[![Message Us on WhatsApp about Morningstar Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/whatsapp-us.png)](https://www.omkar.cloud/l/morningstar-scraper-github-whatsapp)

[![Ask Us by Email about Morningstar Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/ask-on-email.png)](mailto:happy.to.help@omkar.cloud?subject=Help%20with%20Morningstar%20Scraper%20API&body=I%20need%20help%20using%20the%20Morningstar%20Scraper%20API.)

## ⚡ Popular Scrapers by Omkar Cloud

- [**Google Maps Scraper (3,100+ GitHub Stars)**](https://github.com/omkarcloud/google-maps-scraper) — type "dentists in New York", get every business as a ready-to-call lead list: phones, emails, websites & reviews. Up to 100K free leads/month.
- [**G2 Scraper**](https://www.omkar.cloud/tools/g2-scraper) — G2 product details, ratings & AI-found contacts
- [**Website Email Contact Scraper**](https://www.omkar.cloud/tools/website-email-contact-scraper) — emails, phones & socials from any website
- [**AliExpress Scraper**](https://www.omkar.cloud/tools/aliexpress-scraper-api) — live product details, SKU variants, stock & shipping
- [**Booking Scraper**](https://www.omkar.cloud/tools/booking-scraper) — Booking.com hotels: prices, ratings, rooms & amenities
- [**Etsy Scraper**](https://www.omkar.cloud/tools/etsy-scraper) — Etsy products: prices, discounts, shops & variations

## ⭐ Love It? [Star It ⭐!](https://github.com/omkarcloud/morningstar-scraper)

Star the repo ⭐ and become my star hero!

It's just 1 click, but it means the world to me.

[![Star us on GitHub](https://raw.githubusercontent.com/omkarcloud/google-maps-scraper/master/screenshots/star-us.png)](https://github.com/omkarcloud/morningstar-scraper)
