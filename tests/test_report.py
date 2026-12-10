import unittest
from fractions import Fraction
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory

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
        self.assertIn("<h1>Zero exceptions found in both plans</h1>", html)
        self.assertIn("Both inputs have the same strata and population counts.", html)
        self.assertIn("Primary sample allocation", html)
        self.assertIn("Comparison sample allocation", html)
        self.assertIn('<caption class="plan-caption">Primary</caption>', html)
        self.assertIn('<caption class="plan-caption">Comparison</caption>', html)
        columns = ["Stratum", "Units", "Inspected", "Hypothetical exceptions at the bound"]
        self.assertEqual(report.header_rows.count(columns), 2)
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
        self.assertIn("<h1>Zero exceptions found</h1>", html)
        self.assertNotIn("Comparison sample allocation", html)
        self.assertIn("Full population is within the bound", html)

    def test_uses_exact_nominal_confidence_for_a_small_decimal_alpha(self):
        result = audit([Stratum("North", 5, 5)], alpha="0.000000000001")

        html = render_report(result)

        self.assertIn("99.9999999999% nominal confidence", html)
        self.assertIn("Coverage is at least 99.9999999999% across repeated samples", html)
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
        result = audit([
            Stratum("Receiving", 4000, 120), Stratum("Reserve", 3000, 60),
            Stratum("Pick faces", 2000, 18), Stratum("Returns", 1000, 2),
        ])

        html = render_report(result, tolerance=200)
        report = ReportHTML(html)

        self.assertIn("<h1>Insufficient evidence for the exception limit</h1>", html)
        self.assertIn("Preset limit of 200 exceptions (2% of the lot).", html)
        placement = (
            "One worst-case placement puts 776 exceptions in <bdi>Returns</bdi>, "
            "where 2 of 1,000 units were inspected."
        )
        self.assertIn(placement, html)
        self.assertRegex(
            html, r'<details class="bound-details">\s*<summary>Boundary probabilities</summary>',
        )
        self.assertLess(html.index("<h1>"), html.index("Preset limit of 200"))
        self.assertLess(html.index("Preset limit of 200"), html.index('class="big-number">776'))
        self.assertLess(html.index('class="big-number">776'), html.index(placement))
        self.assertLess(html.index(placement), html.index("Maximum miss probability"))
        self.assertIn('id="observed-risk-heading">Maximum miss probability</strong>', html)
        self.assertIn(("aria-labelledby", "observed-risk-heading"), report.attributes)
        self.assertIn("chance of finding zero exceptions", " ".join(html.split()))
        self.assertIn('id="table-note">These counts show a hypothetical placement', html)
        self.assertIn(("aria-describedby", "table-note"), report.attributes)
        self.assertIn("CSV row order", html)

    def test_explains_repeated_sample_coverage_and_design_assumptions(self):
        result = audit([Stratum("North", 10, 4)])

        text = " ".join(render_report(result).split())

        self.assertIn("complete sampling frame", text)
        self.assertIn("mutually exclusive strata", text)
        self.assertIn("Confirm the sampling design and classification accuracy separately", text)
        self.assertIn("Coverage is at least 95% across repeated samples", text)
        self.assertIn("full-lot bound after any finding", text)

    def test_only_synthetic_comparison_is_labeled_synthetic(self):
        primary = audit([Stratum("North", 10, 4)])
        comparison = audit([Stratum("North", 10, 5)])

        html = render_report(primary, comparison=comparison, synthetic=True)

        self.assertIn("Synthetic warehouse data", html)
        self.assertIn("Uneven sample allocation", html)
        self.assertIn("Proportional sample allocation", html)
        self.assertIn("Uneven sampling fraction ", html)
        self.assertIn("Proportional sampling fraction ", html)
        self.assertIn('<caption class="plan-caption">Uneven</caption>', html)
        self.assertIn('<caption class="plan-caption">Proportional</caption>', html)
        self.assertIn("<h1>Zero exceptions found in both plans</h1>", html)
        self.assertNotIn("Synthetic warehouse data", render_report(primary, comparison=comparison))

    def test_provided_labels_are_escaped_and_sampling_bars_have_visible_keys(self):
        lot = [Stratum("One", 10, 3)]
        primary = audit(lot)
        comparison = audit([Stratum("One", 10, 4)])
        primary_label = 'Initial <script>alert("test")</script>'
        comparison_label = "A" * 64

        html = render_report(
            primary, comparison=comparison,
            primary_label=primary_label, comparison_label=comparison_label,
        )
        report = ReportHTML(html)

        self.assertNotIn("script", report.tags)
        self.assertIn(escape(primary_label), html)
        self.assertIn(comparison_label, html)
        self.assertIn('class="series-key" aria-hidden="true">A</span>', html)
        self.assertIn('class="series-key" aria-hidden="true">B</span>', html)
        self.assertIn('class="legend-item"', html)
        solo = render_report(primary, primary_label=primary_label)
        self.assertIn(escape(primary_label), solo)

    def test_rejects_invalid_provided_labels(self):
        from lotbound.report import validate_plan_label

        result = audit([Stratum("One", 10, 3)])
        self.assertEqual(validate_plan_label("A" * 64), "A" * 64)
        for label in ("", " leading", "trailing ", "line\nbreak", "A" * 65):
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, "Plan labels"):
                render_report(result, primary_label=label)

    def test_identifies_both_plans_when_provided_labels_are_identical(self):
        primary = audit([Stratum("One", 10, 3)])
        comparison = audit([Stratum("One", 10, 5)])

        html = render_report(
            primary, comparison=comparison, tolerance=3,
            primary_label="Shared", comparison_label="Shared",
        )

        for key in ("A", "B"):
            identity = (
                f'<span class="plan-id">Plan {key}</span> '
                '<span class="plan-label"><bdi>Shared</bdi></span>'
            )
            with self.subTest(plan=key):
                self.assertIn(f"<h2>{identity} sample allocation</h2>", html)
                self.assertIn(f'<caption class="plan-caption">{identity}</caption>', html)
                self.assertIn(f"<dt>{identity}</dt>", html)
                self.assertIn(f'<span class="sr-only">{identity} sampling fraction </span>', html)

    def test_renders_optional_tolerance_decision_and_reproducible_reference(self):
        primary = audit([Stratum("North", 5, 4), Stratum("South", 5, 1)])
        comparison = audit([Stratum("North", 5, 3), Stratum("South", 5, 2)])
        reference = audit([Stratum("Whole lot", 10, 5)])

        html = render_report(
            primary, comparison=comparison, synthetic=True, tolerance=3, reference=reference
        )

        self.assertIn("30% exception tolerance", html)
        self.assertIn("<dt>Uneven</dt><dd>Insufficient evidence</dd>", html)
        self.assertIn("<dt>Proportional</dt><dd>Supports tolerance</dd>", html)
        self.assertLess(html.index("Supports tolerance"), html.index("Maximum miss probability"))
        self.assertIn("Simple random sample reference", html)
        self.assertIn("3 exceptions", html)
        self.assertIn("Whole lot,10,5,0", html)
        self.assertIn("Risk threshold 5%", html)
        plain = render_report(primary, comparison=comparison)
        self.assertNotIn("exception tolerance", plain)
        self.assertNotIn("Simple random sample reference", plain)

    def test_cli_report_distinguishes_sparse_sampling_and_chart_scale(self):
        from lotbound.cli import main

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = [root / "one.csv", root / "two.csv"]
            for sample, path in enumerate(paths, start=1):
                path.write_text(
                    f"stratum,population,sample,exceptions\nWhole lot,500000,{sample},0\n",
                    encoding="utf-8",
                )
            report = root / "report.html"
            self.assertEqual(main(["compare", *map(str, paths), "--report", str(report)]), 0)
            html = report.read_text(encoding="utf-8")

        self.assertIn('class="series-value">0.0002%</span>', html)
        self.assertIn('class="series-value">0.0004%</span>', html)
        self.assertIn("Shared scale 0 to 0.0004%.", html)

    def test_near_tolerance_bound_preserves_four_percent_decimals(self):
        from lotbound.cli import main

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            plan = root / "plan.csv"
            plan.write_text(
                "stratum,population,sample,exceptions\nWhole lot,1000000,148,0\n",
                encoding="utf-8",
            )
            report = root / "report.html"
            self.assertEqual(
                main(["audit", str(plan), "--report", str(report), "--tolerance-count", "20000"]),
                0,
            )
            html = report.read_text(encoding="utf-8")

        self.assertIn(">20,036</strong>", html)
        self.assertIn(">2.0036% of population</span>", html)
        self.assertIn("Preset limit of 20,000 exceptions (2% of the lot).", html)
        self.assertIn("Insufficient evidence", html)

    def test_reports_an_approximation_only_when_a_displayed_rate_is_rounded(self):
        result = audit([Stratum("Whole lot", 6, 1)])

        html = render_report(result)

        self.assertIn('class="series-value">\u224816.6667%</span>', html)
        self.assertIn("Shared scale 0 to \u224816.6667%.", html)
        self.assertIn(">\u224883.3333% of population</span>", html)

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
