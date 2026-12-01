import unittest
from html import escape
from html.parser import HTMLParser

from lotbound.core import Stratum, audit
from lotbound.report import render_report


class ReportHTML(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.attributes = []
        self.rows = []
        self.row = None
        self.cell = None
        self.feed(html)

    def handle_starttag(self, tag, attributes):
        self.tags.append(tag)
        self.attributes.extend(attributes)
        if tag == "tr":
            self.row = []
        if tag in {"td", "th"}:
            self.cell = []

    def handle_endtag(self, tag):
        if tag in {"td", "th"}:
            self.row.append("".join(self.cell).strip())
            self.cell = None
        if tag == "tr":
            self.rows.append(self.row)
            self.row = None

    def handle_data(self, text):
        if self.cell is not None:
            self.cell.append(text)


class ReportTests(unittest.TestCase):
    def test_compares_bounds_and_matches_rows_by_name(self):
        observed = audit([Stratum("North", 5, 4), Stratum("South", 5, 1)])
        comparison = audit([Stratum("South", 5, 2), Stratum("North", 5, 3)])

        html = render_report(observed, comparison=comparison)
        report = ReportHTML(html)

        self.assertIn("40%", html)
        self.assertIn("30%", html)
        self.assertIn("95%", html)
        self.assertIn(["North", "5", "4 / 3", "0 / 1"], report.rows)
        self.assertIn(["South", "5", "1 / 2", "4 / 2"], report.rows)
        self.assertEqual(report.tags.count("h1"), 1)
        self.assertIn(("lang", "en"), report.attributes)

    def test_escapes_names_and_runs_with_no_external_assets(self):
        name = 'North & East “\u96ea” </bdi><script>alert("test")</script>'
        result = audit([Stratum(name, 5, 5)])

        html = render_report(result)
        report = ReportHTML(html)

        self.assertIn(escape(name), html)
        self.assertIn([name, "5", "5", "0"], report.rows)
        self.assertIn("0%", html)
        self.assertNotIn("script", report.tags)
        resources = [(key, value) for key, value in report.attributes if key in {"src", "href"}]
        self.assertEqual(resources, [("href", "data:,")])

    def test_all_unsampled_strata_are_reported_without_a_first_excluded_count(self):
        result = audit([Stratum("Unsampled", 5, 0)])

        html = render_report(result)
        report = ReportHTML(html)

        self.assertIn(["Unsampled", "5", "0", "5"], report.rows)
        self.assertIn("100%", html)
        self.assertNotIn("Comparison sample allocation", html)
        self.assertIn("Full population is within the bound", html)
