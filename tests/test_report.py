import unittest
from fractions import Fraction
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
        self.header_rows = []
        self.in_header = False
        self.row = None
        self.cell = None
        self.feed(html)

    def handle_starttag(self, tag, attributes):
        self.tags.append(tag)
        self.attributes.extend(attributes)
        if tag == "thead":
            self.in_header = True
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
            if self.in_header:
                self.header_rows.append(self.row)
            self.row = None
        if tag == "thead":
            self.in_header = False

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
        self.assertIn("Primary sample allocation", html)
        self.assertIn("Comparison sample allocation", html)
        self.assertIn('<caption class="plan-caption">Primary</caption>', html)
        self.assertIn('<caption class="plan-caption">Comparison</caption>', html)
        self.assertEqual(report.header_rows.count(["Stratum", "Units", "Inspected", "At bound"]), 2)
        self.assertIn(["North", "5", "4", "0"], report.rows)
        self.assertIn(["North", "5", "3", "1"], report.rows)
        self.assertIn(["South", "5", "1", "4"], report.rows)
        self.assertIn(["South", "5", "2", "2"], report.rows)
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

    def test_uses_exact_nominal_confidence_for_a_small_decimal_alpha(self):
        result = audit([Stratum("North", 5, 5)], alpha="0.000000000001")

        html = render_report(result)

        self.assertIn("99.9999999999% nominal confidence", html)
        self.assertRegex(
            html, r'Maximum miss probability</strong>\s+<span class="edge-threshold">Risk threshold '
            r'<strong>0\.0000000001%</strong>',
        )
        self.assertIn("below alpha", html)

    def test_distinguishes_endpoints_that_round_to_the_same_probability(self):
        population, remaining = 1_000_000, 549
        alpha = Fraction(remaining * (remaining - 1), population * (population - 1))
        result = audit([Stratum("North", population, 2)], alpha=alpha)

        html = render_report(result).lower()

        self.assertEqual(html.count("\u22480.00003%</strong>"), 2)
        self.assertIn("above alpha", html)
        self.assertIn("equals alpha", html)

    def test_explains_maximum_miss_probability_and_hypothetical_placement(self):
        result = audit([Stratum("North", 10, 4)])

        html = render_report(result)
        report = ReportHTML(html)

        self.assertIn('id="observed-risk-heading">Maximum miss probability</strong>', html)
        self.assertIn(("aria-labelledby", "observed-risk-heading"), report.attributes)
        self.assertIn("chance of finding zero exceptions", " ".join(html.split()))
        self.assertIn('id="table-note">At bound shows a hypothetical placement', html)
        self.assertIn(("aria-describedby", "table-note"), report.attributes)
        self.assertIn("CSV row order", html)

    def test_explains_repeated_sample_coverage_and_design_assumptions(self):
        result = audit([Stratum("North", 10, 4)])

        text = " ".join(render_report(result).split())

        self.assertIn("complete sampling frame", text)
        self.assertIn("mutually exclusive strata", text)
        self.assertIn("Confirm the sampling design and classification accuracy separately", text)
        self.assertIn("Repeated-sample coverage is at least the nominal confidence level", text)
        self.assertIn("full lot size as the upper bound when any exception is found", text)

    def test_only_synthetic_comparison_is_labeled_synthetic(self):
        primary = audit([Stratum("North", 10, 4)])
        comparison = audit([Stratum("North", 10, 5)])

        html = render_report(primary, comparison=comparison, synthetic=True)

        self.assertIn("Synthetic warehouse data", html)
        self.assertIn("Uneven sample allocation", html)
        self.assertIn("Proportional sample allocation", html)
        self.assertIn("Uneven coverage ", html)
        self.assertIn("Proportional coverage ", html)
        self.assertIn('<caption class="plan-caption">Uneven</caption>', html)
        self.assertIn('<caption class="plan-caption">Proportional</caption>', html)
        self.assertIn("each conditional on zero detected exceptions", html)
        self.assertNotIn("Synthetic warehouse data", render_report(primary, comparison=comparison))

    def test_renders_optional_tolerance_decision_and_reproducible_reference(self):
        primary = audit([Stratum("North", 5, 4), Stratum("South", 5, 1)])
        comparison = audit([Stratum("North", 5, 3), Stratum("South", 5, 2)])
        reference = audit([Stratum("Whole lot", 10, 5)])

        html = render_report(
            primary, comparison=comparison, synthetic=True, tolerance=3, reference=reference
        )

        self.assertIn("30% exception tolerance", html)
        self.assertIn("<dt>Uneven</dt><dd>Bound exceeds tolerance</dd>", html)
        self.assertIn("<dt>Proportional</dt><dd>Bound is within tolerance</dd>", html)
        self.assertIn("Simple random sample reference", html)
        self.assertIn("3 exceptions", html)
        self.assertIn("Whole lot,10,5,0", html)
        self.assertIn("Risk threshold 5%", html)
        plain = render_report(primary, comparison=comparison)
        self.assertNotIn("exception tolerance", plain)
        self.assertNotIn("Simple random sample reference", plain)

    def test_incompatible_comparisons_share_the_same_validation(self):
        from lotbound.core import validate_comparison

        primary = audit([Stratum("North", 10, 4)])
        incompatible = (
            audit([Stratum("South", 10, 5)]),
            audit([Stratum("North", 11, 5)]),
            audit([Stratum("North", 10, 5)], alpha="0.01"),
        )
        message = "Comparison requires the same strata, populations and confidence."
        for comparison in incompatible:
            with self.subTest(comparison=comparison):
                with self.assertRaisesRegex(ValueError, message):
                    validate_comparison(primary, comparison)
                with self.assertRaisesRegex(ValueError, message):
                    render_report(primary, comparison=comparison)
