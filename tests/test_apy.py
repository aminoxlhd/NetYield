import struct
from netyield.apy import fee_apy, full_range_il
from netyield import fees


def test_fee_apy():
    assert abs(fee_apy(500_000, 0.01, 100_000) - 1825.0) < 1e-9
    assert fee_apy(0, 0.01, 1) is None and fee_apy(1, None, 1) is None and fee_apy(1, 0.01, 0) is None


def test_il():
    assert full_range_il(1) == 0
    assert abs(full_range_il(4) - (-0.2)) < 1e-12


def test_orca_layout():
    b = bytearray(653); struct.pack_into("<H", b, 45, 400); struct.pack_into("<H", b, 47, 1300)
    assert fees.orca_fee(bytes(b)) == 0.0004 and abs(fees.orca_lp_share(bytes(b)) - 0.87) < 1e-12


def test_dlmm_layout():
    b = bytearray(904); struct.pack_into("<H", b, 8, 10000); struct.pack_into("<H", b, 80, 4); struct.pack_into("<H", b, 32, 1000)
    assert abs(fees.dlmm_base_fee(bytes(b)) - 0.0004) < 1e-12 and abs(fees.dlmm_lp_share(bytes(b)) - 0.9) < 1e-12


def test_clmm_config_layout():
    b = bytearray(117)
    struct.pack_into("<I", b, 43, 120000); struct.pack_into("<I", b, 47, 400); struct.pack_into("<I", b, 53, 40000)
    assert fees.clmm_config_fee(bytes(b)) == 0.0004 and abs(fees.clmm_lp_share(bytes(b)) - 0.84) < 1e-12


def test_b58():
    assert fees.b58encode(bytes(32)) == "1" * 32
