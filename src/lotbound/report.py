"""Render an audit as a standalone HTML report."""

from fractions import Fraction
from html import escape
from typing import Optional, Sequence

from .core import AuditResult, validate_comparison, validate_tolerance
from .display import largest_exception_allocation, nominal_percent, percent, risk_relation
from .exchange import ARCHIVE_LABELS, ArchiveRecord
from .weekly import _UnitTable


_CSS = """
:root {
  color-scheme: light;
  --ink: #111;
  --muted: #555;
  --line: #ccc;
  --observed: #1f5fa8;
  --comparison: #c9781e;
  font: 16px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", "Helvetica Neue", Arial, sans-serif;
  font-variant-numeric: tabular-nums;
  background: #fff;
  color: var(--ink);
}
* { box-sizing: border-box; }
body { margin: 0; }
main { width: min(100% - 40px, 1000px); margin: 0 auto; padding: 0 0 28px; }
.metric, .legend, .module-title, .metric-context {
  display: flex;
  align-items: baseline;
}
header {
  border-bottom: 1px solid var(--line);
  padding-block: 10px;
  font-weight: 700;
}
.intro { margin: 24px 0 20px; }
h1, h2, p, dl, dd { margin: 0; }
h1 { font-size: 28px; font-weight: 700; line-height: 1.25; }
.intro p { margin-top: 6px; color: var(--muted); }
.intro strong { color: var(--ink); }
.bounds, .details { display: grid; gap: 24px; }
.bounds.compared { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.card { min-width: 0; border-top: 3px solid var(--observed); padding-top: 10px; }
.card.comparison { border-top-color: var(--comparison); }
.card h2 { font-size: 16px; font-weight: 600; overflow-wrap: anywhere; }
.plan-id {
  border: 1px solid currentColor;
  border-radius: 3px;
  padding: 0 4px;
  white-space: nowrap;
  font-size: .85em;
  font-weight: 600;
}
.metric { gap: 12px; flex-wrap: wrap; margin: 4px 0 2px; }
.big-number { font-size: 32px; font-weight: 700; line-height: 1.25; overflow-wrap: anywhere; }
.metric-caption { font-weight: 600; }
.metric-context { flex-wrap: wrap; gap: 2px 12px; }
.sample-size { color: var(--muted); font-size: 14px; }
.metric-rate { color: var(--muted); font-size: 16px; }
.key-stratum { margin-top: 6px; overflow-wrap: anywhere; }
.bound-details { margin-top: 10px; padding-top: 6px; border-top: 1px solid var(--line); font-size: 14px; }
.bound-edge {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px 12px;
  margin-top: 6px;
  color: var(--muted);
  font-size: 14px;
  line-height: 1.4;
}
.bound-edge strong { color: var(--ink); font-weight: 600; }
.edge-context {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 14px;
  grid-column: 1 / -1;
  overflow-wrap: anywhere;
}
.edge-title { font-weight: 600; color: var(--ink); }
.details { grid-template-columns: minmax(0, .95fr) minmax(0, 1.05fr); margin-top: 28px; border-top: 1px solid var(--line); padding-top: 20px; }
.module { min-width: 0; }
.module-title { justify-content: space-between; gap: 6px 14px; flex-wrap: wrap; }
.module h2 { font-size: 18px; font-weight: 700; }
.tolerance { margin-bottom: 16px; }
.supplemental { margin-top: 24px; }
.decision-results { display: flex; flex-wrap: wrap; gap: 8px 20px; margin-top: 8px; font-size: 14px; }
.decision-results div { min-width: 0; max-width: 100%; overflow-wrap: anywhere; }
.decision-results dt { color: var(--muted); }
.decision-results dd, .reference strong { font-weight: 600; }
.reference { margin-top: 4px; }
.reference-details { margin-top: 6px; font-size: 14px; }
.bound-details summary, .reference-details summary { width: fit-content; cursor: pointer; color: #0645ad; }
.reference-details pre { margin: 5px 0 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.legend { gap: 6px 12px; flex-wrap: wrap; max-width: 100%; color: var(--muted); font-size: 14px; }
.legend-item {
  display: grid;
  grid-template-columns: 16px minmax(0, 1fr);
  align-items: baseline;
  gap: 5px;
  min-width: 0;
  max-width: 100%;
  overflow-wrap: anywhere;
}
.series-key {
  border: 1px solid #999;
  border-radius: 2px;
  color: var(--ink);
  text-align: center;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.2;
}
.fill.observed { background-color: var(--observed); }
.fill.comparison { background-color: var(--comparison); }
.chart { margin-top: 8px; }
.chart-row {
  display: grid;
  grid-template-columns: minmax(85px, 1fr) minmax(0, 2.1fr);
  gap: 10px;
  align-items: center;
  padding: 6px 0;
  border-bottom: 1px solid #e2e2e2;
}
.chart-row:last-child { border-bottom: 0; }
.chart-row dt { font-size: 14px; font-weight: 600; overflow-wrap: anywhere; }
.chart-row dd { min-width: 0; display: grid; gap: 2px; }
.series { display: grid; grid-template-columns: minmax(0, 1fr) 66px; align-items: center; gap: 6px; min-height: 14px; }
.series.with-key { grid-template-columns: 16px minmax(0, 1fr) 66px; }
.track { height: 8px; background: #eee; }
.fill { display: block; height: 100%; }
.series-value { color: var(--muted); font-size: 13px; text-align: right; line-height: 1.2; }
.audit-tables {
  display: grid;
  align-items: start;
  gap: 12px 20px;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 264px), 1fr));
  margin-top: 8px;
}
table { width: 100%; table-layout: fixed; border-collapse: collapse; font-size: 14px; }
.plan-caption { padding: 4px 0; text-align: left; font-weight: 600; overflow-wrap: anywhere; }
th, td { padding: 5px 3px; text-align: right; border-bottom: 1px solid #e2e2e2; }
th[scope="row"], .stratum-header { text-align: left; padding-left: 0; }
th:last-child, td:last-child { padding-right: 0; }
thead th { font-size: 13px; font-weight: 600; border-bottom: 1px solid #999; overflow-wrap: anywhere; }
.stratum-header { width: 26%; }
tbody th { overflow-wrap: anywhere; font-weight: 400; }
td, tfoot th { white-space: nowrap; }
tfoot th, tfoot td { border-bottom: 0; font-weight: 600; }
.fine-print { margin-top: 6px; color: var(--muted); font-size: 13px; line-height: 1.5; }
.methods {
  margin-top: 24px;
  padding-top: 16px;
  border-top: 1px solid var(--line);
  max-width: 46rem;
  font-size: 15px;
  overflow-wrap: anywhere;
}
.methods h2 { font-size: 16px; font-weight: 700; }
.methods p { margin-top: 5px; }
.sr-only {
  position: absolute; width: 1px; height: 1px; padding: 0;
  margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0);
  white-space: nowrap; border: 0;
}
@media (max-width: 800px) {
  main { width: min(100% - 32px, 670px); }
  .details { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 580px) {
  main { width: calc(100% - 24px); }
  .intro { margin: 18px 0 15px; }
  .bounds.compared { grid-template-columns: minmax(0, 1fr); }
  .chart-row { grid-template-columns: minmax(75px, 1fr) minmax(0, 2fr); }
}
@media (max-width: 360px) {
  table { font-size: 13px; }
}
@media print {
  main { width: 100%; padding: 0; }
  .card, .module, .methods { break-inside: avoid; print-color-adjust: exact; }
}
"""


def validate_plan_label(label: str) -> str:
    """Validate a user-provided name for a sampling plan."""
    if (
        not isinstance(label, str)
        or not 1 <= len(label) <= 64
        or not label.isprintable()
        or label != label.strip()
    ):
        raise ValueError("Plan labels must be trimmed, printable, and 1 to 64 characters long.")
    return label


def _plan_identity(key: str, name: str) -> str:
    return f'<span class="plan-id">Plan {key}</span> <span class="plan-label">{name}</span>'


def _rate_label(value: Fraction) -> str:
    return escape(percent(value, places=4, approximate_prefix="≈"))


def _endpoint_probability(probability: Fraction, alpha: Fraction) -> str:
    label = percent(probability, approximate_prefix="≈")
    relation = risk_relation(probability, alpha)
    return (
        f"<p><strong>{escape(label)}</strong></p>"
        f'<p class="edge-relation">{relation}</p>'
    )


def _card(result: AuditResult, title: Optional[str], variant: str, alpha_label: str) -> str:
    population = sum(stratum.population for stratum in result.strata)
    sample = sum(stratum.sample for stratum in result.strata)
    upper = result.upper
    excluded = result.first_excluded
    bound_label = "Upper bound on exceptions"
    caption = f'          <p class="metric-caption">{bound_label}</p>\n' if title else ""
    fraction = (
        f'<span class="metric-rate">{_rate_label(Fraction(upper.total, population))}'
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
    key_stratum = ""
    allocation = largest_exception_allocation(result)
    if allocation is not None:
        stratum, defects = allocation
        exceptions = "exception" if defects == 1 else "exceptions"
        key_stratum = (
            f'<p class="key-stratum">One worst-case placement puts {defects:,} {exceptions} '
            f'in <bdi>{escape(stratum.name)}</bdi>, '
            f'where {stratum.sample:,} of {stratum.population:,} units were inspected.</p>'
        )
    return f"""
      <article class="card {variant}">
        <h2>{title or bound_label}</h2>
        <div class="metric">
          <strong class="big-number">{upper.total:,}</strong>
          {fraction}
        </div>
        <div class="metric-context">
{caption}          <p class="sample-size">{sample:,} inspected / {population:,} units</p>
        </div>
        {key_stratum}
        <details class="bound-details">
          <summary>Boundary probabilities</summary>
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
        </details>
      </article>"""


def _sampling_bar(
    rate: Fraction, max_rate: Fraction, variant: str, label: str, key: Optional[str] = None
) -> str:
    width = float(rate / max_rate) * 100 if max_rate else 0
    key_markup = f'<span class="series-key" aria-hidden="true">{key}</span>' if key else ""
    return f"""
            <span class="series{' with-key' if key else ''}">
              <span class="sr-only">{label} sampling fraction </span>
              {key_markup}
              <span class="track" aria-hidden="true">
                <span class="fill {variant}" style="width:{width:.6f}%"></span>
              </span>
              <span class="series-value">{_rate_label(rate)}</span>
            </span>"""


def _audit_table(
    label: Optional[str], rows: list[tuple[str, int, int, int]], *, short_heading: bool = False,
) -> str:
    caption = (
        f'<caption class="plan-caption">{label}</caption>'
        if label
        else '<caption class="sr-only">Audit counts by stratum</caption>'
    )
    bound_heading = "Exceptions at bound" if short_heading else "Hypothetical exceptions at the bound"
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
                <th scope="col">Inspected</th><th scope="col">{bound_heading}</th></tr>
            </thead>
            <tbody>{body_rows}</tbody>
            <tfoot>
              <tr><th scope="row">Total</th><td>{population:,}</td>
                <td>{sample:,}</td><td>{upper:,}</td></tr>
            </tfoot>
          </table>"""


def _tolerance_panel(
    tolerance: int, rate: str, plans: list[tuple[str, AuditResult]]
) -> str:
    outcomes = "".join(
        f"<div><dt>{label}</dt><dd>"
        f"{'Supports tolerance' if result.upper.total <= tolerance else 'Insufficient evidence'}"
        "</dd></div>"
        for label, result in plans
    )
    return f"""
      <section class="module tolerance" aria-labelledby="tolerance-heading">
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
    rate = _rate_label(Fraction(reference.upper.total, population))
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


def _inspection_record(record: ArchiveRecord) -> str:
    fields = "\n".join(
        f"        <div><dt>{label}</dt><dd><bdi>{escape(getattr(record, field))}</bdi></dd></div>"
        for field, label in ARCHIVE_LABELS
    )
    return f"""
    <section class="module supplemental" aria-labelledby="inspection-heading">
      <h2 id="inspection-heading">Inspection record</h2>
      <dl class="decision-results">
{fields}
      </dl>
    </section>"""


def render_report(
    result: AuditResult,
    *,
    comparison: Optional[AuditResult] = None,
    synthetic: bool = False,
    tolerance: Optional[int] = None,
    reference: Optional[AuditResult] = None,
    primary_label: Optional[str] = None,
    comparison_label: Optional[str] = None,
    archive: Optional[ArchiveRecord] = None,
    lot_id: Optional[str] = None,
) -> str:
    """Render an audit with optional comparison, reference, inspection record, or lot ID."""
    compared = comparison is not None
    default_primary, default_comparison = (
        ("Uneven", "Proportional") if synthetic else ("Primary", "Comparison")
    )
    primary_name = (
        f"<bdi>{escape(validate_plan_label(primary_label))}</bdi>"
        if primary_label is not None
        else default_primary if compared else "Sample allocation"
    )
    comparison_name = (
        f"<bdi>{escape(validate_plan_label(comparison_label))}</bdi>"
        if comparison_label is not None
        else default_comparison
    )
    customized = compared and (primary_label is not None or comparison_label is not None)
    primary_identity = _plan_identity("A", primary_name) if customized else primary_name
    comparison_identity = _plan_identity("B", comparison_name) if customized else comparison_name
    comparison_rows = {}
    if comparison is not None:
        validate_comparison(result, comparison)
        comparison_rows = {
            stratum.name: (stratum.sample, defects)
            for stratum, defects in zip(comparison.strata, comparison.upper.defects)
        }

    alpha = escape(nominal_percent(result.alpha))
    title: Optional[str] = f"{primary_identity} sample allocation" if compared else primary_identity
    if archive is not None and not compared and primary_label is None:
        title = None
    cards = _card(result, title, "observed", alpha)
    if comparison is not None:
        cards += _card(comparison, f"{comparison_identity} sample allocation", "comparison", alpha)

    sampling_rows = []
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
        sampling_rows.append((name, observed_rate, comparison_rate))

    max_sampling_rate = max(
        (max(observed_rate, comparison_rate) for _, observed_rate, comparison_rate in sampling_rows),
        default=Fraction(0),
    )
    chart_rows = []
    for name, observed_rate, comparison_rate in sampling_rows:
        bars = _sampling_bar(
            observed_rate, max_sampling_rate, "observed", primary_identity, "A" if compared else None
        )
        if compared:
            bars += _sampling_bar(comparison_rate, max_sampling_rate, "comparison", comparison_identity, "B")
        chart_rows.append(
            f'<div class="chart-row"><dt><bdi>{name}</bdi></dt><dd>{bars}</dd></div>'
        )

    tables = _audit_table(
        primary_identity if compared or primary_label is not None else None,
        table_rows, short_heading=archive is not None and not compared,
    )
    if compared:
        tables += _audit_table(comparison_identity, comparison_table_rows)
    chart_rows_html = "\n".join(chart_rows)
    population = sum(stratum.population for stratum in result.strata)
    confidence = escape(nominal_percent(1 - result.alpha))
    heading = "Zero exceptions found in both plans" if compared else "Zero exceptions found"
    context = f"{confidence} nominal confidence."
    if compared:
        context = f"Both inputs have the same strata and population counts. {context}"
    tolerance_intro = ""
    comparison_verdicts = ""
    if tolerance is not None:
        validate_tolerance(tolerance, population)
        rate = escape(nominal_percent(Fraction(tolerance, population)))
        if comparison is not None:
            plans = [(primary_identity, result), (comparison_identity, comparison)]
            comparison_verdicts = _tolerance_panel(tolerance, rate, plans)
        else:
            heading = (
                "Supports the exception limit" if result.upper.total <= tolerance
                else "Insufficient evidence for the exception limit"
            )
            tolerance_intro = f"<p>Preset limit of {tolerance:,} exceptions ({rate} of the lot).</p>"
            context = f"Zero exceptions found. {context}"
    supplemental = ""
    if reference is not None:
        panel = _reference_panel(reference, result.alpha, population)
        supplemental = f'<div class="supplemental">{panel}</div>'
    synthetic_label = "<strong>Synthetic warehouse data.</strong> " if synthetic else ""
    legend = (
        f"""<div class="legend" aria-label="Chart legend">
             <span class="legend-item"><span class="series-key" aria-hidden="true">A</span>{primary_name}</span>
             <span class="legend-item"><span class="series-key" aria-hidden="true">B</span>{comparison_name}</span>
           </div>"""
        if compared
        else ""
    )
    chart_note = (
        f"Shared scale 0 to {_rate_label(max_sampling_rate)}."
        if max_sampling_rate
        else "Each stratum has zero sampled units."
    )
    page_title = "LotBound | Zero-exception audit"
    inspection = ""
    lot_line = ""
    if archive is not None:
        page_title += f" | {escape(archive.receipt_no)}"
        inspection = _inspection_record(archive)
    elif lot_id is not None:
        safe_lot = escape(lot_id)
        page_title += f" | {safe_lot}"
        lot_line = f"\n      <p>Lot ID: <bdi>{safe_lot}</bdi></p>"
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{page_title}</title>
  <link rel="icon" href="data:,">
  <style>{_CSS}</style>
</head>
<body>
  <main>
    <header>LotBound</header>
    <div class="intro">
      <h1>{heading}</h1>{lot_line}
      {tolerance_intro}
      <p>{synthetic_label}{context}</p>
    </div>
    {comparison_verdicts}
    <section class="bounds{' compared' if compared else ''}" aria-label="Audit upper bounds">{cards}
    </section>{inspection}
    {supplemental}
    <div class="details">
      <section class="module" aria-labelledby="sampling-heading">
        <div class="module-title">
          <h2 id="sampling-heading">Sampling fraction by stratum</h2>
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
        <p class="fine-print" id="table-note">These counts show a hypothetical placement
          that yields the maximum miss probability. CSV row order can determine which tied placement
          is shown. All tied placements give the same bound and miss probability.</p>
      </section>
    </div>
    <section class="methods" aria-labelledby="methods-heading">
      <h2 id="methods-heading">Design assumptions</h2>
      <p>Use a complete sampling frame with mutually exclusive strata. Draw a fixed-size simple
        random sample without replacement in each stratum, independently across strata.
        Confirm the sampling design and classification accuracy separately.</p>
      <p>Coverage is at least {confidence} across repeated samples under the design, with the
        full-lot bound after any finding.</p>
      <p>The miss probability is the chance of finding zero exceptions. Endpoint decisions
        compare exact probabilities with the risk threshold.</p>
    </section>
  </main>
</body>
</html>
"""


def render_weekly_handoff(
    conclusion: str,
    metadata: Sequence[tuple[str, str]],
    columns: Sequence[str],
    rows: Sequence[Sequence[object]],
    *,
    title: str = "Weekly receiving handoff",
    caption: str = "Inspection decisions by receipt",
    unit_tables: Optional[Sequence[list[_UnitTable]]] = None,
) -> str:
    """Render a standalone receiving table with its conclusion and metadata."""
    fields = "\n".join(
        f"        <div><dt>{escape(label)}</dt><dd><bdi>{escape(value)}</bdi></dd></div>"
        for label, value in metadata
    )
    detail_columns = []
    visible_columns = list(range(len(columns)))
    if unit_tables is not None:
        detail_columns = [
            index for index, name in enumerate(columns)
            if name in ("Pallet IDs", "Supplier Lot", "Inspection Date")
        ]
        visible_columns = [index for index in visible_columns if index not in detail_columns]
        if columns[-1] == "Upper Bound (ea)" and all(row[-1] is None for row in rows):
            visible_columns.pop()
    headings = "".join(f'<th scope="col">{escape(columns[index])}</th>' for index in visible_columns)
    body = []
    sections = []
    signoff_styles = ""
    cell_classes = {}
    if unit_tables is not None:
        cell_classes = {"Order Line": "inspection-id", "Part No": "inspection-id", "Decision": "decision-text"}
        signoff_styles = """
    .weekly-table tbody th[scope="row"], .weekly-table td.inspection-id { white-space: nowrap; }
    .weekly-table td.decision-text { overflow-wrap: normal; }
    .module .weekly-table table { min-width: 0; }
    .module .weekly-table tbody td:nth-child(-n+2) { white-space: nowrap; }
"""
    for index, row in enumerate(rows, start=1):
        receipt = f"<bdi>{escape(str(row[0]))}</bdi>"
        if unit_tables is not None:
            anchor = f"inspection-{index}"
            key_columns = ("Receipt No", "Order Line", "Part No", "Inspection Item")
            key = " / ".join(escape(str(row[columns.index(name)])) for name in key_columns if name in columns)
            receipt = f'<a href="#{anchor}" aria-label="View details for {key}">{receipt}</a>'
            notes = "".join(
                f"<p>{escape(columns[column])} <bdi>{escape(str(row[column]))}</bdi></p>"
                for column in detail_columns if row[column]
            )
            tables = "".join(
                _render_weekly_unit_table(*table, f"{anchor}-table-{number}")
                for number, table in enumerate(unit_tables[index - 1], start=1)
            )
            sections.append(
                f'<section class="module" id="{anchor}" aria-labelledby="{anchor}-heading">'
                f'<h2 id="{anchor}-heading">{key}</h2>{notes}{tables}</section>'
            )
        cells = []
        for column in visible_columns[1:]:
            value = row[column]
            cell_class = cell_classes.get(columns[column])
            class_attr = f' class="{cell_class}"' if cell_class is not None else ""
            cells.append(
                "<td></td>" if value is None else f"<td{class_attr}><bdi>{escape(str(value))}</bdi></td>"
            )
        body.append(f'          <tr><th scope="row">{receipt}</th>{"".join(cells)}</tr>')
    body_rows = "\n".join(body)
    details = "" if not sections else f'\n    <div class="details">{"".join(sections)}</div>'
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>LotBound | {escape(title)}</title>
  <link rel="icon" href="data:,">
  <style>{_CSS}
    .weekly-table {{ overflow-x: auto; }}
    .weekly-table table {{ min-width: 38rem; table-layout: auto; }}
    .weekly-table thead th {{ overflow-wrap: normal; }}
    .weekly-table td {{ white-space: normal; overflow-wrap: anywhere; }}{signoff_styles}
  </style>
</head>
<body>
  <main>
    <header>LotBound</header>
    <div class="intro">
      <h1>{escape(title)}</h1>
      <p><strong>{escape(conclusion)}</strong></p>
      <dl class="decision-results">
{fields}
      </dl>
    </div>
    <div class="weekly-table" role="region" aria-labelledby="receipt-table-caption" tabindex="0">
      <table>
        <caption class="sr-only" id="receipt-table-caption">{escape(caption)}</caption>
        <thead>
          <tr>{headings}</tr>
        </thead>
        <tbody>
{body_rows}
        </tbody>
      </table>
    </div>{details}
  </main>
</body>
</html>
"""


def _render_weekly_unit_table(
    title: str, columns: Sequence[str], rows: Sequence[Sequence[object]], anchor: str,
) -> str:
    headings = "".join(f'<th scope="col">{escape(column)}</th>' for column in columns)
    body = "".join(
        "<tr>" + "".join(
            "<td></td>" if value is None else f"<td><bdi>{escape(str(value))}</bdi></td>"
            for value in row
        ) + "</tr>"
        for row in rows
    )
    return (
        f'<h3 id="{anchor}">{escape(title)}</h3>'
        f'<div class="weekly-table" role="region" aria-labelledby="{anchor}" tabindex="0">'
        f'<table aria-labelledby="{anchor}"><thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table></div>'
    )
