# Adding a source

A source brings records from one official upstream into `data/`: a national curriculum
API, another country's catalogue, an agency's published pages. (An institution's own
syllabus pages are read by an adapter instead; see adding-an-institution.md.)

A source is one class. The framework gives it:

- `atlas sync <id> [options]`, with options built from what the class declares;
- `ctx.client`: HTTP with a per-host rate limit, retries, and snapshots in `.cache/` (so
  `--offline` re-runs work);
- `ctx.write(kind, path, record)`: stable YAML, empty values dropped, written only when
  changed, counted in the report;
- validation and snapshot building from its declared `outputs`;
- error isolation: `ctx.failed(item, exc)` records a failure and the sync carries on.

## Steps

1. **Check the licence** and that the publisher is official. Note both in the class.
2. **Pick the location.** National curricula go in `data/<country>/_national/<authority>/`;
   institution records in `data/<country>/<institution>/`. Reuse an existing schema when
   the records have the same shape (`school-subject.schema.json`,
   `school-course.schema.json`), or add one to `schema/`.
3. **Write the module** in `src/atlas/sources/<publisher>/<api>.py` (template below). Keep
   the mapping from upstream JSON to records in pure functions or methods, so it can be
   tested on fixtures without the network.
4. **Register it**: add the module to `BUILTIN` in `src/atlas/sources/__init__.py`. A
   source in a separate package registers through an entry point instead:
   ```toml
   [project.entry-points."atlas.sources"]
   my-source = "my_package.my_source"
   ```
5. **Test it**: a fixture of real upstream JSON under `tests/fixtures/`, a test of the
   mapping, and a sync test with a fake client (see `tests/test_source_framework.py`).
6. **Run it**: `atlas sync <id>`, then `atlas validate`. Add it to
   `.github/workflows/refresh.yml` if it should refresh weekly.

## Template: a JSON API

```python
from typing import Any

from atlas.sources import Option, Output, Source, SyncContext, register
from atlas.sources.api import JsonApi
from atlas.store import national_dir

OUT = "no/_national/udir"


@register
class GrepSource(Source):
    id = "udir-grep"  # atlas sync udir-grep
    aliases = ("udir",)
    title = "Grep (Utdanningsdirektoratet)"
    publisher = "Utdanningsdirektoratet"
    license = "NLOD-2.0"
    homepage = "https://data.udir.no"
    description = "Norwegian national curricula."
    options = (Option(("--subject", "-s"), "only these subject codes (repeatable)", repeat=True),)
    outputs = (
        Output(
            f"{OUT}/subjects/*.yaml",
            "school-subject.schema.json",
            "subject",
            index="school_syllabus",
        ),
    )

    def sync(self, ctx: SyncContext, opts: dict[str, Any]) -> None:
        api = JsonApi(ctx.client, "https://data.udir.no/kl06/v201906", max_age=12 * 3600)
        out = national_dir(ctx.data_dir, "no", "udir")
        for item in api.get("laereplaner"):
            code = item["kode"]
            if opts["subject"] and code not in opts["subject"]:
                continue
            try:
                record = self.subject_record(api.get(f"laereplaner/{code}"))
            except Exception as exc:  # one bad record must not stop the sync
                ctx.failed(code, exc)
                continue
            ctx.write("subject", out / "subjects" / f"{code}.yaml", record)

    def subject_record(self, raw: dict[str, Any]) -> dict[str, Any]:
        return {
            "code": raw["kode"],
            "name": {"nb": raw["tittel"]},
            "source": self.provenance(url=raw["url-data"]),
        }
```

(Endpoint and field names here are illustrative; read the real API before writing one.)

List endpoints: `api.items(path, key, params, first_page={"page": 0, "size": 500})` follows
Spring-style paging (`page`/`size` with `totalPages`, as Skolverket uses). For other
styles, pass `paging=` a function that returns the next page's parameters, or `None`.

## Template: published pages (no API)

```python
from atlas.sources.api import page_markdown

    def sync(self, ctx: SyncContext, opts: dict[str, Any]) -> None:
        index = ctx.client.get("https://agency.example/curricula", max_age=86400).text
        for url in find_links(index):            # your parsing
            markdown = page_markdown(ctx.client, url)
            ...                                  # sections, as in adapters/generic_html.py
            ctx.write("subject", path, record)
```

Check `robots.txt` and the site's terms first, keep the default rate limit, and prefer an
API or a data dump whenever the publisher offers one.

## Several APIs from one publisher

Give them a shared base class, as `sources/skolverket/__init__.py` does: publisher,
licence, the API root and client settings are defined once, and each API module only
declares what is specific to it.
