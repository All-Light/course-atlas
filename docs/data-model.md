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
