import logging

from utils.logger import Logger


def test_lines_do_not_reach_the_handler_of_lambda():
    records = []
    lambda_handler = logging.Handler()
    lambda_handler.emit = records.append
    root = logging.getLogger()
    root.addHandler(lambda_handler)
    try:
        Logger.get_logger("test").warning("once")
    finally:
        root.removeHandler(lambda_handler)

    assert records == []
