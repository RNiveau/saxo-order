import pytest

from model.enum import MarketName, market_name_from_symbol


@pytest.mark.parametrize(
    "symbol, expected",
    [
        ("SGO:xpar", MarketName.EU),
        ("AAPL:xnas", MarketName.US),
        ("KO:XNYS", MarketName.US),
        ("SPY:xase", MarketName.US),
        ("GER40.I", MarketName.EU),
        ("", MarketName.EU),
        (None, MarketName.EU),
    ],
)
def test_market_name_from_symbol(symbol, expected):
    assert market_name_from_symbol(symbol) is expected
