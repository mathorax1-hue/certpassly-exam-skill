# PDF cache and LFS measure: workflow patch draft (P17)

Status: DRAFT only. This file is a patch draft under docs/. It is
never applied by Musi. Exam applies any .github change. Musi never
edits .github.

## What this patch does

The runner downloads the exam source PDFs from Git LFS on every run.
The PDFs are large and they rarely change. This patch caches them on
the runner so a run reuses the PDFs it already has and only downloads
a PDF when its content actually changed.

The measure side is scripts/measure_lfs.py. It reads a run's LFS
manifest or LFS log and reports total LFS bytes, per-file bytes, and
the blob oids. Run it before and after the cache change to show the
bytes saved per run.

## The cache key: blob oid

The cache key is built from the LFS blob oids of the PDFs in the run.
A blob oid is the sha256 hash of the file content, in the form
sha256:<hex>. Git LFS stores one oid per file version, so:

- The same oid always means the same bytes. A cache hit is safe:
  the cached PDF is byte-identical to the one the run needs.
- A changed PDF gets a new oid, so the cache key changes and the
  runner downloads the new file instead of reusing the old one.
- The oid is stable across runners and across runs. It does not
  depend on a timestamp, a run number, or a branch name, so two runs
  that need the same PDF share one cache entry.

The key must never be a plain date or a run id. A date key would
reuse a stale PDF after the vendor replaced it, and a run id key
would never hit at all. The blob oid is the only key that is both
stable and content-correct.

In practice the step hashes the LFS manifest, which lists one blob
oid per PDF. Any PDF change changes its oid, which changes the
manifest, which changes the key. That is the whole mechanism: the
key changes exactly when a PDF changes, and never otherwise.

## Draft patch

Apply this to the workflow file that runs the build (Exam applies
it; the file name below is the current build workflow name and Exam
checks it still matches before applying):

```yaml
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          lfs: false
      - name: Restore cached LFS PDFs
        uses: actions/cache@v4
        id: lfs-cache
        with:
          path: exams
          key: lfs-pdfs-${{ hashFiles('**/lfs-manifest.json') }}
          restore-keys: |
            lfs-pdfs-
      - name: Fetch LFS PDFs only on a cache miss
        if: steps.lfs-cache.outputs.cache-hit != 'true'
        run: git lfs pull
      - name: Measure LFS bytes for this run
        run: |
          python scripts/measure_lfs.py \
            --run-dir runs/${{ github.run_id }} \
            --out runs/${{ github.run_id }}/lfs-report.json
```

Notes on the draft:

- `lfs: false` on checkout stops the automatic full LFS download,
  so the cache step controls when PDFs are fetched.
- `path: exams` caches the directory that holds the LFS PDFs. Exam
  adjusts the path if the PDFs live elsewhere in the run.
- The key hashes the LFS manifest, which holds the blob oid of
  every PDF. A new oid means a new key and a fresh download.
- `restore-keys: lfs-pdfs-` is a fallback only. It lets a run reuse
  the newest cache when the exact key misses, and `git lfs pull`
  then fetches just the changed files. It never serves a stale PDF
  as current: LFS checks the oid of every file it restores.
- The measure step runs on every run, hit or miss, so the saved
  bytes are visible in the run report.

## What Exam checks before applying

- The workflow file name and the job name still match.
- The cached path covers every LFS PDF the run needs and nothing
  else that must stay fresh.
- The manifest file the key hashes actually lists the blob oids.
  If the manifest is missing, the key must be built from the oids
  another way, never from a date.
- The first run after applying still downloads every PDF once and
  the build output is identical to the run before the patch.

## What this patch does not do

- It does not change any exam content, key, or gate.
- It does not publish anything and it does not touch the site.
- It does not cache exam PDFs anywhere public. The cache lives on
  the runner only.
```

## Tests for the patch draft

tests/test_measure_lfs.py checks that this file exists under docs/
and that it explains the cache key (blob oid). If this file moves
or the explanation is removed, that test fails and the patch must
be fixed here, in docs/, not in .github.
