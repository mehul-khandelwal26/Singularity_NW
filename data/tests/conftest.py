from functools import cache
from zipfile import ZipFile

import pytest

from data.bhavcopy.sources import MONTHS, archive_url


@cache
def synthetic_isin(i):
    base = f"INE{i // 100:03}A01{i % 100:02}"
    digits = "".join(str(int(char, 36)) for char in base)
    total = sum(int(d) for d in digits[-2::-2])
    total += sum(sum(map(int, str(2 * int(d)))) for d in digits[::-2])
    return base + str(-total % 10)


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
        rows = [f"{stamp},ABC{i},EQ,{synthetic_isin(i)},10,12,9,11,100,1100" for i in range(count)]
        table = "\n".join([header, *rows])
        with ZipFile(path, "w") as archive:
            archive.writestr(name or filename[:-4], change(table) if change else table)
        return path
    return create
