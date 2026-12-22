# Sources

Only official sources: national agencies and the institutions themselves. Each upstream
is a registered source (`atlas sources` lists them; `src/atlas/sources/`), grouped by
publisher, one module per API. Syllabus pages of individual institutions are read by
adapters instead (`src/atlas/adapters/`). To add either, see
[adding-a-source.md](adding-a-source.md) and
[adding-an-institution.md](adding-an-institution.md).

| Source | Command | Writes |
|---|---|---|
| Susa-navet | `atlas sync susa-navet` (alias `susa`) | `se/<inst>/institution.yaml`, `courses/*/course.yaml`, `programs/*/program.yaml` |
| Skolverket Syllabus API | `atlas sync skolverket-syllabus` (alias `skolverket`) | `se/_national/skolverket/subjects/*.yaml`, `courses/*.yaml` |

## Susa-navet (Skolverket): the higher-education catalogue

- API: `https://api.skolverket.se/susa-navet/emil3`, documented at
  <https://api.skolverket.se/susa-navet/swagger-ui/index.html> (EMIL 3, API 3.0.4).
- Licence: Skolverkets källicens, CC0 1.0.
- Coverage checked 2026-12-09: 51 higher-education providers, about 64,500 education
  records (one per offering), current and upcoming terms only (VT2026 to VT2028).

What it gives per course or programme: code, Swedish/English title, credits, cycle,
subject codes, eligibility (prose), a short description (often empty for KTH, SU,
Chalmers, SLU, MDU and others), and per offering: term, language, whether it is only
open within a programme, and the official URL.

What it does not give: learning outcomes, content, examination, reading lists, which
courses a programme contains, older syllabus versions.

How this project uses it:

1. **Index**: every course code per institution, so the syllabus coverage gap is known.
2. **Fetch list**: the offering URL tells the adapter where the syllabus lives.
3. **Change feed**: `updatedSince` returns only changed records (`atlas sync susa --since`).

Quirks:

- No lookup by course code: ids are per offering, `i.uoh.<inst>.<code>.<application
  code>.<term>`; records are merged per code.
- `/educationInfos` ignores `providerId`, so a sync pages through all higher-education
  records (33 requests of 2,000, about 136 MB, cached for six hours). `/educationEvents`
  does filter by provider.
- Levels include `grundavancerad` (integrated first and second cycle) and `förutbildning`
  (preparatory year), mapped to `first-second` and `preparatory`.

## Skolverket Syllabus API: national school syllabi

- API: `https://api.skolverket.se/syllabus/v1`, documented at
  <https://api.skolverket.se/syllabus/swagger-ui/index.html>.
- Covers grundskolan (Lgr22 subjects with central content per stage and grading
  criteria), gymnasieskolan (Gy11 courses such as `MATMAT01c`, Gy25 subject levels such as
  `MATE1C00X` with grading criteria on the subject `MATE`), and adult and special schools.
- The texts are regulations (SKOLFS), so they are stored verbatim. Confirm that
  Skolverket's open-data terms (the same källicens) also apply to this API before relying
  on that for anything beyond the regulation texts themselves.
- Gy11 courses stay valid for students who started before autumn 2025 (for example
  Matematik 1c ends 2030-06-30); both generations are kept.

## Institution adapters: the syllabi

There is no national API for syllabus content: Ladok has no public API, and KTH's Kopps
API is going away as KTH moves planning into Ladok. Each institution therefore gets an
adapter (`src/atlas/adapters/`).

| Adapter | Institutions | How |
|---|---|---|
| `uu` | Uppsala University | course page lists every version since 2007 with its term; each syllabus page embeds the sections as JSON (`structured`) |
| `generic-html` | everyone else, until someone writes an adapter | fetches the Susa-navet URL, segments by headings (`headings`/`flat`); current version only |

Run `uv run atlas syllabi uu --backfill` to check every UU course page and fetch only
missing language files, including historical terms and same-term amendments. Use
`--offline` to replay the snapshots without network access. The weekly refresh also
runs this pass independently of Susa-navet edits. Existing syllabus files skip HTTP
entirely in this pass. The usual `--latest-only` and language filters limit extraction
while preserving the full [publisher inventory](data-model.md#publisher-listings).

See [adding-an-institution.md](adding-an-institution.md).

## Politeness

One request per second per host, retries with back-off on 429/5xx, a project user agent
(no personal contact details; set your own in `atlas.toml` if you run at scale), and
snapshots cached under `.cache/http` so re-runs and offline extraction do not refetch.
Published syllabus versions do not change, so they are revalidated weekly at most.
