# Licensing

Not legal advice. This page records the reasoning behind the project's choices so they
can be checked and corrected.

## The two licences

- **Code** (`src/`, `tests/`, `.github/`): AGPL-3.0-or-later (`LICENSE`).
- **Data** (`data/`, `eval/`): CC BY-SA 4.0 (`LICENSE-DATA`). AGPL is a
  software licence whose key clause (network use of modified programs) has no meaning for
  data; CC BY-SA is the share-alike equivalent for content.

## Upstream material

| Material | Status | How it is stored |
|---|---|---|
| Susa-navet records | CC0 1.0 (Skolverkets källicens) | as is, attributed in `sources` |
| Skolverket syllabi (ämnesplaner, kursplaner) | regulations (SKOLFS): no copyright, URL 9 § 1 | verbatim |
| Syllabi of state universities (`responsible_body: statlig`) | decisions of a public authority: no copyright, URL 9 § 2 | verbatim (`syllabus_text_policy: verbatim`) |
| Syllabi of other institutions (Chalmers, Jönköping University, Stockholm School of Economics, ...) | ordinary copyright may apply | structured facts and short quotes; long prose sections are not stored (`facts-only`) |
| Institutions outside Sweden | depends on national law | decide per country before adding |

Learning outcomes are stored for `facts-only` institutions too, because they are short
statements the record is useless without. Revisit this if an institution objects.

## Exams

Old exams are **not** stored in this repository by default:

- **National tests** (nationella prov) are confidential for years while Skolverket reuses
  them; schools may not use them for practice or move them to digital tools; released tests
  can contain third-party copyrighted material.
- **University exams** are public records (allmänna handlingar) that anyone can request,
  but that does not grant a right to republish them, and their copyright status is
  unsettled.

What the project does instead:

1. **Link** to departments' own public exam archives.
2. **Exam profiles**: facts about an exam (topics and their weights, question types,
   points, time, allowed aids), which are not someone's expression.
3. **Bring your own**: consumers (such as the LearnHarness plugin) import a learner's own
   exam PDFs locally; nothing is redistributed.
4. **Explicit licence only**: an exam enters `data/` only with a licence from its author
   (for example CC BY), recorded in the file.
