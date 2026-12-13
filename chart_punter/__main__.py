"""CLI: python -m chart_punter --help."""

import argparse
import json
from pathlib import Path
import sys

from .engine import Store


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run and review chart experiments locally")
    parser.add_argument("--store", default=".chart-punter", help="Local records directory")
    commands = parser.add_subparsers(dest="action", required=True)
    add = commands.add_parser("add", help="Preserve an original chart image")
    add.add_argument("image")
    add.add_argument("--context", type=Path, help="Optional JSON object with chart context")
    run = commands.add_parser("run", help="Run a model adapter and preserve its output")
    run.add_argument("--case", required=True)
    run.add_argument("--prompt", required=True, type=Path)
    run.add_argument("--label", default="")
    run.add_argument("--timeout", type=float, default=120)
    run.add_argument("command", nargs=argparse.REMAINDER)
    review = commands.add_parser("review", help="Append a human review")
    review.add_argument("run")
    review.add_argument("--author", required=True)
    review.add_argument("--comment", required=True)
    review.add_argument("--decision", default="")
    compare = commands.add_parser("compare", help="Compare two runs of the same image")
    compare.add_argument("left")
    compare.add_argument("right")
    compare.add_argument("--output", type=Path, help="Create a new Markdown report file")
    intake = commands.add_parser("intake", help="Scout a local directory or HTTPS Git repo; never execute its code")
    intake.add_argument("source")
    intake.add_argument("--max-files", type=int, default=2000)
    intake.add_argument("--max-file-bytes", type=int, default=20_000_000)
    intake.add_argument("--exclude", action="append", default=[])
    prepare = commands.add_parser("prepare", help="Freeze selected inputs and explicit representation recipes")
    prepare.add_argument("inventory")
    prepare.add_argument("--asset", action="append", default=[])
    prepare.add_argument("--limit", type=int, default=3)
    prepare.add_argument("--max-rows", type=int, default=200)
    prepare.add_argument("--max-chars", type=int, default=20000)
    prepare.add_argument("--include-annotations", action="store_true")
    prepare.add_argument("--allow-reference", action="store_true")
    experiment = commands.add_parser("experiment", help="Run enabled model profiles on the same frozen bundle")
    experiment.add_argument("bundle")
    experiment.add_argument("--prompt", required=True, type=Path)
    experiment.add_argument("--models", required=True, type=Path)
    experiment.add_argument("--profile", help="Select one profile explicitly, even if disabled in the matrix")
    experiment.add_argument("--allow-hosted", action="store_true", help="Allow this invocation to send inputs to hosted/non-loopback endpoints")
    advise = commands.add_parser("advise", help="Ask a model to advise on inventory metadata; do not auto-apply its suggestions")
    advise.add_argument("inventory")
    advise.add_argument("--models", required=True, type=Path)
    advise.add_argument("--profile", required=True)
    advise.add_argument("--allow-hosted", action="store_true")
    capture = commands.add_parser("capture-api", help="Explicit GET data capture with raw response and provenance")
    capture.add_argument("url")
    capture.add_argument("--max-bytes", type=int, default=20_000_000)
    capture.add_argument("--timeout", type=float, default=30)
    dataset = commands.add_parser("export-dataset", help="Export explicit labels with training permission and split-leakage checks")
    dataset.add_argument("labels", type=Path)
    dataset.add_argument("--output", required=True, type=Path)
    match = commands.add_parser("compare-attempts", help="Compare answers/questions on identical prepared evidence")
    match.add_argument("left")
    match.add_argument("right")
    match.add_argument("--output", type=Path)
    commands.add_parser("audit", help="Read-only audit of legacy and repo/model experiment evidence")
    feedback = commands.add_parser("review-attempt", help="Append feedback to a prepared-bundle model attempt")
    feedback.add_argument("attempt")
    feedback.add_argument("--author", required=True)
    feedback.add_argument("--comment", required=True)
    feedback.add_argument("--decision", default="")
    args = parser.parse_args(argv)
    store = Store(args.store)
    try:
        if args.action == "add":
            context = json.loads(args.context.read_text(encoding="utf-8")) if args.context else None
            result = store.add(args.image, context)
        elif args.action == "run":
            command = args.command[1:] if args.command[:1] == ["--"] else args.command
            result = store.run(args.case, args.prompt, command,
                               label=args.label, timeout=args.timeout)
        elif args.action == "review":
            result = store.review(args.run, author=args.author,
                                  comment=args.comment, decision=args.decision)
        elif args.action == "intake":
            from .intake import scout
            result = scout(args.store, args.source, max_files=args.max_files,
                           max_bytes=args.max_file_bytes, excludes=args.exclude)
            result = {k: result[k] for k in ("inventory_id", "status", "counts", "truncated") if k in result} | {
                "report": str(store.root / "inventories" / result["inventory_id"] / "report.md"),
                "error": result.get("error")}
        elif args.action == "prepare":
            from .bundles import prepare
            result = prepare(args.store, args.inventory, asset_ids=args.asset, limit=args.limit,
                             max_rows=args.max_rows, max_chars=args.max_chars,
                             include_annotations=args.include_annotations, allow_reference=args.allow_reference)
        elif args.action == "experiment":
            from .experiments import experiment
            result = experiment(args.store, args.bundle, args.prompt, args.models,
                                profile_id=args.profile, allow_hosted=args.allow_hosted)
            result["report"] = str(store.root / "experiments" / result["experiment_id"] / "report.md")
        elif args.action == "advise":
            from .research import advise
            result = advise(args.store, args.inventory, args.models, args.profile, allow_hosted=args.allow_hosted)
        elif args.action == "capture-api":
            from .research import capture_api
            result = capture_api(args.store, args.url, max_bytes=args.max_bytes, timeout=args.timeout)
        elif args.action == "export-dataset":
            from .research import export_dataset
            result = export_dataset(args.store, args.labels, args.output)
        elif args.action == "compare-attempts":
            from .experiments import compare_attempts
            report = compare_attempts(args.store, args.left, args.right)
            if args.output:
                with args.output.open("x", encoding="utf-8", newline="\n") as handle:
                    handle.write(report)
            else:
                print(report)
            return 0
        elif args.action == "audit":
            from .audit import audit_store
            result = audit_store(args.store)
            print(json.dumps(result, indent=2))
            return int(bool(result["issues"]))
        elif args.action == "review-attempt":
            from .experiments import review_attempt
            result = review_attempt(args.store, args.attempt, author=args.author,
                                    comment=args.comment, decision=args.decision)
        else:
            report = store.compare(args.left, args.right)
            if args.output:
                with args.output.open("x", encoding="utf-8", newline="\n") as handle:
                    handle.write(report)
            else:
                print(report)
            return 0
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result.get("status") == "failed" else 0
    except (OSError, ValueError, UnicodeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
