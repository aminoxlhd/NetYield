"""Vercel Python function: GET /api/lookup?address=<pool or wallet> -> live NetYield analysis (JSON).

Needs the project environment variables COINGECKO_API_KEY and HELIUS_RPC_URL (a Helius mainnet URL; getProgramAccounts
and DAS are used). Read-only. Responses are cached by Vercel's CDN for 5 minutes per address.
"""
import json, os, re, sys
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from netyield.lookup import lookup  # noqa: E402

ADDR = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        q = parse_qs(urlparse(self.path).query)
        address = (q.get("address") or [""])[0].strip()
        if not ADDR.match(address):
            return self.send(400, {"error": "address must be a Solana address"}, cache=False)
        try:
            res = lookup(address)
        except Exception as e:  # report, never crash
            return self.send(502, {"error": f"lookup failed: {str(e)[:200]}"}, cache=False)
        self.send(200 if "error" not in res else 404, res, cache="error" not in res)

    def send(self, code, body, cache=True):
        data = json.dumps(body, separators=(",", ":")).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "public, s-maxage=300, stale-while-revalidate=60" if cache else "no-store")
        self.end_headers()
        self.wfile.write(data)
