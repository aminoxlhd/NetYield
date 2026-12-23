"""Shared request rules of the three Vercel functions (api/lookup.py, api/pool.py, api/pnl.py).

Every answer costs CoinGecko and Solana RPC calls and is cached by the CDN per exact URL, so each question has one
URL only: unknown or repeated parameters are refused, and any other spelling of a valid question is redirected to its
canonical URL without reading anything. Error texts are fixed: they never carry text from an exception.
"""
import json, math, re, sys
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qsl

ADDR = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")
RANGES = (1, 2, 5, 10, 20, 50)
CACHED, NO_STORE = "public, s-maxage=300, stale-while-revalidate=60", "no-store"
UPSTREAM = "a data source did not answer, try again in a minute"


class BadRequest(ValueError):
    """The text of this error is written for the visitor."""


def number(text, lo, hi):
    try:
        x = float(text)
    except ValueError:
        raise BadRequest("usd and range must be numbers") from None
    if not math.isfinite(x):
        raise BadRequest("usd and range must be numbers")
    return min(max(x, lo), hi)


def round_usd(x):
    """Two significant digits: 1,234 -> 1,200."""
    e = 10 ** max(int(math.floor(math.log10(x))) - 1, 0)
    return int(math.floor(x / e + 0.5) * e)


def params(query, kind):
    """Checked parameters of a request, in canonical order. kind: 'lookup', 'pool' or 'pnl'."""
    pairs = parse_qsl(query, keep_blank_values=True)
    q = dict(pairs)
    allowed = {"lookup": {"address"}, "pool": {"address", "usd", "range"}, "pnl": {"address", "closed"}}[kind]
    if set(q) - allowed:
        raise BadRequest("unknown parameter")
    if len(q) != len(pairs):
        raise BadRequest("repeated parameter")
    address = q.get("address", "").strip()
    if not ADDR.fullmatch(address):
        raise BadRequest("address must be a Solana address")
    out = {"address": address}
    if kind == "pool":
        out["usd"] = round_usd(number(q.get("usd", "1000"), 10, 10_000_000))
        r = number(q.get("range", "10"), RANGES[0], RANGES[-1])
        out["range"] = min(RANGES, key=lambda x: abs(x - r))
    if q.get("closed") == "1":
        out["closed"] = 1
    return out


def canonical(p):
    return "&".join(f"{k}={v}" for k, v in p.items())


def make_handler(kind, answer):
    """BaseHTTPRequestHandler class for one function. answer(params) returns the JSON body."""
    class handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlparse(self.path)
            try:
                p = params(url.query, kind)
            except BadRequest as e:
                return self.send(400, {"error": str(e)}, NO_STORE)
            if url.query != canonical(p):
                return self.send(308, {}, CACHED, location=f"/api/{kind}?{canonical(p)}")
            try:
                body = answer(p)
            except Exception as e:  # report, never crash; only the type goes to the log, a message can carry an RPC URL
                print(f"{kind}: {type(e).__name__}", file=sys.stderr)
                return self.send(502, {"error": UPSTREAM}, NO_STORE)
            # an "error" in the body is a finding ("CoinGecko does not track this pool"), so it is cached too
            # and "partial" marks an answer with something unread: the next visitor should get a new try
            self.send(404 if "error" in body else 200, body, NO_STORE if body.get("partial") else CACHED)

        def send(self, code, body, cache, location=None):
            data = json.dumps(body, separators=(",", ":")).encode()
            self.send_response(code)
            if location:
                self.send_header("Location", location)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(data)
    return handler
