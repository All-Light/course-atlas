# Data model

All data is YAML under `data/`, validated by the JSON Schemas in `schema/`
(`atlas validate`). Files are written with a stable key order and only when their content
changes, so every refresh is a small, reviewable diff.

## Layout

```
data/<country>/
  _national/<authority>/          national curricula (Sweden: Skolverket)
    subjects/<code>.yaml            school-subject.schema.json
    courses/<code>.yaml             school-course.schema.json
  <institution>/
    institution.yaml                institution.schema.json
    courses/<CODE>/
      course.yaml                   course.schema.json   (catalogue facts)
      syllabus/<term>[.vN].<lang>.yaml   syllabus.schema.json (one version, one language)
    programs/<CODE>/program.yaml    program.schema.json  (programmes and course packages)
      curriculum/<type>-<id>.yaml   curriculum.schema.json (programme documents)
      curriculum/<date>.yaml        curriculum.schema.json (package snapshots)
```

- **Country**: ISO 3166-1 alpha-2, lower case (`se`).
- **Institution id**: the Susa-navet provider id suffix for Swedish universities
  (`p.uoh.uu` → `uu`).
- **Course and programme codes**: the institution's own codes, upper case (`1MA013`,
  `TKT2Y`).
- **Terms**: `YYYY-VT` (spring) or `YYYY-HT` (autumn).

## Versioning

A syllabus applies from a term until a newer one replaces it. Each version is its own
file named after the term it applies from; a second version decided for the same term
gets `.v2`. Versions are never overwritten or deleted, because a student who started under
an older syllabus is examined against that one. `course.yaml` lists the versions on file
under `syllabi`, newest first.

## Publisher listings

For adapters with stable version identifiers, `course.yaml` also carries the latest
successful listing in `published_syllabi`. An empty list means the publisher lists no
versions. A missing field means no inventory is known. Listing failures preserve the
previous inventory. Removing a link never removes an archived file or its `syllabi` term.

```yaml
discontinued: false
discontinued_observed_on: '2026-12-11'
published_syllabi:
- id: 0fd19c0a-1c81-11f1-84d1-4c27b6f345b5
  valid_from: 2026-HT
  variant: 2
  languages:
    sv: {status: fetched, available: true}
    en: {status: failed, reason: 'HTTPStatusError: 503 Service Unavailable'}
- id: '52334'
  valid_from: 2026-HT
  variant: 1
  languages:
    sv: {status: fetched, available: true}
    en: {status: not_fetched}
syllabi:
- 2026-HT
```

The example shows a partial refresh. Treat each publisher ID as an opaque string. UU
uses decimal strings and UUIDs. The ID matches the extracted file's `source.id`.
Variant 1 uses the original filename, and variant 2 uses `2026-HT.v2.sv.yaml` in Swedish.
A listing without a parseable term uses `undated`.

Each language is tracked separately. A `fetched` file can still need extraction review.
For a header-only translation (`untranslated`), `available` is false even though the file
was fetched. Availability is unknown until a file exists. A `failed` attempt retains its
reason for retry. A language skipped by a filter or absent from the offline cache stays
`not_fetched` unless an earlier failure is known. An existing file remains fetched if
revalidation fails.

`discontinued` is optional. Its absence means unknown. The observation date records the
first snapshot showing the current value, not the effective date of discontinuation.
UU supplies the flag in the course listing, including when there are no syllabus links.
A syllabus can supply it when no course observation exists.

## UU programme curricula and packages

Run `uv run atlas curricula` for the whole UU catalogue, or add `--offline` to
replay HTTP snapshots. The weekly refresh uses the same command. It follows the
bare programme code and the catalogue specialisation URL, then follows the
revision indices in each document. The extraction uses rules only.

Each document belongs to a catalogue `code`. Its `source` gives the official
URL, content hash, document type and opaque publisher ID. The optional
`english_source` records the corresponding English page. Text and titles use
language keys and retain UU's wording with HTML converted to Markdown.

- `studieplan` gives the study plan. Its optional `track` has the publisher's
  code and name. UU still lists discontinued tracks. Their last published
  revision is retained with `track.discontinued` when supplied. An outline
  without a track can describe a shared pool.
- `utbildningsplan` gives the programme syllabus and curriculum prose. Its
  revision sequence is independent of the study plans. Keep the two selectors
  separate. Prefer the study plan for the course list when both are present.
- `catalogue` holds the official programme overview when there is no versioned
  document. Its ID is the programme code. No effective term is inferred.

For each document type and track, refresh keeps the latest effective term up
to the refresh term and all future terms, including every same-term variant.
Earlier saved files stay on disk. For a requested start term, select the greatest
`valid_from` at or before it using `atlas.terms.sort_key` (spring precedes autumn),
then the highest `variant`. Keep other variants selectable. Use the current term
by default. The refresh uses calendar half-years for discovery. A decision date
(`decided_on`) is separate from the effective term.

`status: course_list_not_available` means that this document has curriculum
`text` and no structured membership. Link to the official source. A structured
study plan stores ordered `groups` with semester, period, track, heading and
choice requirement where supplied. Within each group, `entries` retain the
one-based order, code, title, credits and system (including weeks), optional
period allocations and membership status. Entries may repeat across groups.
For a split Selma course, `allocated` is the part taken in this group and
`credits.value` is the full course total. Ladok can supply an array of
`allocations` with a period and value per item. These use the course unit.
Ladok choices need explicit wording to classify them. Only an affirmative
Selma marker on a plan using markers establishes compulsory status. An unmarked
course remains `unspecified` absent an explicit statement. Codes in text alone
never create entries. Each entry's `location` identifies its source JSON path
(zero-based) or package card link (one-based).

Packages have a flat `entries` list per UTC snapshot date. The date comes from
the Swedish fetch, so offline replay preserves the date. Weekly snapshots are
retained even when membership is unchanged. Repeating the same day updates that
date's file.

A resolved member has `kind: course` or `kind: package` and a stable `ref`.
Missing courses enter the ordinary catalogue from UU's course pages with
`sources.uu` provenance. The bilingual syllabus backfill populates their version
inventories. Entries without a matching local record retain `unresolved: true`
and have no reference. The refresh reports entry counts before and after import,
counting repeated occurrences, and counts imported courses once per code.

## Stable references for consumers

```
se/uu/1MA013                     the course
se/uu/1MA013@2025-HT             the syllabus version applying from autumn 2025
se/uu/1MA013@2025-HT#LO3         its third learning outcome
se/skolverket/MATE1C00X          a national school course (Gy25 level)
```

## What belongs here, and what does not

| In the repository | Linked, not stored |
|---|---|
| syllabus content: outcomes, content, examination modules, prerequisites, grading | dates, places, schedules, teachers, rooms |
| catalogue facts: titles, credits, level, eligibility, official URL | admission statistics, fees, application rounds |
| which terms an offering was seen in (`offerings.first_seen/last_seen`) | per-term offering details |
| national school syllabi and grading criteria | national tests (see licensing.md) |

Fast-changing logistics go stale; syllabi are replaced, not edited. Keeping only the
latter is what makes the data maintainable.

## Extraction status

Every syllabus record carries `extraction.status`:

| status | meaning | how a consumer should treat it |
|---|---|---|
| `accepted` | every field passed checks with a high score | use as fact |
| `provisional` | no check failed, but at least one field has a moderate score or is absent from the source | use, and cite the source URL |
| `needs_review` | at least one field failed a check or could not be settled; failing values are withheld (`null`) | use the accepted fields; fall back to `sections` text and the source URL for the rest |
| `untranslated` | a translation that carries only the header (title, credits, grading, maybe entry requirements); the institution has not translated the body. Missing fields are `absent`, not errors | use the source-language version of the same term (Swedish for Swedish institutions) |
| `reviewed` | a person checked the record | use as fact |

`extraction.fields.<field>` gives the method (`rule`, `llm:<tier>:<model>`, `human`),
score and decision per field, so a consumer can apply a stricter policy than the status.

## Prerequisites

`prerequisites.requirements` is an OR of ANDs of ORs:

```yaml
requirements:
  alternatives:                 # one alternative suffices
    - all_of:                   # every group is required
        - any_of:               # one of these suffices
            - {kind: course, title: Grundläggande algebra, code: 1MA348, concurrent_ok: true}
            - {kind: course, title: Algebra och geometri, unresolved: true}
        - any_of:
            - {kind: school_course, name: Matematik 4, code: MATMAT04}
  equivalent_ok: true           # "eller motsvarande"
```

Leaf kinds: `course`, `school_course`, `credits` (`min`, `field`), `degree`, `program`,
`basic_eligibility`, `area_eligibility`, `language`, `other`. `unresolved: true` means the
text names a course the catalogue does not know (often a discontinued one); `candidates`
lists codes when a title is ambiguous.

## Consumers

`atlas build` writes `dist/atlas.sqlite` (tables `institutions`, `courses`, `syllabi`,
`outcomes`, `school_syllabi` and an FTS5 `search` index) plus `dist/atlas.json` with its
sha256. Publish both as a release asset; consumers such as the LearnHarness plugin
download the snapshot instead of cloning the repository.


The snapshot also contains `curricula` (one full JSON record per document or
snapshot), `curriculum_groups` and `curriculum_entries`. Join the latter tables
to `curricula.id` on `curriculum`. Group positions start at 1. Package entries
use group position 0 and need no group row. Join a resolved member to
`courses` by institution and code. SQLite row IDs are local to the build.
