"""Render an audit as a standalone HTML report."""

from fractions import Fraction
from html import escape
from typing import Optional

from .core import AuditResult, validate_comparison
from .display import nominal_percent, percent, risk_relation


_CSS = """
:root {
  color-scheme: light;
  --ink: #182e2a;
  --muted: #4c605a;
  --paper: #f4f5ed;
  --panel: #fdfdf8;
  --line: #d9dfd2;
  --observed: #146958;
  --comparison: #9b522b;
  font-family: "Avenir Next", "Segoe UI", system-ui, sans-serif;
  font-variant-numeric: tabular-nums;
  background: var(--paper);
  color: var(--ink);
}
* { box-sizing: border-box; }
body { margin: 0; }
main { width: min(100% - 64px, 1120px); margin: 0 auto; padding: 26px 0 28px; }
header, .brand, .metric, .legend, .module-title, .metric-context {
  display: flex;
  align-items: center;
}
header { justify-content: space-between; gap: 12px; border-bottom: 1px solid var(--line); padding-bottom: 14px; }
.brand { gap: 10px; font-size: 18px; font-weight: 760; letter-spacing: -.03em; }
.brand, .emblem { flex-shrink: 0; }
.emblem { display: inline-flex; align-items: end; gap: 3px; width: 29px; height: 29px; padding: 7px; border-radius: 8px; background: #203c34; }
.emblem span { flex: 1; background: #caeea3; height: 40%; border-radius: 1px; }
.emblem span:nth-child(2) { height: 70%; }
.emblem span:nth-child(3) { height: 100%; }
.badge { min-width: 0; padding: 5px 10px; border: 1px solid #c8d3bf; border-radius: 6px; color: #355346; background: #eef2e7; font-size: 12px; font-weight: 690; overflow-wrap: anywhere; }
.intro { margin: 26px 0 20px; }
h1, h2, p, dl, dd { margin: 0; }
h1 { font-size: clamp(28px, 4.5vw, 49px); font-weight: 740; letter-spacing: -.053em; line-height: 1.12; }
.intro p { margin-top: 7px; font-size: 15px; color: var(--muted); line-height: 1.45; }
.intro strong { color: var(--ink); }
.bounds, .details, .supplemental { display: grid; gap: 14px; }
.bounds.compared { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.card { min-width: 0; border-radius: 14px; padding: 19px 22px 16px; border: 1px solid var(--line); }
.card.observed {
  color: #f7fbef;
  background: linear-gradient(135deg, #183a32, #234b3d);
  border-color: #234b3d;
  --card-muted: #dce8db;
  --card-line: #5f7b6d;
  --card-accent: #dcf6b6;
  --card-chip: #325446;
}
.card.comparison {
  color: #244434;
  background: linear-gradient(135deg, #edf4e0, #e2eed8);
  --card-muted: #415b48;
  --card-line: #c0d0b8;
  --card-accent: #244434;
  --card-chip: #f3f8eb;
}
.card h2 { font-size: 13px; font-weight: 700; letter-spacing: .02em; }
.metric { gap: 15px; flex-wrap: wrap; margin: 5px 0 3px; }
.big-number {
  color: var(--card-accent);
  font-size: clamp(40px, 5.5vw, 67px);
  font-weight: 760;
  letter-spacing: -.07em;
  line-height: 1.07;
  overflow-wrap: anywhere;
}
.metric-caption { font-size: 14px; font-weight: 650; color: var(--card-muted); }
.metric-context { flex-wrap: wrap; gap: 3px 13px; align-items: baseline; }
.sample-size { color: var(--card-muted); font-size: 12px; }
.metric-rate {
  padding: 5px 8px;
  border-radius: 5px;
  background: var(--card-chip);
  color: var(--card-accent);
  font-size: 12px;
  font-weight: 700;
}
.bound-edge {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px 12px;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--card-line);
  color: var(--card-muted);
  font-size: 12px;
  line-height: 1.4;
}
.bound-edge strong { color: var(--card-accent); font-weight: 700; }
.edge-context {
  display: flex;
  flex-wrap: wrap;
  gap: 3px 14px;
  grid-column: 1 / -1;
  overflow-wrap: anywhere;
}
.edge-title { font-weight: 700; }
.edge-relation { color: var(--card-accent); font-weight: 650; }
.details { grid-template-columns: minmax(0, .95fr) minmax(0, 1.05fr); margin-top: 15px; }
.module { min-width: 0; padding: 17px 17px 15px; border: 1px solid var(--line); border-radius: 13px; background: var(--panel); }
.module-title { align-items: flex-start; justify-content: space-between; gap: 6px 14px; flex-wrap: wrap; }
.module h2 { font-size: 17px; font-weight: 730; letter-spacing: -.025em; }
.supplemental { margin-top: 14px; grid-template-columns: repeat(auto-fit, minmax(min(100%, 360px), 1fr)); }
.decision-results { display: flex; flex-wrap: wrap; gap: 8px 20px; margin-top: 9px; font-size: 12px; }
.decision-results dt { color: var(--muted); }
.decision-results dd, .reference strong { font-weight: 730; }
.reference { margin-top: 5px; font-size: 13px; }
.reference-details { margin-top: 6px; font-size: 12px; }
.reference-details summary { width: fit-content; cursor: pointer; color: #0b604e; }
.reference-details pre { margin: 5px 0 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.legend { gap: 12px; flex-wrap: wrap; min-height: 24px; color: var(--muted); font-size: 12px; }
.swatch { display: inline-block; width: 9px; height: 9px; margin-right: 5px; border-radius: 2px; }
.swatch.observed, .fill.observed { background-color: var(--observed); }
.swatch.comparison, .fill.comparison { background-color: var(--comparison); }
.chart { margin-top: 8px; }
.chart-row {
  display: grid;
  grid-template-columns: minmax(85px, 1fr) minmax(0, 2.1fr);
  gap: 10px;
  align-items: center;
  padding: 6px 0;
  border-bottom: 1px solid #e9ece3;
}
.chart-row:last-child { border-bottom: 0; }
.chart-row dt { font-size: 13px; font-weight: 650; overflow-wrap: anywhere; }
.chart-row dd { min-width: 0; display: grid; gap: 2px; }
.series { display: grid; grid-template-columns: minmax(0, 1fr) 66px; align-items: center; gap: 6px; min-height: 14px; }
.track { height: 7px; border-radius: 2px; background: #e9ede4; }
.fill { display: block; height: 100%; border-radius: inherit; }
.series-value { color: var(--muted); font-size: 11px; text-align: right; line-height: 1.2; }
.audit-tables {
  display: grid;
  align-items: start;
  gap: 12px 14px;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 240px), 1fr));
  margin-top: 8px;
}
table { width: 100%; table-layout: fixed; border-collapse: collapse; font-size: 12px; }
.plan-caption { padding: 5px 6px; border-radius: 5px; text-align: left; background: #eef2e7; font-weight: 730; }
th, td { padding: 6px 3px; text-align: right; border-bottom: 1px solid #e9ece3; }
th[scope="row"], .stratum-header { text-align: left; padding-left: 0; }
th:last-child, td:last-child { padding-right: 0; }
thead th { font-size: 11px; font-weight: 750; color: var(--muted); overflow-wrap: anywhere; }
.stratum-header { width: 28%; }
tbody th { overflow-wrap: anywhere; font-weight: 640; }
td, tfoot th { white-space: nowrap; }
tfoot th, tfoot td { border-bottom: 0; font-weight: 740; }
.fine-print { margin-top: 6px; color: var(--muted); font-size: 11px; line-height: 1.5; }
.methods {
  margin-top: 14px;
  padding: 13px 16px;
  border: 1px solid var(--line);
  border-left: 3px solid #688b78;
  border-radius: 8px;
  background: #eef1e7;
  color: #3f554b;
  font-size: 12px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}
.methods h2 { font-size: inherit; font-weight: 750; color: var(--ink); }
.methods p { margin-top: 5px; }
.sr-only {
  position: absolute; width: 1px; height: 1px; padding: 0;
  margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0);
  white-space: nowrap; border: 0;
}
@media (max-width: 800px) {
  main { width: min(100% - 36px, 670px); }
  .details { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 580px) {
  main { width: calc(100% - 28px); padding-top: 14px; }
  .intro { margin: 18px 0 15px; }
  .bounds.compared { grid-template-columns: minmax(0, 1fr); }
  .card { padding: 15px; }
  .module { padding: 14px; }
  .chart-row { grid-template-columns: minmax(75px, 1fr) minmax(0, 2fr); }
}
@media (max-width: 360px) {
  table { font-size: 11px; }
}
@media print {
  :root { background: white; }
  main { width: 100%; padding: 0; }
  .card, .module, .methods { break-inside: avoid; print-color-adjust: exact; }
}
"""


def _endpoint_probability(probability: Fraction, alpha: Fraction) -> str:
    label = percent(probability, approximate_prefix="≈")
    relation = risk_relation(probability, alpha)
    return (
        f"<p><strong>{escape(label)}</strong></p>"
        f'<p class="edge-relation">{relation}</p>'
    )


def _card(result: AuditResult, title: str, variant: str, alpha_label: str) -> str:
    population = sum(stratum.population for stratum in result.strata)
    sample = sum(stratum.sample for stratum in result.strata)
    upper = result.upper
    excluded = result.first_excluded
    fraction = (
        f'<span class="metric-rate">{escape(percent(Fraction(upper.total, population), places=2))}'
        " of population</span>"
        if population
        else ""
    )
    excluded_text = (
        f'<div><p class="edge-title">First excluded <strong>{excluded.total:,}</strong></p>'
        f"{_endpoint_probability(excluded.probability, result.alpha)}</div>"
        if excluded is not None
        else "<p>Full population is within the bound</p>"
    )
    return f"""
      <article class="card {variant}">
        <h2>{title}</h2>
        <div class="metric">
          <strong class="big-number">{upper.total:,}</strong>
          {fraction}
        </div>
        <div class="metric-context">
          <p class="metric-caption">Upper count of exceptions</p>
          <p class="sample-size">{sample:,} inspected / {population:,} units</p>
        </div>
        <div class="bound-edge" role="group" aria-labelledby="{variant}-risk-heading">
          <p class="edge-context">
            <strong id="{variant}-risk-heading">Maximum miss probability</strong>
            <span class="edge-threshold">Risk threshold <strong>{alpha_label}</strong></span>
          </p>
          <div>
            <p class="edge-title">At bound</p>
            {_endpoint_probability(upper.probability, result.alpha)}
          </div>
          {excluded_text}
        </div>
      </article>"""


def _coverage_bar(coverage: Fraction, max_coverage: Fraction, variant: str, label: str) -> str:
    width = float(coverage / max_coverage) * 100 if max_coverage else 0
    return f"""
            <span class="series">
              <span class="sr-only">{label} coverage </span>
              <span class="track" aria-hidden="true">
                <span class="fill {variant}" style="width:{width:.6f}%"></span>
              </span>
              <span class="series-value">{escape(percent(coverage, places=2))}</span>
            </span>"""


def _audit_table(label: Optional[str], rows: list[tuple[str, int, int, int]]) -> str:
    caption = (
        f'<caption class="plan-caption">{label}</caption>'
        if label
        else '<caption class="sr-only">Audit counts by stratum</caption>'
    )
    body_rows = "\n".join(
        f'<tr><th scope="row"><bdi>{name}</bdi></th>'
        f"<td>{population:,}</td><td>{sample:,}</td><td>{defects:,}</td></tr>"
        for name, population, sample, defects in rows
    )
    population, sample, upper = (
        sum(row[column] for row in rows) for column in (1, 2, 3)
    )
    return f"""
          <table aria-describedby="table-note">
            {caption}
            <thead>
              <tr><th class="stratum-header" scope="col">Stratum</th><th scope="col">Units</th>
                <th scope="col">Inspected</th><th scope="col">At bound</th></tr>
            </thead>
            <tbody>{body_rows}</tbody>
            <tfoot>
              <tr><th scope="row">Total</th><td>{population:,}</td>
                <td>{sample:,}</td><td>{upper:,}</td></tr>
            </tfoot>
          </table>"""


def _tolerance_panel(
    tolerance: int, population: int, plans: list[tuple[str, AuditResult]]
) -> str:
    if type(tolerance) is not int or not 0 <= tolerance <= population:
        raise ValueError("Tolerance must be an integer count between zero and the lot size.")
    rate = escape(nominal_percent(Fraction(tolerance, population)))
    outcomes = "".join(
        f"<div><dt>{label}</dt><dd>Bound "
        f"{'is within' if result.upper.total <= tolerance else 'exceeds'} tolerance</dd></div>"
        for label, result in plans
    )
    return f"""
      <section class="module" aria-labelledby="tolerance-heading">
        <h2 id="tolerance-heading">{rate} exception tolerance</h2>
        <p class="fine-print">At most {tolerance:,} exceptions in the lot.</p>
        <dl class="decision-results">{outcomes}</dl>
      </section>"""


def _reference_panel(reference: AuditResult, alpha: Fraction, population: int) -> str:
    if (
        len(reference.strata) != 1
        or reference.strata[0].population != population
        or reference.alpha != alpha
    ):
        raise ValueError("Reference requires one stratum spanning the lot and the same confidence.")
    stratum = reference.strata[0]
    rate = escape(percent(Fraction(reference.upper.total, population), places=2))
    return f"""
      <section class="module" aria-labelledby="reference-heading">
        <h2 id="reference-heading">Simple random sample reference</h2>
        <p class="reference">Upper bound <strong>{reference.upper.total:,} exceptions</strong> ({rate})</p>
        <p class="fine-print">{population:,} units · {stratum.sample:,} inspected · 0 findings ·
          Risk threshold {escape(nominal_percent(alpha))}</p>
        <details class="reference-details">
          <summary>Reference CSV</summary>
          <pre><code>stratum,population,sample,exceptions
Whole lot,{population},{stratum.sample},0</code></pre>
        </details>
      </section>"""


def render_report(
    result: AuditResult,
    *,
    comparison: Optional[AuditResult] = None,
    synthetic: bool = False,
    tolerance: Optional[int] = None,
    reference: Optional[AuditResult] = None,
) -> str:
    """Render an audit, optional comparison, decision tolerance, and SRS reference."""
    compared = comparison is not None
    primary_label, comparison_label = (
        ("Uneven", "Proportional") if synthetic else ("Primary", "Comparison")
    )
    comparison_rows = {}
    if comparison is not None:
        validate_comparison(result, comparison)
        comparison_rows = {
            stratum.name: (stratum.sample, defects)
            for stratum, defects in zip(comparison.strata, comparison.upper.defects)
        }

    alpha = escape(nominal_percent(result.alpha))
    title = f"{primary_label} sample allocation" if compared else "Sample allocation"
    cards = _card(result, title, "observed", alpha)
    if comparison is not None:
        cards += _card(comparison, f"{comparison_label} sample allocation", "comparison", alpha)

    coverage_rows = []
    table_rows = []
    comparison_table_rows = []
    for stratum, defects in zip(result.strata, result.upper.defects):
        name = escape(stratum.name)
        table_rows.append((name, stratum.population, stratum.sample, defects))
        observed_rate = Fraction(stratum.sample, stratum.population)
        comparison_rate = Fraction(0)
        comparison_counts = comparison_rows.get(stratum.name)
        if comparison_counts is not None:
            sample, comparison_defects = comparison_counts
            comparison_table_rows.append((name, stratum.population, sample, comparison_defects))
            comparison_rate = Fraction(sample, stratum.population)
        coverage_rows.append((name, observed_rate, comparison_rate))

    max_coverage = max(
        (max(observed_rate, comparison_rate) for _, observed_rate, comparison_rate in coverage_rows),
        default=Fraction(0),
    )
    chart_rows = []
    for name, observed_rate, comparison_rate in coverage_rows:
        bars = _coverage_bar(observed_rate, max_coverage, "observed", primary_label)
        if compared:
            bars += _coverage_bar(comparison_rate, max_coverage, "comparison", comparison_label)
        chart_rows.append(
            f'<div class="chart-row"><dt><bdi>{name}</bdi></dt><dd>{bars}</dd></div>'
        )

    tables = _audit_table(primary_label if compared else None, table_rows)
    if compared:
        tables += _audit_table(comparison_label, comparison_table_rows)
    chart_rows_html = "\n".join(chart_rows)
    population = sum(stratum.population for stratum in result.strata)
    panels = []
    if tolerance is not None:
        plans = [(primary_label if compared else "Sample allocation", result)]
        if comparison is not None:
            plans.append((comparison_label, comparison))
        panels.append(_tolerance_panel(tolerance, population, plans))
    if reference is not None:
        panels.append(_reference_panel(reference, result.alpha, population))
    supplemental = (
        '<div class="supplemental">' + "".join(panels) + "</div>" if panels else ""
    )
    confidence = escape(nominal_percent(1 - result.alpha))
    synthetic_label = "<strong>Synthetic warehouse data.</strong> " if synthetic else ""
    legend = (
        f"""<div class="legend" aria-label="Chart legend">
             <span><i class="swatch observed" aria-hidden="true"></i>{primary_label}</span>
             <span><i class="swatch comparison" aria-hidden="true"></i>{comparison_label}</span>
           </div>"""
        if compared
        else ""
    )
    chart_note = (
        f"Share of units inspected within each stratum. "
        f"Shared scale 0 to {escape(percent(max_coverage, places=2))}."
        if max_coverage
        else "Each stratum has zero sampled units."
    )
    intro = (
        "Exact upper bounds for two plans on the same lot, each conditional on zero detected exceptions."
        if compared
        else "Exact one-sided confidence bound for a finite population after zero detected exceptions."
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>LotBound | Zero-exception audit</title>
  <link rel="icon" href="data:,">
  <style>{_CSS}</style>
</head>
<body>
  <main>
    <header>
      <div class="brand">
        <span class="emblem" aria-hidden="true"><span></span><span></span><span></span></span>
        LotBound
      </div>
      <p class="badge">{confidence} nominal confidence</p>
    </header>
    <div class="intro">
      <h1>How many exceptions could remain?</h1>
      <p>{synthetic_label}{intro}</p>
    </div>
    <section class="bounds{' compared' if compared else ''}" aria-label="Audit upper bounds">{cards}
    </section>
    {supplemental}
    <div class="details">
      <section class="module" aria-labelledby="coverage-heading">
        <div class="module-title">
          <h2 id="coverage-heading">Coverage by stratum</h2>
          {legend}
        </div>
        <dl class="chart">
          {chart_rows_html}
        </dl>
        <p class="fine-print">{chart_note}</p>
      </section>
      <section class="module" aria-labelledby="detail-heading">
        <h2 id="detail-heading">Audit detail</h2>
        <div class="audit-tables">{tables}</div>
        <p class="fine-print" id="table-note">At bound shows a hypothetical placement of exceptions
          that yields the maximum miss probability. CSV row order can determine which tied placement
          is shown. All tied placements give the same bound and miss probability.</p>
      </section>
    </div>
    <section class="methods" aria-labelledby="methods-heading">
      <h2 id="methods-heading">Design and coverage</h2>
      <p>Use a complete sampling frame with mutually exclusive strata. Draw a fixed-size simple
        random sample without replacement in each stratum, independently across strata.
        Confirm the sampling design and classification accuracy separately.</p>
      <p>Repeated-sample coverage is at least the nominal confidence level under this design
        if the rule uses the full lot size as the upper bound when any exception is found.
        The miss probability is the chance of finding zero exceptions. Endpoint decisions
        compare exact probabilities with the risk threshold.</p>
    </section>
  </main>
</body>
</html>
"""
