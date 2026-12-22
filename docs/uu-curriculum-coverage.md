# UU curriculum coverage, 2026-12-22

The HT 2026 refresh checked every UU programme and package in the catalogue.
A programme counts as structured when at least one of its selected study plans
has course rows. The remaining programmes retain the publisher's curriculum
text and a link to the source.

| Catalogue kind | Structured | Prose only | Failed | Total |
|---|---:|---:|---:|---:|
| Programme | 118 | 81 | 0 | 199 |
| Package | 70 | 0 | 0 | 70 |

The 563 curriculum files contain 264 study plans, 224 programme syllabi,
five unversioned programme overviews and 70 dated package snapshots. Of the
versioned documents, 45 start in 2027. The selection includes the latest
effective term per track, even for discontinued tracks still listed by UU,
plus upcoming terms and all amendments for those terms. It covers 95 distinct
programme and specialisation pairs in addition to plans without a track.

## Membership and imports

| Rows | Before import | After import |
|---|---:|---:|
| Resolved | 4,201 | 6,020 |
| Unresolved | 1,825 | 6 |
| Total | 6,026 | 6,026 |

Counts include repeated appearances in different semesters, periods, tracks
and revisions. There are 5,807 programme entries in 2,090 groups and 219 flat
package entries. Three programme rows point to package TS002.

The 861 distinct missing codes yielded 856 new course records. Every imported
course has Swedish and English catalogue titles and a publisher inventory.
Of these courses, 116 carry UU's discontinued flag. Seven catalogue pages
supplied a course description.

The existing rules pipeline fetched both languages of all 3,018 listed
syllabus revisions. It classified 975 files as accepted, 1,128 as provisional,
2,527 as needing review and 1,406 as untranslated English headers.

## Unresolved codes

UU returned a course-not-found page in both languages for these codes.
They remain in the study plans with their original titles and credits and
an explicit unresolved flag.

| Programme | Member | Occurrences |
|---|---|---:|
| MLA2Y | [3PA025](https://www.uu.se/utbildning/kurs?query=3PA025) | 1 |
| MLA2Y | [3PA200](https://www.uu.se/utbildning/kurs?query=3PA200) | 1 |
| MLG2Y | [3LG570](https://www.uu.se/utbildning/kurs?query=3LG570) | 1 |
| MLG2Y | [3LG577](https://www.uu.se/utbildning/kurs?query=3LG577) | 2 |
| TTF2Y | [1MA351](https://www.uu.se/utbildning/kurs?query=1MA351) | 1 |

Run `uv run atlas curricula` for a new report. The initial resolution count
depends on the catalogue present at the start of the run. The figures above
compare against the Stage A catalogue at `b95efffeb`.
