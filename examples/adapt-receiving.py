"""Map one serialized receipt and its station export to LotBound CSVs."""

import argparse
import csv
import re
from collections import Counter
from pathlib import Path

from lotbound.display import configure_console_output
from lotbound.exchange import read_unit_rows


FLOOR_HEADER = ("Receipt No", "Part No", "Supplier Lot", "Pallet ID", "Tray", "Tray Position", "Serial Number")
FLOOR_FIELDS = tuple(name.casefold() for name in FLOOR_HEADER)
STATUS = {"pass": "ok", "fail": "exception"}


def unique_units(rows, column):
    units = {}
    for row in rows:
        serial = row[column]
        if serial in units:
            raise ValueError(f"{row.location(column)}: Duplicate serial {serial!r}. Keep one row per unit.")
        units[serial] = row
    return units


def read_receipt(path):
    rows = read_unit_rows(path, (*FLOOR_FIELDS, "qty (ea)"), collapse_header_spaces=True)
    units = unique_units(rows, "serial number")
    if not units:
        raise ValueError(f"{path}: No units. Export one row per serial number for one receipt and part.")
    first = next(iter(units.values()))
    for row in units.values():
        for column in ("receipt no", "part no"):
            if row[column] != first[column]:
                raise ValueError(f"{row.location(column)}: Use a separate export for each receipt and part.")
        if not re.fullmatch(r"0*1(?:\.0+)?", row["qty (ea)"]):
            raise ValueError(f"{row.location('qty (ea)')}: Export one unit per row with Qty (ea) equal to 1.")
    return units


def floor_rows(units, checklist):
    picks = unique_units(read_unit_rows(checklist, ("lot_id", "stratum", "unit_id")), "unit_id")
    for serial, pick in picks.items():
        row = units.get(serial)
        if row is None:
            raise ValueError(f"{pick.location('unit_id')}: Serial {serial!r} is missing. Use the matching receipt export.")
        for field, wms_field in (("lot_id", "receipt no"), ("stratum", "pallet id")):
            if pick[field] != row[wms_field]:
                raise ValueError(
                    f"{pick.location(field)}: Value disagrees with {row.location(wms_field)}. "
                    "Use the matching receipt export and checklist."
                )
        yield tuple(row[field] for field in FLOOR_FIELDS)


def station_results(path):
    rows = read_unit_rows(
        path, ("serial number", "result"), optional=("receipt no",), collapse_header_spaces=True,
    )
    units = unique_units(rows, "serial number")
    has_receipt = bool(units) and "receipt no" in next(iter(units.values())).values
    header = ("lot_id", "unit_id", "result") if has_receipt else ("unit_id", "result")
    records = []
    for serial, row in units.items():
        status = STATUS.get(row["result"].casefold())
        if status is None:
            raise ValueError(f"{row.location('result')}: Enter PASS or FAIL as recorded by the station.")
        records.append((row["receipt no"], serial, status) if has_receipt else (serial, status))
    return header, records


def main():
    configure_console_output()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("frame", "population", "pick", "result"):
        command = commands.add_parser(name)
        command.add_argument("source", type=Path, metavar="STATION" if name == "result" else "WMS")
        if name == "pick":
            command.add_argument("checklist", type=Path)
        command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    try:
        if args.command == "result":
            header, records = station_results(args.source)
            summary = f"Mapped {len(records):,} results to LotBound statuses."
        else:
            units = read_receipt(args.source)
            receipt = next(iter(units.values()))["receipt no"]
            if args.command == "frame":
                header = ("lot_id", "stratum", "unit_id")
                records = [(receipt, row["pallet id"], serial) for serial, row in units.items()]
                summary = f"Frame ready for receipt {receipt}: {len(units):,} units."
            elif args.command == "population":
                header = ("stratum", "population")
                counts = Counter(row["pallet id"] for row in units.values())
                records = sorted(counts.items())
                summary = f"Counted {len(units):,} units across {len(counts):,} pallets for receipt {receipt}."
            else:
                header = FLOOR_HEADER
                records = list(floor_rows(units, args.checklist))
                summary = f"Floor checklist ready for receipt {receipt}: {len(records):,} units."

        args.output.parent.mkdir(parents=True, exist_ok=True)
        encoding = "utf-8-sig" if args.command == "pick" else "utf-8"
        with args.output.open("x", encoding=encoding, newline="") as destination:
            writer = csv.writer(destination)
            writer.writerow(header)
            writer.writerows(records)
    except (OSError, ValueError) as error:
        parser.error(str(error))

    print(summary)
    print(f"CSV written to {args.output}.")


if __name__ == "__main__":
    main()
