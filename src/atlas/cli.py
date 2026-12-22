"""Command line: `atlas <command>`. Run `atlas -h` for the list."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import load_config


def _cmd_sync(args: argparse.Namespace) -> int:
    from .sources import SourceError, run

    source = args.source
    options = {opt.dest: getattr(args, opt.dest) for opt in source.options}
    try:
        report = run(load_config(), source.id, offline=args.offline, **options)
    except SourceError as exc:
        print(exc, file=sys.stderr)
        return 2
    print(report.summary())
    for note in report.notes:
        print(f"  note: {note}")
    for item in report.failed[:20]:
        print(f"  failed: {item}", file=sys.stderr)
    return 0 if report.ok else 1


def _cmd_sources(args: argparse.Namespace) -> int:
    from .sources import all_sources

    for cls in all_sources():
        aliases = f" (alias: {', '.join(cls.aliases)})" if cls.aliases else ""
        print(f"{cls.id}{aliases}: {cls.title}, {cls.publisher}, {cls.license}")
        if cls.description:
            print(f"    {cls.description}")
        for out in cls.outputs:
            print(f"    writes data/{out.pattern}  [{out.schema}]")
    return 0


def _cmd_syllabi(args: argparse.Namespace) -> int:
    from .syllabi import sync_institution

    report = sync_institution(
        load_config(),
        args.institution,
        codes=args.course or None,
        limit=args.limit,
        latest_only=args.latest_only,
        langs=tuple(args.lang),
        offline=args.offline,
        force=args.force,
        changed_since=args.changed_since,
        backfill=args.backfill,
        progress=lambda message: print(message, file=sys.stderr, flush=True),
    )
    print(report.summary())
    for err in report.errors[:20]:
        print(f"  error: {err}", file=sys.stderr)
    return 0


def _cmd_curricula(args: argparse.Namespace) -> int:
    from .curricula import refresh

    report = refresh(
        load_config(),
        offline=args.offline,
        progress=lambda message: print(message, file=sys.stderr, flush=True),
    )
    print(report.summary())
    for error in report.errors:
        print(f"  error: {error}", file=sys.stderr)
    return 0


def _cmd_review(args: argparse.Namespace) -> int:
    from .store import read_yaml

    cfg = load_config()
    shown = 0
    for path in sorted(cfg.data_dir.rglob("syllabus/*.yaml")):
        record = read_yaml(path)
        extraction = record.get("extraction") or {}
        if extraction.get("status") not in set(args.status):
            continue
        shown += 1
        print(f"{path.relative_to(cfg.root)}  [{extraction.get('status')}]")
        for name, info in (extraction.get("fields") or {}).items():
            if info.get("decision") in ("review", "provisional"):
                reasons = "; ".join(info.get("reasons") or [])
                print(f"    {name}: {info['decision']} ({info.get('method')}) {reasons}")
    print(f"{shown} record(s)")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    from .validate_data import validate_all

    report = validate_all(load_config())
    for err in report.errors[:200]:
        print(err)
    print(f"{report.files} file(s) checked, {len(report.errors)} problem(s)")
    return 0 if report.ok else 1


def _cmd_build(args: argparse.Namespace) -> int:
    from .build import build

    cfg = load_config()
    out = Path(args.out) if args.out else cfg.root / "dist" / "atlas.sqlite"
    manifest = build(cfg, out)
    print(f"wrote {out} ({manifest['sha256'][:12]}): {manifest}")
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    from .evaluate import run

    cfg = load_config()
    return run(cfg, Path(args.gold) if args.gold else cfg.root / "eval" / "gold")


def build_parser() -> argparse.ArgumentParser:
    from .sources import all_sources

    parser = argparse.ArgumentParser(prog="atlas", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("sync", help="fetch records from a source (see `atlas sources`)")
    sources = p.add_subparsers(dest="source_id", required=True, metavar="SOURCE")
    for cls in all_sources():
        sp = sources.add_parser(cls.id, aliases=list(cls.aliases), help=cls.description)
        for opt in cls.options:
            opt.add_to(sp)
        sp.add_argument("--offline", action="store_true", help="use cached snapshots only")
        sp.set_defaults(func=_cmd_sync, source=cls)

    p = sub.add_parser("sources", help="list the registered sources and what they write")
    p.set_defaults(func=_cmd_sources)

    p = sub.add_parser("curricula", help="refresh UU study plans, packages and missing courses")
    p.add_argument("--offline", action="store_true", help="use cached snapshots only")
    p.set_defaults(func=_cmd_curricula)

    p = sub.add_parser("syllabi", help="fetch and extract syllabi for one institution")
    p.add_argument("institution")
    p.add_argument("--course", "-c", action="append", help="only these course codes")
    p.add_argument("--limit", type=int, help="at most this many courses")
    p.add_argument(
        "--backfill",
        action="store_true",
        help="check all listings and fetch missing Swedish and English versions only",
    )
    p.add_argument("--latest-only", action="store_true", help="only the newest version")
    p.add_argument("--lang", action="append", default=None, help="sv, en (default: sv)")
    p.add_argument("--offline", action="store_true", help="use cached snapshots only")
    p.add_argument("--force", action="store_true", help="re-extract unchanged sources")
    p.add_argument(
        "--changed-since", help="only courses whose catalogue record changed since YYYY-MM-DD"
    )
    p.set_defaults(func=_cmd_syllabi)

    p = sub.add_parser("review", help="list syllabus records that need a human")
    p.add_argument(
        "--status", action="append", default=None, help="needs_review (default), provisional"
    )
    p.set_defaults(func=_cmd_review)

    p = sub.add_parser("validate", help="check data files against the schemas")
    p.set_defaults(func=_cmd_validate)

    p = sub.add_parser("build", help="build the SQLite snapshot for consumers")
    p.add_argument("--out", help="output path (default: dist/atlas.sqlite)")
    p.set_defaults(func=_cmd_build)

    p = sub.add_parser("eval", help="measure extraction against eval/gold")
    p.add_argument("--gold", help="gold directory (default: eval/gold)")
    p.set_defaults(func=_cmd_eval)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "backfill", False) and (
        args.latest_only or args.lang or args.force or args.changed_since
    ):
        parser.error(
            "--backfill cannot be combined with --latest-only, --lang, --force or --changed-since"
        )
    if getattr(args, "lang", "unset") is None:
        args.lang = ["sv"]
    if getattr(args, "status", "unset") is None:
        args.status = ["needs_review"]
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
