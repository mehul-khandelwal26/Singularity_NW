from zipfile import ZipFile

import pytest

from data.bhavcopy.sources import archive_url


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
            stamp = filename[2:4] + "-" + filename[4:7] + "-" + filename[7:11]
        rows = [f"{stamp},ABC{i},EQ,IN{i},10,12,9,11,100,1100" for i in range(count)]
        table = "\n".join([header, *rows])
        with ZipFile(path, "w") as archive:
            archive.writestr(name or filename[:-4], change(table) if change else table)
        return path
    return create
