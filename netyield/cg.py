"""CoinGecko onchain (GeckoTerminal) client.

Uses the free Demo API when COINGECKO_DEMO_KEY is set, the Pro API when only
COINGECKO_API_KEY is set, otherwise the public GeckoTerminal API (30 calls/min). Data by CoinGecko API.
"""
import json, os, threading, time, urllib.request, urllib.parse

PRO = "https://pro-api.coingecko.com/api/v3/onchain"
DEMO = "https://api.coingecko.com/api/v3/onchain"
PUBLIC = "https://api.geckoterminal.com/api/v2"


class Unavailable(RuntimeError):
    """CoinGecko refused the request or did not answer. Never means "this pool does not exist"."""


class NotFound(LookupError):
    """CoinGecko answered 404: it does not know this address."""


class CoinGecko:
    def __init__(self, key=None, min_interval=None, attempts=5, pause=5):
        self.attempts, self.pause = attempts, pause  # a web request cannot wait as long as a scan
        self.demo = os.environ.get("COINGECKO_DEMO_KEY", "") if key is None else ""
        self.key = "" if self.demo else key if key is not None else os.environ.get("COINGECKO_API_KEY", "")  # Pro only
        self.base = DEMO if self.demo else PRO if self.key else PUBLIC
        if min_interval is None:  # Demo allows 100 calls a minute
            min_interval = 0.7 if self.demo else 0.15 if self.key else 2.1
        self.min_interval = min_interval
        self._last = 0.0
        self.calls = 0
        self._lock = threading.Lock()  # shared rate limit when pools are fetched in parallel

    def get(self, path, **params):
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        headers = {"Accept": "application/json", "User-Agent": "netyield/0.1"}
        if self.key:
            headers["x-cg-pro-api-key"] = self.key
        elif self.demo:
            headers["x-cg-demo-api-key"] = self.demo
        for attempt in range(self.attempts):
            with self._lock:
                wait = self.min_interval - (time.time() - self._last)
                if wait > 0:
                    time.sleep(wait)
                self._last = time.time()
                self.calls += 1
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    raise NotFound(path) from None
                if e.code != 429 and e.code < 500:
                    raise Unavailable(f"CoinGecko answered {e.code}: {path}") from None
            except (OSError, ValueError):  # no connection, timeout, or an answer that is not JSON
                pass
            if attempt + 1 < self.attempts:
                time.sleep(self.pause * (attempt + 1))
        raise Unavailable(f"CoinGecko request failed after retries: {path}")


    def top_pools(self, network="solana", pages=10, sort="h24_volume_usd_desc"):
        """Yield pool dicts sorted by 24h volume. 20 pools per page (public API)."""
        for page in range(1, pages + 1):
            data = self.get(f"/networks/{network}/pools", page=page, sort=sort, include="base_token,quote_token,dex")
            rows = data.get("data") or []
            if not rows:
                return
            for row in rows:
                yield row

    def megafilter(self, network="solana", max_pages=40, reserve_min=20_000, volume_min=20_000,
                   sort="h24_volume_usd_desc", dexes=None):
        """Pro API megafilter: every pool above the TVL and 24h-volume floors, 20 per page."""
        extra = {"dexes": dexes} if dexes else {}
        for page in range(1, max_pages + 1):
            data = self.get("/pools/megafilter", networks=network, reserve_in_usd_min=reserve_min,
                            h24_volume_usd_min=volume_min, sort=sort, page=page, include="dex", **extra)
            rows = data.get("data") or []
            for row in rows:
                yield row
            if len(rows) < 20:
                return


def live_client():
    """Client for one web request: the stored small scan if the site runs on one (no CoinGecko call), else CoinGecko with
    short waits, so the visitor gets an answer inside the 60 s limit."""
    from .small import stored
    return stored() or CoinGecko(min_interval=0.05, attempts=3, pause=1)
