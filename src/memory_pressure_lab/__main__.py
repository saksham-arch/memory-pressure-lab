import argparse
from dataclasses import asdict
import json

from .probe import allocation_plan, run_probe, summarize_observations


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a bounded memory-pressure probe")
    parser.add_argument("--total-mib", type=int, required=True)
    parser.add_argument("--step-mib", type=int, required=True)
    parser.add_argument("--pause-seconds", type=float, default=0)
    parser.add_argument(
        "--touch-pages",
        action="store_true",
        help="write one byte per page in each retained allocation",
    )
    parser.add_argument(
        "--run",
        action="store_true",
        help="perform allocations; default is dry-run",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="include an aggregate run summary",
    )
    args = parser.parse_args()
    if args.summary and not args.run:
        parser.error("--summary requires --run")
    if args.run:
        observations = run_probe(
            args.total_mib,
            args.step_mib,
            pause_seconds=args.pause_seconds,
            touch_pages=args.touch_pages,
        )
        rows = [asdict(item) for item in observations]
        payload = (
            {
                "observations": rows,
                "summary": asdict(summarize_observations(observations)),
            }
            if args.summary
            else rows
        )
    else:
        payload = {
            "dry_run": True,
            "allocation_steps_bytes": allocation_plan(args.total_mib, args.step_mib),
            "touch_pages": args.touch_pages,
        }
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
