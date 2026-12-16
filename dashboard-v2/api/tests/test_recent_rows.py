import re

from src.data_sources.google_sheets import read_recent_rows, records_frame
from src.domain.pricing import prepare_price_daily_df

HEADER = ["crawl_date", "platform", "model", "effective_price"]


def sheet(days, rows_per_day=3):
    """A fake price_daily: header plus rows in date order, as Sheets returns them."""
    values = [HEADER]
    for day in range(1, days + 1):
        for n in range(rows_per_day):
            values.append([f"2026-11-{day:02d}", "Daraz", f"M{n}", "1,000"])
    return values


def fake_fetch(values, calls):
    def fetch(ranges):
        calls.append(list(ranges))
        out = []
        for item in ranges:
            match = re.fullmatch(r"'(.+)'!(\d+):(\d+)", item)
            if match:
                first, last = int(match.group(2)), int(match.group(3))
                out.append(values[first - 1:last])
            else:
                out.append([["sku", "standard_model"], ["a", "A"]])
        return out
    return fetch


def test_reads_only_the_recent_window():
    values = sheet(30)
    calls = []
    frame, extras = read_recent_rows(fake_fetch(values, calls), "price_daily", len(values), days=5, chunk=40, extra_ranges=("'sku_master'",))
    assert sorted(frame["crawl_date"].unique()) == [f"2026-11-{d:02d}" for d in range(25, 31)]
    assert frame["effective_price"].iloc[0] == 1000  # numbers parsed like get_all_records
    assert len(calls) == 1 and calls[0][2] == "'sku_master'"
    assert records_frame(extras[0]).to_dict("records") == [{"sku": "a", "standard_model": "A"}]


def test_reads_further_back_when_the_chunk_is_too_small():
    values = sheet(30)
    calls = []
    frame, _ = read_recent_rows(fake_fetch(values, calls), "price_daily", len(values), days=10, chunk=6)
    assert frame["crawl_date"].min() == "2026-11-20"
    assert len(calls) > 1


def test_short_sheet_is_read_whole():
    values = sheet(2)
    frame, _ = read_recent_rows(fake_fetch(values, []), "price_daily", len(values), days=35, chunk=20_000)
    assert len(frame) == 6


def test_iso_crawl_time_gives_the_same_timestamp():
    raw = records_frame([
        ["crawl_date", "crawl_time", "platform", "country", "brand", "model", "memory"],
        ["2026-12-01", "2026-12-01T03:40:02+00:00", "Daraz", "pk", "vivo", "Y05", "4/64"],
    ])
    out = prepare_price_daily_df(raw)
    assert str(out["crawl_datetime"].iloc[0]) == "2026-12-01 03:40:02+00:00"
