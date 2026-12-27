from datetime import date

from data.bhavcopy.sources import archive_url


def test_legacy():
    assert archive_url(date(2021, 11, 30)) == (
        "https://nsearchives.nseindia.com/content/historical/EQUITIES/"
        "2021/NOV/cm30NOV2021bhav.csv.zip"
    )


def test_transition():
    assert archive_url(date(2024, 7, 5)).endswith("/JUL/cm05JUL2024bhav.csv.zip")
    assert archive_url(date(2024, 7, 8)).endswith(
        "/cm/BhavCopy_NSE_CM_0_0_0_20240708_F_0000.csv.zip"
    )
