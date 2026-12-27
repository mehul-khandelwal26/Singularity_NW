"""Offline checks for the local package and its environment."""

from pathlib import Path
from zoneinfo import ZoneInfo

import data.bhavcopy


def test_local_package():
    component = Path(__file__).resolve().parents[1]
    assert Path(data.bhavcopy.__file__).resolve().parent == component / "bhavcopy"


def test_exchange_timezone_available():
    assert ZoneInfo("Asia/Kolkata").key == "Asia/Kolkata"
