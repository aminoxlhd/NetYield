"""Vercel Python function: GET /api/pool?address=<pool>&usd=1000&range=10 -> 30-day history + range simulation (JSON).

Needs the project environment variables COINGECKO_API_KEY and HELIUS_RPC_URL (a Helius mainnet URL; getProgramAccounts
and DAS are used). Read-only. Responses are cached by Vercel's CDN for 5 minutes per address.
"""
import json, os, re, sys
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from netyield.sim import pool_extras  # noqa: E402

ADDR = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


def _safe(e):
    """Error text for the client, with any URL (an RPC URL can carry a key) removed."""
    import re
    return re.sub(r"https?://\S+", "[url]", str(e))[:200]


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        q = parse_qs(urlparse(self.path).query)
        address = (q.get("address") or [""])[0].strip()
        if not ADDR.match(address):
            return self.send(400, {"error": "address must be a Solana address"}, cache=False)
        try:
            usd = min(max(float((q.get("usd") or ["1000"])[0]), 10), 10_000_000)
            rng = min(max(float((q.get("range") or ["10"])[0]), 0.1), 99)
        except ValueError:
            return self.send(400, {"error": "usd and range must be numbers"}, cache=False)
        try:
            res = pool_extras(address, usd, rng)
        except Exception as e:  # report, never crash
            return self.send(502, {"error": "pool extras failed: " + _safe(e)}, cache=False)
        self.send(200 if "error" not in res else 404, res, cache="error" not in res)

    def send(self, code, body, cache=True):
        data = json.dumps(body, separators=(",", ":")).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "public, s-maxage=300, stale-while-revalidate=60" if cache else "no-store")
        self.end_headers()
        self.wfile.write(data)
