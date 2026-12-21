# agatha-scan graphs of its fixture repositories

`graph-python.json` and `graph-typescript.json` are the output of
`agatha-scan graph` on the indexes of `scanner/tests/fixtures/python/repo` and
`scanner/tests/fixtures/typescript/repo`, each committed alone in a fresh git
repository. `test_baseline.py` checks their files and edges against the
scanner's golden files (`scanner/tests/golden/graph-*.txt`), so they are
rewritten only when those change:

```
cp -R scanner/tests/fixtures/python/repo /tmp/fx && cd /tmp/fx
git init -q -b main && git add -A && git commit -qm fixture
agatha-scan index --repo . --commit "$(git rev-parse HEAD)" --out /tmp/ix
agatha-scan graph --index /tmp/ix > graph-python.json
```

`graph-domains.json` is the same for `scanner/tests/fixtures/domains/repo`, a
modular monolith (decision 0187). The scanner has no golden file for it; the
real-scanner test of `test_baseline.py` checks the summary of a fresh index
against it where the scanner and its indexers are installed:

```
AGATHA_SCAN=scanner/target/debug/agatha-scan AGATHA_SCAN_CACHE=~/.cache/agatha-scan \
  uv run pytest node/tests/test_baseline.py -k real_scanner
```

`graph-django.json` is the same for `scanner/tests/fixtures/django/repo`, the
Django project package of the amendment to decision 0187.
