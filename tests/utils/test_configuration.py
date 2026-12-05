import pytest

from utils.configuration import Configuration


def _configuration(config: dict) -> Configuration:
    configuration = Configuration.__new__(Configuration)
    configuration.config = config
    return configuration


@pytest.mark.parametrize("config", [{}, {"derivatives_account_id": ""}])
def test_derivatives_account_is_none_when_not_configured(config):
    assert _configuration(config).derivatives_account_id is None


def test_derivatives_account_is_read_from_config():
    configuration = _configuration({"derivatives_account_id": "CFD-001"})
    assert configuration.derivatives_account_id == "CFD-001"


def test_break_even_offset_defaults_to_two_points():
    assert _configuration({}).break_even_offset_points == 2.0
    assert (
        _configuration(
            {"break_even_offset_points": 0}
        ).break_even_offset_points
        == 0.0
    )
