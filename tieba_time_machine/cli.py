"""
Unified CLI entry point for tieba-tools.

Dispatches subcommands to the appropriate scripts via subprocess,
avoiding import-path conflicts with the scraper's sys.path setup.
Stage commands come from stages.py, which also covers the frozen desktop app
(where sys.executable is the app itself, not a Python interpreter).
"""

import argparse
import os
import subprocess
import sys

try:
    from . import stages
except ImportError:  # run as a plain script: python tieba_time_machine/cli.py
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tieba_time_machine import stages

ROOT_DIR = stages.resource_root()
SERVER_DIR = os.path.join(ROOT_DIR, "server")


def cmd_scrape(args):
    """Scrape an entire forum by name."""
    cmd = stages.stage_command("scrape", [
        args.forum,
        args.output,
    ])
    if args.concurrency:
        cmd += ["--concurrency", str(args.concurrency)]
    sys.exit(subprocess.run(cmd).returncode)


def cmd_scrape_user(args):
    """Scrape all threads by a specific user."""
    cmd = stages.stage_command("scrape-user", [
        args.output,
        "--user", args.user,
    ])
    if args.concurrency:
        cmd += ["--concurrency", str(args.concurrency)]
    sys.exit(subprocess.run(cmd).returncode)


def cmd_merge(args):
    """Merge scraped data into per-forum master.db."""
    cmd = stages.stage_command("merge", [
        "--source", args.source,
        "--output", args.output,
    ])
    if args.forum:
        cmd += ["--forum", args.forum]
    if args.keep_raw:
        cmd.append("--keep-raw")
    sys.exit(subprocess.run(cmd).returncode)


def cmd_pack(args):
    """Pack media into per-forum tar archives with index."""
    cmd = stages.stage_command("pack", [
        "--source", args.source,
        "--output", args.output,
    ])
    if args.forum:
        cmd += ["--forum", args.forum]
    sys.exit(subprocess.run(cmd).returncode)


def cmd_par2(args):
    """Generate PAR2 parity files for tar archives."""
    cmd = stages.stage_command("par2", [
        "--dir", args.dir,
    ])
    if args.redundancy:
        cmd += ["--redundancy", str(args.redundancy)]
    sys.exit(subprocess.run(cmd).returncode)


def cmd_pipeline(args):
    """Run the full pipeline: merge -> pack -> par2."""
    cmd = stages.stage_command("pipeline", [
        "--source", args.source,
        "--output", args.output,
    ])
    if args.skip_media:
        cmd.append("--skip-media")
    if args.skip_par2:
        cmd.append("--skip-par2")
    if args.keep_raw:
        cmd.append("--keep-raw")
    sys.exit(subprocess.run(cmd).returncode)


def cmd_serve(args):
    """Start the local reader backend."""
    env = os.environ.copy()
    env["TIEBA_DATA_DIR"] = args.data_dir
    cmd = [
        sys.executable, "-m", "uvicorn",
        "main:app",
        "--host", args.host,
        "--port", str(args.port),
    ]
    if args.reload:
        cmd.append("--reload")
    sys.exit(subprocess.run(cmd, cwd=SERVER_DIR, env=env).returncode)


def cmd_gui(args):
    """Open the desktop app (reader + archiving in one window)."""
    from tieba_time_machine.gui import run
    sys.exit(run(args.gui_args))


def main(argv=None, default_command=None):
    argv = sys.argv[1:] if argv is None else argv
    # Internal: the frozen desktop app re-launches itself to run one pipeline stage.
    if argv[:1] == [stages.STAGE_SUBCOMMAND]:
        if len(argv) < 2:
            print(f"usage: tieba {stages.STAGE_SUBCOMMAND} <stage> [args...]", file=sys.stderr)
            sys.exit(2)
        sys.exit(stages.run_stage(argv[1], argv[2:]))
    if not argv and default_command:
        argv = [default_command]
    # `gui` parses its own options (argparse REMAINDER would not pass leading --flags on).
    if argv[:1] == ["gui"]:
        from tieba_time_machine.gui import run
        sys.exit(run(argv[1:]))

    parser = argparse.ArgumentParser(
        prog="tieba",
        description="Tieba-Tools: archive Baidu Tieba forums and read them offline.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # tieba scrape
    p_scrape = sub.add_parser("scrape", help="Scrape an entire forum")
    p_scrape.add_argument("forum", help="Forum name (without the trailing 'ba')")
    p_scrape.add_argument("-o", "--output", required=True, help="Output directory")
    p_scrape.add_argument("-c", "--concurrency", type=int, help="Max concurrent downloads")
    p_scrape.set_defaults(func=cmd_scrape)

    # tieba scrape-user
    p_user = sub.add_parser("scrape-user", help="Scrape all threads by a user")
    p_user.add_argument("user", help="User ID, portrait (tb.1.xxx) or username")
    p_user.add_argument("-o", "--output", required=True, help="Output directory")
    p_user.add_argument("-c", "--concurrency", type=int, help="Max concurrent downloads")
    p_user.set_defaults(func=cmd_scrape_user)

    # tieba merge
    p_merge = sub.add_parser("merge", help="Merge scraped data into master.db")
    p_merge.add_argument("-s", "--source", required=True, help="Source scraped data directory")
    p_merge.add_argument("-o", "--output", required=True, help="Output archive directory")
    p_merge.add_argument("-f", "--forum", help="Process only this forum")
    p_merge.add_argument("--keep-raw", action="store_true", help="Keep the raw scraped data after a successful merge")
    p_merge.set_defaults(func=cmd_merge)

    # tieba pack
    p_pack = sub.add_parser("pack", help="Pack media into tar archives")
    p_pack.add_argument("-s", "--source", required=True, help="Source scraped data directory")
    p_pack.add_argument("-o", "--output", required=True, help="Output archive directory")
    p_pack.add_argument("-f", "--forum", help="Process only this forum")
    p_pack.set_defaults(func=cmd_pack)

    # tieba par2
    p_par2 = sub.add_parser("par2", help="Generate PAR2 parity files")
    p_par2.add_argument("-d", "--dir", required=True, help="Directory containing tar files")
    p_par2.add_argument("-r", "--redundancy", type=int, help="Redundancy percentage (default 5)")
    p_par2.set_defaults(func=cmd_par2)

    # tieba pipeline
    p_all = sub.add_parser("pipeline", help="Run full consolidation pipeline")
    p_all.add_argument("-s", "--source", required=True, help="Source scraped data directory")
    p_all.add_argument("-o", "--output", required=True, help="Output archive directory")
    p_all.add_argument("--skip-media", action="store_true", help="Skip media packing")
    p_all.add_argument("--skip-par2", action="store_true", help="Skip PAR2 generation")
    p_all.add_argument("--keep-raw", action="store_true", help="Keep the raw scraped data after a successful merge")
    p_all.set_defaults(func=cmd_pipeline)

    # tieba serve
    p_serve = sub.add_parser("serve", help="Start the local reader server")
    p_serve.add_argument("data_dir", help="Directory containing forum archives")
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=8900, help="Bind port (default: 8900)")
    p_serve.add_argument("--reload", action="store_true", help="Enable auto-reload for development")
    p_serve.set_defaults(func=cmd_serve)

    # tieba gui
    p_gui = sub.add_parser("gui", help="Open the desktop app (archive and read in one window)",
                           add_help=False)
    p_gui.add_argument("gui_args", nargs=argparse.REMAINDER, help="Options for the app (see: tieba gui --help)")
    p_gui.set_defaults(func=cmd_gui)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
