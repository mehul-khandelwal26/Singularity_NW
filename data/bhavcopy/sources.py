"""Expected NSE cash-market final archives."""

from datetime import date

ROOT = "https://nsearchives.nseindia.com/content"
SWITCH = date(2024, 7, 8)
MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()


def archive_url(day: date) -> str:
    if day < SWITCH:
        month = MONTHS[day.month - 1]
        name = f"cm{day.day:02}{month}{day.year}bhav.csv.zip"
        return f"{ROOT}/historical/EQUITIES/{day.year}/{month}/{name}"
    return f"{ROOT}/cm/BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"
