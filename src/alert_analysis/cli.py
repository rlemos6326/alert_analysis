"""Command line: inspect, run, diagnose, selftest, compare, patterns, combine, serve, adduser, removeuser, listusers.

Terminal output, logs and diagnostic files carry structure only. `--verbose-local` adds
exception details on the terminal (stderr) only, never in a file.
"""

import argparse
import logging
import platform
import sys
import tempfile
import traceback
from importlib.metadata import version
from pathlib import Path

import yaml

from alert_analysis import net_guard
from alert_analysis.combine import combine_months, write_quarter
from alert_analysis.config import load_config
from alert_analysis.errors import ToolError, describe_error
from alert_analysis.inspect_report import HEADER, inspect_report
from alert_analysis.jobs import compare_job, inspect_job, patterns_job, run_job
from alert_analysis.paths import check_paths
from alert_analysis.pipeline import STAGES, Context, run_pipeline
from alert_analysis.synthetic import PREFIX as SYNTHETIC_PREFIX
from alert_analysis.synthetic import write_dataset

log = logging.getLogger("alert_analysis")
LIBRARIES = ["pandas", "numpy", "scikit-learn", "scipy", "openpyxl", "matplotlib", "pyyaml"]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="alert_analysis", description="Offline alert analysis.")
    parser.add_argument("--verbose-local", action="store_true", help="print exception details to this terminal only")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("inspect", "run", "diagnose"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--input", nargs="+", type=Path, required=True, help="folder or .xlsx files")
        cmd.add_argument("--out", type=Path, required=True)
        cmd.add_argument("--config", type=Path, default=None)
        if name == "run":
            cmd.add_argument("--only", choices=["frequency", "breakdown"], default=None)
    sub.add_parser("selftest")
    cmp = sub.add_parser("compare", help="two-period management dashboard (HTML, PDF, Excel)")
    cmp.add_argument("--input", nargs="+", type=Path, required=True, help="folder or .xlsx files")
    cmp.add_argument("--a", required=True, help="earlier period label, e.g. Q1_2026")
    cmp.add_argument("--b", required=True, help="later period label, e.g. Q2_2026")
    cmp.add_argument("--c", nargs="*", default=[], help="optional further period labels, e.g. Q3_2026: side-by-side dashboard of all")
    cmp.add_argument("--out", type=Path, required=True)
    cmp.add_argument("--config", type=Path, default=None)
    pat = sub.add_parser("patterns", help="patterns and correlations across alerts, per period (patterns.md, .xlsx, charts)")
    pat.add_argument("--input", nargs="+", type=Path, required=True, help="folder or .xlsx files")
    pat.add_argument("--a", required=True, help="earlier period label, e.g. Q1_2026")
    pat.add_argument("--b", default=None, help="optional later period label, e.g. Q2_2026; omit to analyze --a alone")
    pat.add_argument("--out", type=Path, required=True)
    pat.add_argument("--c", nargs="*", default=[], help="optional further period labels, e.g. Q3_2026: consecutive comparisons and a trend across all")
    pat.add_argument("--config", type=Path, default=None)
    comb = sub.add_parser("combine", help="combine three monthly workbooks into one quarterly workbook")
    comb.add_argument("--input", nargs="+", type=Path, required=True, help="the three monthly .xlsx files of one quarter")
    comb.add_argument("--out", type=Path, required=True, help="folder for the new quarterly workbook")
    comb.add_argument("--config", type=Path, default=None)
    srv = sub.add_parser("serve", help="local platform: watch the input folder, run everything automatically, serve the dashboard on this machine only")
    srv.add_argument("--input", type=Path, required=True, help="folder to watch for workbooks")
    srv.add_argument("--store", type=Path, required=True, help="folder for the database and reports (outside the project and the input folder)")
    srv.add_argument("--host", default="127.0.0.1", help="loopback address (default); with --share an IP such as 0.0.0.0")
    srv.add_argument("--port", type=int, default=8765)
    srv.add_argument("--share", action="store_true", help="let other machines on the network log in (needs a user: see adduser)")
    srv.add_argument("--allow", nargs="*", default=None, help="with --share: only these IPs or CIDR ranges may connect, e.g. 10.20.30.0/24")
    srv.add_argument("--tls-cert", type=Path, default=None, help="with --share: HTTPS certificate file (PEM)")
    srv.add_argument("--tls-key", type=Path, default=None, help="with --share: HTTPS private key file (PEM)")
    srv.add_argument("--config", type=Path, default=None)
    for name, text in (("adduser", "create a login for the shared UI, or reset that user's password"),
                       ("removeuser", "delete a login for the shared UI"), ("listusers", "list the logins of the shared UI")):
        cmd = sub.add_parser(name, help=text)
        cmd.add_argument("--store", type=Path, required=True, help="the same store folder given to serve")
        if name != "listusers":
            cmd.add_argument("--user", required=True)
    return parser


def _log_to_file(path: Path) -> None:
    handler = logging.FileHandler(path, mode="w", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)


def cmd_inspect(args: argparse.Namespace) -> int:
    """Structure-only report of the inputs, printed and saved as inspect.txt."""
    check_paths(args.input, args.out)
    sys.stdout.write(inspect_job(args.input, args.out, load_config(args.config)).text)
    log.info("Saved %s", args.out / "inspect.txt")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    """Full analysis; outputs in --out."""
    check_paths(args.input, args.out)
    args.out.mkdir(parents=True, exist_ok=True)
    _log_to_file(args.out / "run_log.txt")
    run_job(args.input, args.out, load_config(args.config), only=args.only)
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    """Compare two periods (or three or more with --c) and write dashboard.html, dashboard.pdf and dashboard.xlsx in --out."""
    check_paths(args.input, args.out)
    args.out.mkdir(parents=True, exist_ok=True)
    _log_to_file(args.out / "run_log.txt")
    written = compare_job(args.input, args.out, load_config(args.config), [args.a, args.b, *args.c]).files
    for path in written:
        log.info("Wrote %s", path)
    return 0


def cmd_patterns(args: argparse.Namespace) -> int:
    """Analyze each period separately, compare consecutive ones, and write patterns.md, patterns.xlsx and charts in --out."""
    check_paths(args.input, args.out)
    args.out.mkdir(parents=True, exist_ok=True)
    _log_to_file(args.out / "run_log.txt")
    written = patterns_job(args.input, args.out, load_config(args.config), [args.a] + ([args.b] if args.b else []) + args.c).files
    for path in written:
        log.info("Wrote %s", path)
    return 0


def cmd_combine(args: argparse.Namespace) -> int:
    """Combine three monthly workbooks into operational_incident_report_<quarter>.xlsx in --out."""
    check_paths(args.input, args.out)
    config = load_config(args.config)
    quarter, tables, dq = combine_months(args.input, config)
    path = write_quarter(quarter, tables, config, args.out)
    for finding in dq.findings:
        log.info("[%s] %s", finding.check, finding.message)
    log.info("Wrote %s (%s: %d alerts on the frequency sheet, %d on the breakdown sheet)", path, quarter.label,
             len(tables["frequency"]), len(tables["breakdown"]))
    return 0


def _versions() -> list[str]:
    return [f"python {platform.python_version()}"] + [f"{lib} {version(lib)}" for lib in LIBRARIES]


def diagnostics_text(inputs: list[Path], config: dict) -> str:
    """Inspect output, then each stage until one fails (charts go to a deleted scratch folder), config and versions."""
    lines = [HEADER, "", "== Inspect =="]
    try:
        lines.append(inspect_report(inputs, config).removeprefix(HEADER).lstrip())
    except Exception as error:
        lines.append("inspect failed: " + describe_error(error))
    lines.append("== Stages ==")
    with tempfile.TemporaryDirectory(prefix="alert_analysis_diagnose_") as scratch:
        ctx = Context(inputs, Path(scratch), config)
        for name, stage in STAGES[:-1]:
            try:
                stage(ctx)
            except Exception as error:
                lines += [f"{name}: FAILED", describe_error(error)]
                break
            lines.append(f"{name}: ok")
    lines += ["", "== Config ==", yaml.safe_dump(config, sort_keys=False), "== Versions =="] + _versions()
    return "\n".join(lines) + "\n"


def cmd_diagnose(args: argparse.Namespace) -> int:
    """Stage-by-stage run that writes a privacy-safe diagnostics.txt."""
    check_paths(args.input, args.out)
    text = diagnostics_text(args.input, load_config(args.config))
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "diagnostics.txt").write_text(text, encoding="utf-8")
    log.info("Saved %s. Read it before pasting it anywhere.", args.out / "diagnostics.txt")
    return 0


def cmd_selftest(args: argparse.Namespace) -> int:
    """Generate synthetic data in a temp folder, run everything on it and print where the report is."""
    root = Path(tempfile.mkdtemp(prefix="alert_analysis_selftest_"))
    data, out = write_dataset(root / "data"), root / "out"
    check_paths([data], out)
    out.mkdir()
    _log_to_file(out / "run_log.txt")
    config = load_config()
    config["file_prefix"] = SYNTHETIC_PREFIX
    run_pipeline(Context([data], out, config))
    log.info("Selftest passed. Sample report in %s", out)
    return 0


def _users_store(args: argparse.Namespace):  # type: ignore[no-untyped-def]
    from alert_analysis.store import Store

    check_paths([], args.store)
    return Store(args.store)


def cmd_adduser(args: argparse.Namespace) -> int:
    """Create a login (the password is typed at a prompt, never on the command line)."""
    import getpass

    from alert_analysis.auth import check_new_credentials, hash_password

    password = getpass.getpass("Password: ")
    if password != getpass.getpass("Repeat password: "):
        raise ToolError("two identical passwords", "they differ", "run the command again")
    user = args.user.strip().lower()
    check_new_credentials(user, password)
    store = _users_store(args)
    created = store.set_user(user, hash_password(password))
    store.close()
    log.info("User '%s' %s.", user, "created" if created else "password updated")
    return 0


def cmd_removeuser(args: argparse.Namespace) -> int:
    """Delete a login; their open sessions end at their next request."""
    store = _users_store(args)
    removed = store.remove_user(args.user.strip().lower())
    store.close()
    log.info("User '%s' %s.", args.user, "removed" if removed else "not found")
    return 0 if removed else 1


def cmd_listusers(args: argparse.Namespace) -> int:
    """Print the login names and when each was created."""
    store = _users_store(args)
    users = store.users()
    store.close()
    for user in users:
        log.info("%s (created %s)", user["name"], user["created_at"])
    if not users:
        log.info("No users yet.")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from alert_analysis.serve import serve

    serve(args.input, args.store, load_config(args.config), args.host, args.port, args.share, args.allow, args.tls_cert, args.tls_key)
    return 0


COMMANDS = {"inspect": cmd_inspect, "run": cmd_run, "diagnose": cmd_diagnose, "selftest": cmd_selftest,
            "compare": cmd_compare, "patterns": cmd_patterns, "combine": cmd_combine, "serve": cmd_serve,
            "adduser": cmd_adduser, "removeuser": cmd_removeuser, "listusers": cmd_listusers}


def main(argv: list[str] | None = None) -> int:
    """Install the network guard, then run the command with privacy-safe error handling."""
    net_guard.install()
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s", force=True)
    logging.getLogger("matplotlib").setLevel(logging.WARNING)
    try:
        return COMMANDS[args.command](args)
    except Exception as error:
        log.error(describe_error(error))
        if args.verbose_local:
            sys.stderr.write("--verbose-local details (not saved to any file):\n")
            traceback.print_exception(error, file=sys.stderr)
        return 2
