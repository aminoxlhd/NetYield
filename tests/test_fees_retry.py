import io, json, urllib.error

import pytest

from netyield import fees


def answers(monkeypatch, codes):
    """urlopen that fails with each code in turn, then returns one account. Returns the list of waits."""
    waits, codes = [], list(codes)

    def fake(req, timeout):
        if codes:
            raise urllib.error.HTTPError("http://rpc", codes.pop(0), "x", {}, None)
        return io.BytesIO(json.dumps({"result": {"value": [{"owner": "O", "data": ["AQI=", "base64"]}]}}).encode())

    monkeypatch.setattr(fees.urllib.request, "urlopen", fake)
    monkeypatch.setattr(fees.time, "sleep", waits.append)
    return waits


def test_busy_rpc_is_asked_again(monkeypatch):
    waits = answers(monkeypatch, [429, 503])
    assert fees.Rpc("http://rpc").accounts(["K"]) == {"K": ("O", b"\x01\x02")}
    assert waits == [0.5, 1.0]


@pytest.mark.parametrize("codes,waited", [([400], 0), ([429] * 6, 5)])
def test_gives_up(monkeypatch, codes, waited):
    waits = answers(monkeypatch, codes)
    with pytest.raises(urllib.error.HTTPError):
        fees.Rpc("http://rpc").accounts(["K"])
    assert len(waits) == waited
