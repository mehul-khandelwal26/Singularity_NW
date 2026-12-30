"""CSV output shared by the historical study and the scenario runner."""
import csv


def write_table(path, header, rows):
    with path.open("w", encoding="utf8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header.split())
        writer.writerows(rows)
