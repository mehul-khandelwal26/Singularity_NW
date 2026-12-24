from functools import cache
from zipfile import ZipFile

import pytest

from data.bhavcopy.sources import MONTHS, archive_url


@cache
def synthetic_isin(i):
    base = f"INE{i // 100:03}A01{i % 100:02}"
    digits = "".join(str(int(character, 36)) for character in base)
    # The check digit will be appended on the right, so double the last digit here.
    total = 0
    for position, digit in enumerate(reversed(digits)):
        value = int(digit)
        if position % 2 == 0:
            value *= 2
        for part in str(value):
            total += int(part)
    check_digit = -total % 10
    return base + str(check_digit)


@pytest.fixture
def make_zip(tmp_path):
    def create(day, modern=False, count=2, change=None, name=None):
        filename = archive_url(day).split("/")[-1]
        path = tmp_path / filename
        if modern:
            header = "TradDt,TckrSymb,SctySrs,ISIN,OpnPric,HghPric,LwPric,ClsPric,TtlTradgVol,TtlTrfVal"
            stamp = str(day)
        else:
            header = "TIMESTAMP,SYMBOL,SERIES,ISIN,OPEN,HIGH,LOW,CLOSE,TOTTRDQTY,TOTTRDVAL"
            stamp = f"{day.day:02}-{MONTHS[day.month - 1]}-{day.year}"
        rows = [header]
        for index in range(count):
            isin = synthetic_isin(index)
            rows.append(f"{stamp},ABC{index},EQ,{isin},10,12,9,11,100,1100")
        table = "\n".join(rows)
        with ZipFile(path, "w") as archive:
            member_name = name or filename[:-4]
            if change:
                table = change(table)
            archive.writestr(member_name, table)
        return path
    return create
