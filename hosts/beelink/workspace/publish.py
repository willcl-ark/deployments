"""Render public benchmark results. Keep logs, source paths and binaries private."""
import csv
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile

WORK = Path("/srv/bench")
SITE = Path("/srv/bench-public")


def publish(work=WORK, site=SITE):
    with (work / "profiles.tsv").open(newline="") as source:
        profile = next(csv.DictReader(source, delimiter="\t"))
    dbcache = int(profile["dbcache"])
    threads = int(profile["par"])
    height = int(profile["stop_height"])

    results = work / "results.tsv"
    rows = []
    if results.exists():
        with results.open(newline="") as source:
            rows = list(csv.DictReader(source, delimiter="\t"))

    columns = [
        ("run_id", "Run (UTC)"), ("profile", "Profile"),
        ("height", "Height"), ("connect_s", "Connect (s)"),
        ("wall_s", "Wall (s)"), ("max_anon_GiB", "Peak anon (GiB)"),
        ("cs_read_GB", "Chainstate reads (GB)"),
        ("cs_write_GB", "Chainstate writes (GB)"),
        ("flush_s", "Flush time (s)"),
    ]
    table = ["<table><thead><tr>"]
    table.extend(f'<th scope="col">{title}</th>' for _, title in columns)
    table.append("</tr></thead><tbody>")
    for row in reversed(rows):
        table.append("<tr>")
        table.extend(f"<td>{escape(row[key])}</td>" for key, _ in columns)
        table.append("</tr>")
    table.append("</tbody></table>")

    notes = work / "commentary.md"
    body = "".join(table) if rows else "<p>No completed runs yet.</p>"
    if notes.is_file():
        body += "<h2>Analysis</h2><pre>" + escape(notes.read_text()) + "</pre>"

    page = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Beelink Bitcoin Core benchmarks</title>
<style>
body{font:1rem system-ui;margin:2rem;color:#18232c;background:#fafafa}
section{overflow-x:auto}table{border-collapse:collapse;font-variant-numeric:tabular-nums}
td,th{padding:.55rem .8rem;text-align:right;border-bottom:1px solid #ddd}
td:first-child,th:first-child{text-align:left}pre{white-space:pre-wrap;font:inherit}
</style><header><h1>Beelink Bitcoin Core benchmarks</h1>"""
    page += f"<p>Current profile: {dbcache:,} MiB database cache</p></header><main><section>"
    footer = (
        f"<footer>Full-run options: <code>-dbcache={dbcache} -par={threads} "
        f"-stopatheight={height}</code></footer>"
    )
    with NamedTemporaryFile("w", dir=site, delete=False) as out:
        out.write(page + body + "</section></main>" + footer + "</html>\n")
        temp = Path(out.name)
    temp.chmod(0o644)
    temp.replace(site / "index.html")


if __name__ == "__main__":
    publish()
