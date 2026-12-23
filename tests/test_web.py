import io, json
import pytest
from netyield import web

A = "3nMFwZXwY1s1M5s8vYAHqd4wGs4iSxXE4LRoUMMYqEgF"


def ask(path, answer, kind="pool"):
    """Run the real handler without a socket -> (status, headers, body)."""
    cls = web.make_handler(kind, answer)
    h = cls.__new__(cls)
    h.path, h.wfile, h.requestline, h.request_version, h.command = path, io.BytesIO(), "GET", "HTTP/1.1", "GET"
    h.log_message = lambda *a: None
    h.do_GET()
    head, _, body = h.wfile.getvalue().partition(b"\r\n\r\n")
    lines = head.decode().split("\r\n")
    return int(lines[0].split()[1]), dict(x.split(": ", 1) for x in lines[1:]), json.loads(body)


def never(p):
    raise AssertionError("a paid read was made")


@pytest.mark.parametrize("query", ["&x=1", "&usd=nan", "&usd=inf", "&usd=a", f"&address={A}", "&range=nan", "&closed=1"])
def test_bad_requests_cost_nothing(query):
    code, head, _ = ask(f"/api/pool?address={A}{query}", never)
    assert code == 400 and head["Cache-Control"] == "no-store"


@pytest.mark.parametrize("query", [
    f"address=%20{A}&usd=1000&range=10", f"usd=1000&address={A}&range=10", f"address={A}&usd=1000.01&range=10",
    f"address={A}&usd=1004&range=10", f"address={A}&usd=1000&range=10.2", f"address={A}", f"address={A}&usd=1000&range=10&",
    f"address=%33{A[1:]}&usd=1000&range=10"])
def test_every_spelling_goes_to_one_url(query):
    code, head, _ = ask("/api/pool?" + query, never)
    assert code == 308 and head["Location"] == f"/api/pool?address={A}&usd=1000&range=10"


def test_canonical_url_is_answered_and_cached():
    code, head, body = ask(f"/api/pool?address={A}&usd=1200&range=5", lambda p: p)
    assert code == 200 and body == {"address": A, "usd": 1200, "range": 5} and "s-maxage" in head["Cache-Control"]
    assert ask(f"/api/pnl?address={A}&closed=1", lambda p: p, "pnl")[2]["closed"] == 1
    assert ask(f"/api/pool?address={A}&usd=1200&range=5", lambda p: {"partial": True})[1]["Cache-Control"] == "no-store"


def test_errors_never_carry_exception_text():
    def boom(p):
        raise ValueError("bad URL https://rpc.example/ ?api-key=SECRET")
    code, head, body = ask(f"/api/lookup?address={A}", boom, "lookup")
    assert code == 502 and body == {"error": web.UPSTREAM} and head["Cache-Control"] == "no-store"


def test_round_usd():
    assert [web.round_usd(x) for x in (10, 14.6, 99.6, 1234, 9_999, 10_000_000)] == [10, 15, 100, 1200, 10000, 10000000]
