"""Dependency-free, offline result report; CSV files remain the numerical source."""

import csv
from html import escape
from pathlib import Path


def report(directory):
    directory = Path(directory)
    sections = []
    for name in (
        "summary",
        "paired_gains",
        "curves",
        "adaptation",
        "model_comparisons",
        "switch_windows",
    ):
        path = directory / f"{name}.csv"
        if not path.exists() or not path.stat().st_size:
            continue
        with path.open() as handle:
            reader = csv.DictReader(handle)
            rows, fields = list(reader), reader.fieldnames or []
        head = "".join(f"<th>{escape(k)}</th>" for k in fields)
        body = "".join(
            "<tr>"
            + "".join(f"<td>{escape(str(r.get(k, '')))}</td>" for k in fields)
            + "</tr>"
            for r in rows
        )
        sections.append(
            f'<h2>{name}</h2><div class="scroll"><table><tr>{head}</tr>{body}</table></div>'
        )
    # Plot the primary mean rewards, preserving actual units and missing values.
    path = directory / "summary.csv"
    bars = []
    if path.exists():
        with path.open() as handle:
            for row in csv.DictReader(handle):
                if row.get("mean_return"):
                    bars.append(
                        (
                            f"{row.get('game')} / {row.get('model')} / {row.get('opponent')} / {row.get('condition')}",
                            float(row["mean_return"]),
                        )
                    )
    plots = []
    for game in ("leduc", "liars_dice"):
        data = [
            (label, value) for label, value in bars if label.startswith(game + " /")
        ]
        if not data:
            continue
        scale = max(abs(v) for _, v in data) or 1
        elements = []
        for i, (label, value) in enumerate(data):
            y = 28 * i + 12
            x, width = 600 + min(0, value / scale * 180), abs(value / scale * 180)
            elements.append(
                f'<text x="5" y="{y + 13}">{escape(label)}</text><rect x="{x}" y="{y}" width="{width}" height="18" fill="{("#167d8d" if value >= 0 else "#b54848")}"/><text x="790" y="{y + 13}">{value:.3f}</text>'
            )
        plots.append(
            f'<h2>{game}: mean return</h2><p>Exploratory means; see CSV for confidence intervals. Units: {"net chips" if game == "leduc" else "±1 game reward"}.</p><svg viewBox="0 0 870 {len(data) * 28 + 20}" role="img" aria-label="Mean return bars"><path d="M600 0V{len(data) * 28 + 20}" stroke="#aaa"/>'
            + "".join(elements)
            + "</svg>"
        )
    html = """<!doctype html><meta charset="utf-8"><title>Gamebench results</title>
<style>body{font:14px system-ui;max-width:1250px;margin:40px auto;padding:0 24px;color:#192b35}svg{width:100%;font:11px system-ui}table{border-collapse:collapse;font-size:12px}td,th{padding:8px;border:1px solid #ddd;white-space:nowrap}.scroll{overflow:auto}th{background:#edf4f5}</style>
<h1>Gamebench results</h1><p>Local program runs are pipeline checks, not evidence about LLM ability. Incomplete mirrored sequences are excluded from primary estimates. Three independent sequences are a pilot, not a reliable model ranking.</p>""" + "".join(
        plots + sections
    )
    (directory / "report.html").write_text(html)
    return directory / "report.html"
