# course-atlas

Open, versioned data about courses, programmes and curricula (Sweden first), and the
pipeline that builds it.

```
data/se/_national/skolverket/   national school syllabi (grundskolan, gymnasiet)
data/se/<institution>/          catalogue + one file per syllabus version and language
schema/  eval/gold/  src/atlas/ schemas, hand-checked results, the `atlas` pipeline
```

Data comes from [Susa-navet](https://api.skolverket.se/susa-navet/swagger-ui/index.html)
(catalogue), the [Skolverket Syllabus API](https://api.skolverket.se/syllabus/swagger-ui/index.html)
(school syllabi) and per-institution adapters (university syllabi). Syllabi are extracted
by deterministic rules first, with local and large language models only for what the rules
cannot settle.

## Usage

```bash
uv sync                            # Python 3.12+
uv run atlas sources               # registered sources and what they write
uv run atlas sync susa -i uu       # catalogue for one institution
uv run atlas sync skolverket -t GY # national school syllabi
uv run atlas syllabi uu -c 1MA013  # syllabi of one course
uv run atlas syllabi uu --backfill # missing versions in Swedish and English
uv run atlas curricula             # UU study plans, package snapshots and missing members
uv run atlas review                # records that need a human
uv run atlas validate              # check data against the schemas
uv run atlas build                 # dist/atlas.sqlite with full-text search
```

Language models are off by default; enable them in `atlas.toml`.

## Docs

[Data model](docs/data-model.md) · [Extraction](docs/extraction.md) ·
[Sources](docs/sources.md) · [Licensing](docs/licensing.md) ·
[Adding a source](docs/adding-a-source.md) ·
[Adding an institution](docs/adding-an-institution.md) · [Contributing](CONTRIBUTING.md)

## Licences

Code: [AGPL-3.0-or-later](LICENSE). Data: [CC BY-SA 4.0](LICENSE-DATA).
