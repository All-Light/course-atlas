# Adding an institution

Every Swedish university already has a catalogue (`atlas sync susa`) and falls back to the
`generic-html` adapter. A dedicated adapter is worth writing when the generic one leaves
many records in `needs_review`, or to get older syllabus versions.

1. **Look at the source.** Open a course page from `urls` in a `course.yaml`. Find:
   where all syllabus versions are listed, and whether the syllabus page has structured
   data (embedded JSON, a JSON endpoint, a PDF generated from Ladok, clean headings).
   Prefer structured data: it makes the document `structured`, which the router trusts
   most. Check `robots.txt`.

2. **Write `src/atlas/adapters/<id>.py`** implementing the `Adapter` protocol in
   `adapters/base.py`:
   - set `version_languages` to the languages addressable by stable source ID and term
     (for example `("sv", "en")`), or `()` for current-page-only adapters. Versioned
     adapters must return one reference per ID and language, including amendments.
   - `list_versions(client, course, langs)` → `SyllabusRef`s with `valid_from` (use
     `terms.parse_term` on the listing label), `variant`, `source_id`, `url`;
   - `fetch(client, ref)` → `RawSyllabus` (use `client.get`, which caches and throttles);
   - `to_document(raw)` → `Document` with canonical section keys (see
     `extract/sections.CANONICAL`) and labelled `meta` (`credits`, `grading`, `valid_from`,
     `decided_by`, `decided_on`, `level`, `main_fields`). Fall back to
     `GenericHtmlAdapter().to_document(raw)` if the page layout changes.
   - set `course_code_re` to the institution's course-code pattern so prerequisites can
     resolve codes.

3. **Register it** in `ADAPTERS` and `INSTITUTION_ADAPTERS` in `adapters/__init__.py`
   (the second makes a fresh catalogue sync pick it), and set `adapter: <id>` in
   `data/se/<id>/institution.yaml`.

4. **Add fixtures and gold records.** Save one or two syllabus payloads under
   `tests/fixtures/`, add a test for `to_document`, and add
   `eval/gold/<id>-<code>-<term>-<lang>.yaml` with hand-checked expected values. Run `uv run pytest` and `uv run atlas eval`.

5. **Run a sample** (`atlas syllabi <id> --limit 50 --latest-only`) and read
   `atlas review`. Recurring review reasons usually mean a missing rule, not a model job.
