import unittest
from unittest.mock import MagicMock, patch

import gspread
import requests

from daraz_selfhosted import (
    CHECKPOINT_SIZE,
    classify_result,
    crawl_daraz_with_retries,
    normalized_key,
    upsert_daraz_rows,
)
from scraper import (
    GOOGLE_SHEETS_MAX_ATTEMPTS,
    PRICE_DAILY_COLUMNS,
    google_sheets_retry,
    parse_daraz,
    reset_google_sheets_connection_pool,
    upsert_price_daily_rows,
)


class FakeWorksheet:
    """In-memory price_daily: header row plus data rows, as get_all_values returns them."""

    def __init__(self, records):
        self.rows = [list(PRICE_DAILY_COLUMNS)] + [
            [record.get(column, "") for column in PRICE_DAILY_COLUMNS] for record in records
        ]
        self.batch_updates = []
        self.appends = []

    def get_all_values(self, value_render_option=None):
        return [list(values) for values in self.rows]

    def batch_update(self, data, value_input_option=None):
        self.batch_updates.append(list(data))
        for item in data:
            row_number = int(item["range"].split(":")[0][1:])
            self.rows[row_number - 1] = list(item["values"][0])

    def append_rows(self, values, value_input_option=None):
        self.appends.append(values)
        self.rows.extend(list(value) for value in values)

    def data(self):
        return [dict(zip(PRICE_DAILY_COLUMNS, values)) for values in self.rows[1:]]


def row(**overrides):
    value = {column: "" for column in PRICE_DAILY_COLUMNS}
    value.update({
        "crawl_date": "2026-08-23",
        "platform": "daraz",
        "country": "PK",
        "brand": "Example",
        "model": "Phone",
        "memory": "8/256",
        "product_url": "https://www.daraz.pk/products/example",
        "product_price": 100,
        "crawl_time": "2026-08-23T02:00:00+00:00",
    })
    value.update(overrides)
    return value


def failed(**overrides):
    return row(product_price="", original_price="", effective_price="",
               error_message="Product price not parsed", crawl_time="2026-08-23T09:00:00+00:00",
               **overrides)


class PriceDailyUpsertTests(unittest.TestCase):
    def test_new_price_replaces_todays_price(self):
        worksheet = FakeWorksheet([row(product_price=90)])

        counts = upsert_price_daily_rows(worksheet, [row(product_price=100)])

        self.assertEqual(counts, {"replaced": 1, "filled": 0, "kept": 0, "appended": 0})
        self.assertEqual(worksheet.appends, [])
        self.assertEqual(worksheet.batch_updates[0][0]["range"], "A2:N2")
        self.assertEqual([r["product_price"] for r in worksheet.data()], [100])

    def test_new_price_fills_row_that_had_no_price(self):
        worksheet = FakeWorksheet([failed()])

        counts = upsert_price_daily_rows(worksheet, [row(product_price=120)])

        self.assertEqual(counts["filled"], 1)
        self.assertEqual(len(worksheet.data()), 1)
        self.assertEqual(worksheet.data()[0]["product_price"], 120)
        self.assertEqual(worksheet.data()[0]["error_message"], "")

    def test_failed_crawl_keeps_earlier_price(self):
        worksheet = FakeWorksheet([row(product_price=90)])

        counts = upsert_price_daily_rows(worksheet, [failed()])

        self.assertEqual(counts["kept"], 1)
        self.assertEqual(worksheet.batch_updates, [])
        self.assertEqual(worksheet.data()[0]["product_price"], 90)

    def test_other_day_or_other_sku_is_appended(self):
        worksheet = FakeWorksheet([row(crawl_date="2026-08-22")])

        counts = upsert_price_daily_rows(
            worksheet, [row(), row(product_url="https://www.daraz.pk/products/other")]
        )

        self.assertEqual(counts["appended"], 2)
        self.assertEqual(len(worksheet.data()), 3)
        self.assertEqual(worksheet.batch_updates, [])

    def test_legacy_duplicates_all_get_merged_value(self):
        worksheet = FakeWorksheet([row(product_price=90), failed()])

        upsert_price_daily_rows(worksheet, [row(product_price=110)])

        self.assertEqual([r["product_price"] for r in worksheet.data()], [110, 110])

    def test_failed_crawl_repairs_legacy_failed_duplicate(self):
        worksheet = FakeWorksheet([row(product_price=90), failed()])

        upsert_price_daily_rows(worksheet, [failed()])

        self.assertEqual([r["product_price"] for r in worksheet.data()], [90, 90])

    def test_same_key_twice_in_one_batch_writes_once_and_keeps_price(self):
        worksheet = FakeWorksheet([])

        counts = upsert_price_daily_rows(worksheet, [row(country="BD"), failed(country="BD")])

        self.assertEqual(counts["appended"], 1)
        self.assertEqual(len(worksheet.data()), 1)
        self.assertEqual(worksheet.data()[0]["product_price"], 100)

    def test_daraz_wrapper_reports_updated_and_appended(self):
        worksheet = FakeWorksheet([row(product_price=90)])

        updated, appended = upsert_daraz_rows(worksheet, [row(), row(country="BD")])

        self.assertEqual((updated, appended), (1, 1))

    def test_key_is_case_and_whitespace_insensitive(self):
        self.assertEqual(
            normalized_key(row(platform=" Daraz ", country="pk", brand="EXAMPLE")),
            normalized_key(row(platform="daraz", country="PK", brand="example")),
        )

    def test_checkpoint_size_remains_twenty(self):
        self.assertEqual(CHECKPOINT_SIZE, 20)

    def test_lost_append_response_does_not_duplicate_daily_key(self):
        class LostResponseWorksheet(FakeWorksheet):
            def append_rows(self, values, value_input_option=None):
                super().append_rows(values, value_input_option)
                if len(self.appends) == 1:
                    raise requests.exceptions.ProxyError("response lost")

        worksheet = LostResponseWorksheet([])
        with patch("scraper.time.sleep"):
            counts = upsert_price_daily_rows(worksheet, [row(country="BD")])

        self.assertEqual(len(worksheet.appends), 1)
        self.assertEqual(len(worksheet.data()), 1)
        self.assertEqual(counts["appended"], 0)


class GoogleSheetsRetryTests(unittest.TestCase):
    def test_resets_bound_worksheet_connection_pool(self):
        adapter = MagicMock()

        class Worksheet:
            client = MagicMock()

            def operation(self):
                return None

        worksheet = Worksheet()
        worksheet.client.session.adapters = {"https://": adapter}
        reset_google_sheets_connection_pool(worksheet.operation)
        adapter.close.assert_called_once_with()

    @patch("scraper.time.sleep")
    def test_transport_errors_retry_and_recover(self, sleep):
        for error in (
            requests.exceptions.ProxyError("proxy"),
            requests.exceptions.ConnectionError("connection reset"),
            requests.exceptions.Timeout("timed out"),
            requests.exceptions.ChunkedEncodingError("response ended prematurely"),
        ):
            with self.subTest(error=type(error).__name__):
                operation = MagicMock(side_effect=[error, "ok"])
                self.assertEqual(google_sheets_retry(operation), "ok")
                self.assertEqual(operation.call_count, 2)
        self.assertEqual(sleep.call_count, 4)

    @patch("scraper.time.sleep")
    def test_transport_error_is_raised_after_max_attempts(self, sleep):
        operation = MagicMock(
            side_effect=requests.exceptions.ConnectionError("connection closed")
        )

        with self.assertRaises(requests.exceptions.ConnectionError):
            google_sheets_retry(operation)

        self.assertEqual(operation.call_count, GOOGLE_SHEETS_MAX_ATTEMPTS)
        self.assertEqual(sleep.call_count, GOOGLE_SHEETS_MAX_ATTEMPTS - 1)

    @patch("scraper.random.uniform", return_value=0)
    @patch("scraper.time.sleep")
    def test_transient_api_error_retry_remains_intact(self, _sleep, _uniform):
        response = MagicMock()
        response.status_code = 503
        response.json.return_value = {
            "error": {"code": 503, "message": "unavailable", "status": "UNAVAILABLE"}
        }
        operation = MagicMock(side_effect=[gspread.exceptions.APIError(response), "ok"])

        self.assertEqual(google_sheets_retry(operation), "ok")
        self.assertEqual(operation.call_count, 2)


class DarazResilienceTests(unittest.TestCase):
    @patch("daraz_selfhosted.time.sleep")
    @patch("daraz_selfhosted.parse_daraz")
    def test_transient_network_failure_retries_at_most_three_times(self, parse, _sleep):
        parse.side_effect = [
            {"error_message": "Crawl failed: Page.goto: net::ERR_CONNECTION_RESET"},
            {"error_message": "Crawl failed: Page.goto: net::ERR_CONNECTION_RESET"},
            {"error_message": "Crawl failed: Page.goto: net::ERR_CONNECTION_RESET"},
        ]

        result, _ = crawl_daraz_with_retries(
            object(),
            "https://example.test",
            {"country": "PK", "model": "Phone"},
        )

        self.assertEqual(parse.call_count, 3)
        self.assertEqual(result["error_message"], "Network failure after 3 attempts")

    @patch("daraz_selfhosted.random.uniform", return_value=3)
    @patch("daraz_selfhosted.time.sleep")
    @patch("daraz_selfhosted.parse_daraz")
    def test_parse_failure_gets_only_one_fresh_retry(self, parse, _sleep, _uniform):
        parse.return_value = {"error_message": "Product price not parsed"}

        result, _ = crawl_daraz_with_retries(object(), "https://example.test", {})

        self.assertEqual(parse.call_count, 2)
        self.assertEqual(result["error_message"], "Product price not parsed")

    @patch("daraz_selfhosted.parse_daraz")
    def test_unavailable_and_captcha_are_not_retried(self, parse):
        for message, category in (
            ("Daraz PDP unavailable / 404", "unavailable"),
            ("CAPTCHA detected; crawl not bypassed", "captcha"),
        ):
            with self.subTest(message=message):
                parse.reset_mock()
                parse.return_value = {"error_message": message}
                result, _ = crawl_daraz_with_retries(object(), "https://example.test", {})
                self.assertEqual(parse.call_count, 1)
                self.assertEqual(classify_result(result), category)


class FakeDarazPage:
    def __init__(self, status=200, title="Product", body="Product details"):
        self.response = type("Response", (), {"status": status})()
        self._title = title
        self._body = body

    def goto(self, *_args, **_kwargs):
        return self.response

    def locator(self, _selector):
        return self

    def inner_text(self):
        return self._body

    def title(self):
        return self._title

    def close(self):
        pass


class FakeDarazContext:
    def __init__(self, page):
        self.page = page

    def new_page(self):
        return self.page


class DarazUnavailablePageTests(unittest.TestCase):
    @patch("scraper.extract_daraz_product_price")
    def test_http_404_returns_unavailable_without_parsing_prices(self, extract_price):
        result = parse_daraz(FakeDarazContext(FakeDarazPage(status=404)), "https://example.test")

        self.assertEqual(result["error_message"], "Daraz PDP unavailable / 404")
        self.assertEqual(result["product_price"], "")
        extract_price.assert_not_called()

    @patch("scraper.extract_daraz_product_price")
    def test_daraz_error_body_returns_unavailable_without_parsing_prices(self, extract_price):
        page = FakeDarazPage(body="We're Sorry, an error has occurred. Recommended ৳3,156")

        result = parse_daraz(FakeDarazContext(page), "https://example.test")

        self.assertEqual(result["error_message"], "Daraz PDP unavailable / 404")
        extract_price.assert_not_called()


if __name__ == "__main__":
    unittest.main()
