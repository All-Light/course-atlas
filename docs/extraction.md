# Syllabus extraction

Turning syllabi into structured records is the hard part of this project. The design
goal: **cheap, deterministic and reproducible by default; models only where they add
something; nothing published that a check could have caught.**

## Pipeline

```
adapter.fetch ──► Document ──► per field: rules ──► validate ──► router ─┬─ accept
 (snapshot,        (sections,                                            ├─ escalate ─► small LLM ─► validate ─► router ─► large LLM ─► ...
  sha256)           meta,                                                ├─ provisional (publish, flag for spot checks)
                    structure)                                           └─ review (withhold the failing value, queue for a human)
```

1. **Adapter → Document.** Each institution adapter turns its source into a
   `Document`: canonical sections (`learning_outcomes`, `assessment`,
   `entry_requirements`, ...), labelled metadata (credits, grading, decision date) and a
   `structure` level:
   - `structured`: the source already splits sections (UU's embedded JSON, an API);
   - `headings`: sections found by classifying headings (generic HTML/PDF);
   - `flat`: no usable headings; a model names the heading lines (`tasks.split_sections`)
     and the slicing itself stays deterministic.

   Swedish syllabi share one skeleton because the Higher Education Ordinance (HF 6:15)
   prescribes their content, so the heading lexicon in `extract/sections.py` covers most
   sources. Unknown headings are fuzzy-matched; low scores lower the router's trust.

2. **Rules (tier 0)** in `extract/rules.py` and `extract/prerequisites.py`: regexes,
   lexicons and small parsers per field. Every rule returns a value, a confidence and
   *features*. Confidence is not a guess: it drops when part of the relevant text is left
   unexplained, e.g. a credit amount no module accounts for, a line in the outcomes
   section that is not an outcome, or words in the entry requirements that no recognised
   requirement covers (`residual_ratio`).

3. **Validation** (`extract/validate.py`), the same for every tier:
   - *grounding*: every extracted span (outcome, module name, requirement name) must occur
     in the source section, up to case and whitespace;
   - *arithmetic*: module credits must add up to the course credits;
   - *sanity*: term keys, outcome counts, known grading scales;
   - *catalogue agreement* (soft): syllabus credits vs. Susa-navet credits (older versions
     legitimately differ).

4. **Router** (`extract/router.py`), the decision model. It scores a field from the
   extractor's confidence, the document's structure prior and the section-classifier score,
   and picks one of four actions. Hard check failures can never be accepted.

5. **Model tiers**, only for fields the router escalates (`extract/tasks.py`):
   - **small**: a local 3-8B instruct model behind an OpenAI-compatible endpoint (Ollama,
     llama.cpp, vLLM) with a JSON-schema response format;
   - **large**: Claude through the Anthropic SDK, for what the small model could not settle.

   The model **quotes, it does not write**: schemas ask for exact spans, which then go
   through the same validators. A hallucinated outcome fails grounding and the field moves
   on to the next tier or to review (see `tests/test_pipeline.py`). Identifiers are never
   asked of a model: course codes are filled in by deterministic lookups against the
   catalogue from the quoted title (`prerequisites.resolve_leaf`). Schemas are fixed-depth
   (no recursion) so constrained decoders and small models handle them reliably.

6. **Record.** Each field's method, score and decision is stored in the record
   (`extraction.fields`), so consumers can choose their own trust level. A field that ends
   in `review` with a failed hard check is written as `null`, not as a wrong value.

## Why this split

| Field | Typical source text | What settles it |
|---|---|---|
| credits, valid-from term, grading scale, decision date, level | labelled values | rules (≈100%) |
| learning outcomes | bullet lists, sometimes prose | rules for lists; small model for prose |
| examination modules | "Tentamen (7,5 hp)", nested breakdowns | rules + sum check; model for prose |
| prerequisites | free prose with alternatives, programmes, old school courses | rules for common phrasings; models for the rest; codes always by lookup |

Measured on the first 80 Uppsala courses (newest syllabus each, 86 versions), with **no
model tiers enabled**:

| Field | accept | provisional | review |
|---|---|---|---|
| valid_from, credits, grading, decision | 86 | 0 | 0 |
| level | 78 | 8 | 0 |
| learning_outcomes | 85 | 1 | 0 |
| modules | 81 | 4 | 1 |
| prerequisites | 21 | 32 | 33 |

Prerequisites are where the model tiers earn their cost. The rest is deterministic.

## The decision model, and how it learns

The router is a transparent scoring function today:

```
score = confidence × structure_prior × (0.5 + 0.5 × section_score) − 0.1 × soft_failures
accept      if no hard failure and score ≥ router.accept (0.85)
escalate    if a model tier is left
provisional if no hard failure and score ≥ router.provisional (0.6)
review      otherwise
```

Every decision is appended with its features to `.cache/decisions.jsonl`. When people
review flagged records (setting `extraction.status: reviewed` and correcting values),
those corrections become labels for the same features. With a few hundred of them, swap
`router.score` for a fitted model (logistic regression on the logged features) and tune
thresholds for a target precision. The pipeline does not change.

## Measuring changes

`eval/gold/*.yaml` holds hand-checked records. `atlas eval` runs the pipeline on them and
prints per-field accuracy, which tier answered, and how often fields escalated. Add a gold
record for every bug you fix and every new adapter; run it before and after changing
rules, prompts or thresholds. Model answers are cached by (model, prompt version, input),
so re-running an eval costs nothing unless something changed.

## Running the model tiers

```toml
# atlas.toml
[llm]
enabled = true
```

- small: run a local server, e.g. `ollama serve` and `ollama pull <model>`, and set
  `model` in the `small` tier;
- large: `uv sync --extra claude`, then `ant auth login` (or set `ANTHROPIC_API_KEY`).
  The tier uses `claude-opus-5-5` at `effort = "medium"` with server-side fallback
  enabled, so a declined request is retried on a fallback model in the same call. Change
  `model`/`effort` in `atlas.toml`.

Bump `PROMPT_VERSION` in `extract/tasks.py` when a prompt changes, and
`PIPELINE_VERSION` in `src/atlas/__init__.py` when extraction logic changes, so cached
answers and unchanged records are recomputed.
