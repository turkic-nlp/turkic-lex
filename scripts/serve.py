"""A local SPARQL endpoint with a query editor in the browser, on top of a store built by scripts/load.py.

    python3 scripts/serve.py                     # http://localhost:7878  (store: ./tlx-store)
    python3 scripts/serve.py --store tlx-store --port 8080

The page uses the YASGUI editor (loaded from cdn.jsdelivr.net) and lists the example queries from queries/.
The endpoint itself is at /sparql (GET ?query=... or POST, SPARQL 1.1 protocol) and answers only on this machine.
Queries see the union of all loaded named graphs; use GRAPH <https://w3id.org/turkiclex/graph/open> { ... } to
restrict a query to one tier.
"""
import argparse
import glob
import html
import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>TurkicLex SPARQL</title>
<link href="https://cdn.jsdelivr.net/npm/@zazuko/yasgui@4/build/yasgui.min.css" rel="stylesheet">
<script src="https://cdn.jsdelivr.net/npm/@zazuko/yasgui@4/build/yasgui.min.js"></script>
<style>body{{font-family:system-ui,sans-serif;margin:0 1.5em}} header{{display:flex;gap:1em;align-items:center}}
select{{font-size:14px;padding:3px}} .note{{color:#555;font-size:13px}}</style></head>
<body><header><h2>TurkicLex SPARQL</h2>
<label>Example: <select id="ex"><option value="">choose a query…</option>{options}</select></label>
<span class="note">{count} quads loaded · endpoint <code>/sparql</code></span></header>
<div id="yasgui"></div>
<script>
const EX = {examples};
const yasgui = new Yasgui(document.getElementById("yasgui"), {{
  requestConfig: {{ endpoint: "/sparql", method: "POST" }}, copyEndpointOnNewTab: false }});
document.getElementById("ex").addEventListener("change", e => {{
  if (e.target.value) {{ const t = yasgui.getTab(); t.setQuery(EX[e.target.value]); t.query(); }} }});
</script></body></html>"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", default=os.path.join(HERE, "tlx-store"))
    ap.add_argument("--port", type=int, default=7878)
    ap.add_argument("--queries", default=os.path.join(HERE, "queries"))
    a = ap.parse_args(argv)
    try:
        import pyoxigraph as ox
    except ImportError:
        sys.exit("pyoxigraph is missing: pip install -r requirements.txt")
    if not os.path.isdir(a.store):
        sys.exit("no store at {}: run scripts/load.py first (e.g. python3 scripts/load.py --sample)".format(a.store))
    store = ox.Store.read_only(a.store) if hasattr(ox.Store, "read_only") else ox.Store(a.store)
    examples = {}
    for p in sorted(glob.glob(os.path.join(a.queries, "*.rq"))):
        examples[os.path.basename(p)[:-3]] = open(p, encoding="utf-8").read()
    page = PAGE.format(options="".join('<option value="{0}">{0}</option>'.format(html.escape(k)) for k in examples),
                       examples=json.dumps(examples).replace("</", "<\\/"), count="{:,}".format(len(store)))

    class Handler(BaseHTTPRequestHandler):
        def send(self, code, body, ctype):
            body = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def answer(self, query):
            if not query:
                return self.send(400, "missing query", "text/plain; charset=utf-8")
            try:
                r = store.query(query, use_default_graph_as_union=True)
                if isinstance(r, (ox.QuerySolutions, ox.QueryBoolean)):
                    return self.send(200, r.serialize(format=ox.QueryResultsFormat.JSON),
                                     "application/sparql-results+json")
                return self.send(200, r.serialize(format=ox.RdfFormat.TURTLE), "text/turtle; charset=utf-8")
            except Exception as e:                 # a bad query: tell the editor what went wrong
                return self.send(400, str(e), "text/plain; charset=utf-8")

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            if u.path in ("/", "/index.html"):
                return self.send(200, page, "text/html; charset=utf-8")
            if u.path == "/sparql":
                return self.answer(urllib.parse.parse_qs(u.query).get("query", [""])[0])
            self.send(404, "not found", "text/plain")

        def do_POST(self):
            if urllib.parse.urlparse(self.path).path != "/sparql":
                return self.send(404, "not found", "text/plain")
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8")
            if (self.headers.get("Content-Type") or "").startswith("application/sparql-query"):
                return self.answer(body)
            return self.answer(urllib.parse.parse_qs(body).get("query", [""])[0])

        def log_message(self, fmt, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print("TurkicLex SPARQL: http://localhost:{}  ({:,} quads; Ctrl+C to stop)".format(a.port, len(store)))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
