"""The small scan for the free Demo key, with a fake CoinGecko: call budget, choice of pools, and answers without calls."""
import json, time
import pytest
from netyield import cg, lookup, sim, small
from netyield.cg import NotFound, Unavailable
from netyield.fees import ORCA

NOW = float(int(time.time()))  # the window code reads the clock
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"


def row(name, quote=USDC, volume=1e6, tvl=1e6, age=100, dex="raydium"):
    rel = {"dex": {"data": {"id": dex}}, "base_token": {"data": {"id": "solana_" + name + "mint"}},
           "quote_token": {"data": {"id": "solana_" + quote}}}
    made = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - age * 86400))
    return {"attributes": {"address": name, "name": name + " / Q", "reserve_in_usd": tvl, "volume_usd": {"h24": volume},
                           "pool_created_at": made, "pool_fee_percentage": 0.3}, "relationships": rel}


class Fake:
    def __init__(self, rows, risky=(), days=31):
        self.rows, self.risky, self.days, self.calls, self.log = {r["attributes"]["address"]: r for r in rows}, risky, days, 0, []

    def get(self, path, **params):
        self.calls += 1
        self.log.append(path)
        part = path.split("/")
        if "multi" in part:
            return {"data": [self.rows[a] for a in part[-1].split(",") if a in self.rows]}
        if part[-1] == "info":
            token = {"symbol": "T", "address": "x", "mint_authority": "yes" if part[4] in self.risky else "no",
                     "freeze_authority": "no", "holders": {"count": 60_000}, "coingecko_coin_id": "t", "unused": 1}
            return {"data": [{"type": "token", "attributes": token}]}
        if "ohlcv" in part:
            step = 86400 if part[6] == "day" else 3600
            price = 100.0 if part[4] == small.SOL_USDC else 2.0
            return {"data": {"attributes": {"ohlcv_list": [[NOW // step * step - i * step, price, price, price, price, 1000.0]
                                                          for i in range(min(self.days, params["limit"]))]}}}
        return {"data": list(self.rows.values())[:20]}


@pytest.fixture
def chain(monkeypatch):
    monkeypatch.setattr(small, "pool_fees", lambda a, **k: {x: (0.003, 1.0, "test") for x in a})
    monkeypatch.setattr(small, "full_range_factors", lambda a, rpc: {x: 0.5 for x in a})


def run(fake, state=None, **k):
    return small.scan(fake, None, state or {}, now=NOW, **k)


def test_keeps_the_most_traded_pools_that_can_be_ranked(chain):
    rows = [row("A", volume=5e6), row("RISKY", volume=9e6), row("NEW", volume=8e6, age=3), row("THIN", volume=7e6, tvl=1e4),
            row("B", volume=4e6), row("C", volume=3e6)]
    f = Fake(rows, risky=("RISKY",))
    res, candles, state = run(f, size=2)
    assert {p["address"] for p in res["pools"]} == {"A", "B"} == set(candles)
    assert res["mode"] == "small" and all(p["net_apy_pct"] is not None for p in res["pools"])
    assert not any("NEW" in x or "THIN" in x for x in f.log if "multi" not in x)  # no call for pools that cannot be ranked
    assert "RISKY" in state["high"] and "RISKY" not in state["watch"] and "NEW" in state["watch"]
    assert "unused" not in state["info"]["A"]["rows"][0]["attributes"]
    # next day: token data and the high-risk verdict come from the state
    f2 = Fake(rows, risky=("RISKY",))
    run(f2, state, size=2)
    assert not any(x.endswith("/info") for x in f2.log) and not any("RISKY" in x for x in f2.log)


def test_volume_is_converted_with_the_quote_price(chain):
    res, candles, _ = run(Fake([row("S", quote=small.SOL), row("U"), row("O", quote="other")]))
    vol = {a: c["day"][0][4] for a, c in candles.items()}
    assert vol == {"S": 100_000.0, "U": 1000.0, "O": 1000.0} and candles["S"]["day"][0][3] == 200.0
    by = {p["address"]: p for p in res["pools"]}
    assert by["S"]["vol_avg_7d_usd"] == pytest.approx(by["U"]["vol_avg_7d_usd"] * 100)


def test_never_passes_the_call_limit(chain):
    f = Fake([row(f"P{i}", quote="other", dex="orca") for i in range(20)])
    res, _, _ = run(f, max_calls=40)
    assert f.calls <= 40 and 0 < len(res["pools"]) < 20


def test_a_missing_quote_price_is_not_a_day_without_trades(chain):
    f = Fake([row("S", quote=small.SOL), row("U")])
    get = f.get
    f.get = lambda path, **k: ({"data": {"attributes": {"ohlcv_list": []}}} if small.SOL_USDC in path else get(path, **k))
    res, _, _ = run(f)
    assert [p["address"] for p in res["pools"]] == ["U"] and res["not_read"] == 1


def test_api_answers_come_from_the_file(chain, monkeypatch, tmp_path):
    res, candles, _ = run(Fake([row("A", dex="orca")]))
    path = tmp_path / "small.json"
    path.write_text(json.dumps({"generated_at": res["generated_at"], "now": NOW, "pools": res["pools"], "candles": candles}))
    st = small.stored(str(path))
    assert small.stored(str(tmp_path / "none.json")) is None

    class Rpc:
        def accounts(self, keys):
            return {k: (ORCA, b"") for k in keys}
    monkeypatch.setattr(sim, "full_range_factors", lambda a, rpc, acc: {a[0]: 0.5})
    out = sim.pool_extras("A", cg=st, rpc=Rpc())
    assert len(out["history"]) == 31 and out["provenance"] == "delayed" and out["prices_at"] == res["generated_at"]
    assert sim.pool_extras("B", cg=st, rpc=Rpc())["error"] == lookup.NOT_LISTED
    assert len(sim._ohlcv(st, "A", "hour", "usd", 169)) == 31  # the fake has 31 candles
    with pytest.raises(Unavailable):
        st.get("/networks/solana/pools/A/info")
    assert lookup.cg_pools(st, ["A", "B"]).keys() == {"A"} and st.calls == 0


def test_runs_once_a_day(tmp_path):
    path = tmp_path / "scan.json"
    assert small.due(str(path))
    path.write_text(json.dumps({"mode": "small", "generated_at": "2026-12-31T00:00:00Z"}))
    made = 1798675200
    assert not small.due(str(path), now=made + 18 * 3600) and small.due(str(path), now=made + 21 * 3600)
    path.write_text(json.dumps({"generated_at": "2026-12-31T00:00:00Z"}))
    assert small.due(str(path), now=made)


def test_the_demo_key_goes_to_the_demo_host(monkeypatch):
    monkeypatch.setenv("COINGECKO_API_KEY", "pro")
    assert cg.CoinGecko().base == cg.PRO
    monkeypatch.setenv("COINGECKO_DEMO_KEY", "demo")
    c = cg.CoinGecko(min_interval=0)
    seen = {}

    def opened(req, timeout):
        seen.update(req.headers, url=req.full_url)
        raise cg.urllib.error.HTTPError(req.full_url, 404, "", {}, None)
    monkeypatch.setattr(cg.urllib.request, "urlopen", opened)
    with pytest.raises(NotFound):
        c.get("/x")
    assert seen["url"].startswith(cg.DEMO) and seen["X-cg-demo-api-key"] == "demo" and "X-cg-pro-api-key" not in seen
