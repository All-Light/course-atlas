# Contributing

## Setup

```bash
uv sync                 # Python 3.12+
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run atlas validate
uv run atlas eval
```

## Kinds of contribution

- **Corrections to data.** Edit the YAML, set `extraction.status: reviewed`, and set the
  corrected field's `method` to `human`. Say in the pull request what source you checked.
  Reviewed corrections also train the router (see docs/extraction.md).
- **Rules.** Most review reasons repeat. A rule that settles a recurring phrasing is worth
  more than a model call. Add a unit test and, where useful, a gold record.
- **Sources** (a national curriculum API, another catalogue): see docs/adding-a-source.md.
- **Adapters** (an institution's syllabus pages): see docs/adding-an-institution.md.

## Rules for data

- Official sources only: national agencies, institutions' own published syllabi and
  catalogues. No study guides, opinions or third-party summaries.
- Every record must trace to a source (`source.url` and `sha256`, or `sources`).
- Never delete a syllabus version; add a new one.
- Keep logistics (dates, places, teachers, admission numbers) out; link to them.
- No exams without an explicit licence from their author (docs/licensing.md).
- Run `atlas validate` before opening a pull request; CI runs it too.

## Automated refreshes

A scheduled workflow syncs Susa-navet and Skolverket weekly, re-extracts changed syllabi,
and opens a pull request with the diff. Review it like any other: the diff is the
changelog of what institutions changed.
