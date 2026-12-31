"""Do not allow tests to send requests to any external HTTP service."""

from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def offline():
    with patch(
        "aiohttp.ClientSession._request",
        side_effect=AssertionError("Unexpected HTTP request"),
    ):
        yield
