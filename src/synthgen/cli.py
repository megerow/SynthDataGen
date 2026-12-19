"""Command-line entry point. Subcommands are added as their tasks land."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from synthgen import __version__

PRESET_HELP = ("apply a named preset from the config's `presets`: volume scale, seed, "
               "edge-case rate")


def _add_sqlserver_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--sqlserver", metavar="SERVER",
                        help="SQL Server / Azure SQL host (must be on the locked allowlist)")
    parser.add_argument("--database", help="database name (with --sqlserver)")
    parser.add_argument("--port", type=int, default=1433)
    parser.add_argument("--auth", choices=("interactive", "devicecode", "serviceprincipal",
                                           "managedidentity", "sql", "windows"),
                        help="sign-in method (default: devicecode in Docker, interactive "
                             "otherwise). 'sql' uses SYNTHGEN_SQL_UID and SYNTHGEN_SQL_PWD from "
                             "the environment; 'windows' signs in as your Windows account. "
                             "Both only work if the owner has enabled them")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="synthgen",
        description="Generate fully synthetic test data. Never reads production data.",
    )
    parser.add_argument("--version", action="version", version=f"synthgen {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    vc = sub.add_parser(
        "validate-config",
        help="check a config file (structure, references, rules) without generating anything",
    )
    vc.add_argument("config", type=Path, help="path to the YAML config")
    vc.add_argument("--strict", action="store_true", help="treat warnings as errors")

    dc = sub.add_parser(
        "docs", help="write the documentation export (LLM pack, dictionary, data model, "
                     "ontology, example queries) with its manifest; no AI, no database")
    dc.add_argument("config", type=Path, help="path to the YAML config (a shared one or a draft)")
    dc.add_argument("--out", type=Path, help="write the files into this folder")
    dc.add_argument("--zip", type=Path, metavar="FILE", dest="zip_file",
                    help="write the same files as one .sdgdocs.zip (for an MCP server)")
    dc.add_argument("--format", default="all",
                    help="comma-separated: llm-json, llm-md, csv, xlsx, md, html, ttl "
                         "(default: all)")
    dc.add_argument("--schema", dest="schema_name", help="only this schema's tables")
    dc.add_argument("--around", help="only this table and its neighbours")
    dc.add_argument("--depth", type=int, default=1, help="how many links away (with --around)")
    dc.add_argument("--include-generation", action="store_true",
                    help="say in the LLM pack how each column is generated")
    dc.add_argument("--min-coverage", type=float, metavar="SHARE",
                    help="fail when fewer than this share of columns (0-1) have a description")
    dc.add_argument("--force", action="store_true",
                    help="write into a non-empty folder, or over an existing zip")

    cs = sub.add_parser("config-schema", help="print or refresh the published config JSON Schema")
    cs.add_argument("--write", action="store_true",
                    help="write schema/config.schema.json in the repo instead of printing")

    gen = sub.add_parser("generate", help="generate a dataset, validate it, and write the files")
    gen.add_argument("config", type=Path, help="path to the YAML config")
    gen.add_argument("--out", type=Path, help="output directory (default: out/<config>-seed<N>)")
    gen.add_argument("--format", default="csv", help="comma-separated: csv, json, sql, xlsx")
    gen.add_argument("--force", action="store_true", help="write into a non-empty output directory")
    gen.add_argument("--preset", help=PRESET_HELP)

    load = sub.add_parser("load", help="generate, validate, and load into a database")
    load.add_argument("config", type=Path, help="path to the YAML config")
    load.add_argument("--sqlite", type=Path, metavar="FILE", help="load into a local SQLite file")
    load.add_argument("--replace", action="store_true",
                      help="drop and recreate the tables this tool created earlier (nothing else)")
    load.add_argument("--preset", help=PRESET_HELP)
    _add_sqlserver_args(load)
    load.add_argument("--existing-schema", action="store_true",
                      help="load into tables that already exist instead of creating them "
                           "(they must be empty, unless --empty-first)")
    load.add_argument("--skip-table", action="append", default=[], metavar="NAME",
                      help="leave this table out entirely (not created, emptied or loaded); "
                           "repeat for several. Adds to load.skip_tables in the config")
    load.add_argument("--empty-first", action="store_true",
                      help="with --existing-schema, delete the rows of the tables about to be "
                           "filled first, in the same transaction. Off unless the locked "
                           "settings allow it; needs --confirm-database")
    load.add_argument("--confirm-database", metavar="NAME",
                      help="with --empty-first: repeat the database name (or the SQLite file "
                           "name) to confirm the deletion")
    load.add_argument("--plan", action="store_true",
                      help="show what would be emptied and skipped, with current row counts, "
                           "and stop without changing anything")

    ct = sub.add_parser("check-target",
                        help="verify a SQL Server target (allowlist, sign-in, TLS, permissions) "
                             "without writing anything")
    _add_sqlserver_args(ct)
    ct.add_argument("--existing-schema", action="store_true",
                    help="do not require permission to create tables")
    ct.add_argument("--config", type=Path,
                    help="also check this config's DDL for constructs Azure SQL Database rejects")

    intro = sub.add_parser(
        "introspect",
        help="read a database's structure (never its data) and write it out as a DDL file")
    _add_sqlserver_args(intro)
    intro.add_argument("--sqlite", type=Path, metavar="FILE", help="a local SQLite file instead")
    intro.add_argument("--out", type=Path, required=True, help="DDL file to write")
    intro.add_argument("--force", action="store_true", help="overwrite an existing --out file")

    init = sub.add_parser(
        "init", help="write a starter config for a DDL file (guesses generators from column "
                     "names and types; every guess is commented)")
    init.add_argument("--ddl", type=Path, required=True, help="the T-SQL DDL file")
    init.add_argument("--out", type=Path, help="config file to write (default: config.yaml "
                                               "next to the DDL)")
    init.add_argument("--seed", type=int, default=20260101)
    init.add_argument("--force", action="store_true", help="overwrite an existing config")

    ws = sub.add_parser("workspace", help="projects (one per scenario) and per-user drafts")
    ws.add_argument("--workspace", type=Path,
                    help="workspace folder (default: $SYNTHGEN_WORKSPACE, else "
                         "~/SynthDataGen-workspace)")
    wsub = ws.add_subparsers(dest="workspace_command", metavar="<workspace-command>")
    wc = wsub.add_parser("create-project", help="create a project from a DDL file")
    wc.add_argument("name")
    wc.add_argument("--ddl", type=Path, help="the DDL file (leave out with --blank)")
    wc.add_argument("--blank", action="store_true",
                    help="start with no tables; add them in the settings")
    wc.add_argument("--description", default="")
    wsub.add_parser("list", help="list projects")
    we = wsub.add_parser("export", help="export a user's drafts as a review bundle (zip)")
    we.add_argument("name")
    we.add_argument("--out", type=Path, required=True)
    we.add_argument("--user", help="whose drafts (default: you)")
    wxp = wsub.add_parser("export-project", help="write a project's definition to one zip file "
                                                 "(no drafts or run output)")
    wxp.add_argument("name")
    wxp.add_argument("--out", type=Path, required=True, help="the .zip file to write")
    wip = wsub.add_parser("import-project", help="create a new project from an exported zip")
    wip.add_argument("file", type=Path)
    wip.add_argument("--name", help="name for the new project (default: the name in the file)")
    wip.add_argument("--source-id", help="the ID documentation exports give their source "
                                         "(default: the one in the file); needed when a copy is "
                                         "imported beside its original")
    wa = wsub.add_parser("adopt", help="the owner's step: replace a config with a reviewed draft")
    wa.add_argument("name")
    wa.add_argument("config")
    wa.add_argument("--user", required=True, help="the draft's author")

    ui = sub.add_parser("ui", help="start the local web app for analysts (opens in your browser)")
    ui.add_argument("--workspace", type=Path,
                    help="workspace folder (default: $SYNTHGEN_WORKSPACE, else "
                         "~/SynthDataGen-workspace)")
    ui.add_argument("--port", type=int, default=8765)
    ui.add_argument("--host", default="127.0.0.1",
                    help="address to listen on; leave as 127.0.0.1 unless running in Docker "
                         "(where the published port is still bound to localhost)")
    ui.add_argument("--no-browser", action="store_true", help="do not open a browser window")
    ui.add_argument("--hosted", action="store_true",
                    default=os.environ.get("SYNTHGEN_HOSTED") == "1",
                    help="shared deployment behind a sign-in platform: the user comes from the "
                         "platform's identity header on every request (also SYNTHGEN_HOSTED=1)")
    ui.add_argument("--public-host", default=os.environ.get("SYNTHGEN_PUBLIC_HOST"),
                    help="the host name people use to reach a hosted app (SYNTHGEN_PUBLIC_HOST)")
    ui.add_argument("--user-header", default=os.environ.get("SYNTHGEN_USER_HEADER",
                                                            "x-ms-client-principal-name"),
                    help="request header that carries the signed-in user (SYNTHGEN_USER_HEADER)")
    ui.add_argument("--groups-header", default=os.environ.get("SYNTHGEN_GROUPS_HEADER"),
                    help="hosted only: request header that carries the user's groups, comma-"
                         "separated; members of the owner's approver groups count as approvers "
                         "(SYNTHGEN_GROUPS_HEADER). Without it, groups are ignored")
    ui.add_argument("--display-name-header",
                    default=os.environ.get("SYNTHGEN_DISPLAY_NAME_HEADER"),
                    help="hosted only: request header that carries the user's preferred name "
                         "(percent-encoded UTF-8), shown in the top bar instead of the account "
                         "name (SYNTHGEN_DISPLAY_NAME_HEADER). Display only; without it the "
                         "account name is shown")
    ui.add_argument("--base-path", default=os.environ.get("SYNTHGEN_BASE_PATH", ""),
                    help="the path this copy is served under when a proxy puts it below a prefix, "
                         "for example /apps/synthgen; empty (the default) means the root "
                         "(SYNTHGEN_BASE_PATH)")
    ui.add_argument("--user-rule", choices=("local-part", "full"),
                    default=os.environ.get("SYNTHGEN_USER_RULE", "local-part"),
                    help="user name from the identity: local-part (mgerow@x.com -> mgerow) or the "
                         "full address (SYNTHGEN_USER_RULE)")

    cks = sub.add_parser(
        "check-schema",
        help="plain-language report on a DDL file (or a config's DDL): what is read, skipped, "
             "and needs your attention")
    cks.add_argument("path", type=Path, help="a .sql DDL file, or a YAML config")
    cks.add_argument("--azure", action="store_true",
                     help="also check for constructs Azure SQL Database rejects")
    cks.add_argument("--json", action="store_true", help="print the report as JSON")

    drift = sub.add_parser("drift", help="compare a config's DDL with a live database")
    drift.add_argument("config", type=Path, help="path to the YAML config")
    _add_sqlserver_args(drift)
    drift.add_argument("--sqlite", type=Path, metavar="FILE", help="a local SQLite file instead")

    summ = sub.add_parser("summarize", help="generate in memory and print a review summary: "
                                            "samples, distributions, text samples")
    summ.add_argument("config", type=Path, help="path to the YAML config")
    summ.add_argument("--rows", type=int, default=5, help="rows to show per table")
    summ.add_argument("--sample-seed", type=int, help="pick a different random sample")
    summ.add_argument("--json", action="store_true", help="print JSON instead of text")
    summ.add_argument("--preset", help=PRESET_HELP)

    val = sub.add_parser("validate", help="generate in memory and run every validator")
    val.add_argument("config", type=Path, help="path to the YAML config")
    val.add_argument("--preset", help=PRESET_HELP)

    pool = sub.add_parser("pool", help="build, review, and approve AI text pools")
    psub = pool.add_subparsers(dest="pool_command", metavar="<pool-command>")
    pb = psub.add_parser("build", help="build a pool from a spec (calls the configured provider)")
    pb.add_argument("spec", type=Path, help="pool spec YAML")
    pb.add_argument("--out", type=Path, help="directory for the pool file (default: next to spec)")
    pa = psub.add_parser("approve", help="record a reviewer's approval of a built pool")
    pa.add_argument("pool_file", type=Path)
    pa.add_argument("--by", required=True, help="reviewer name")
    pa.add_argument("--note", default="", help="what was reviewed")
    pl = psub.add_parser("list", help="list pools in a directory and their approval status")
    pl.add_argument("directory", type=Path, nargs="?", default=Path("pools"))
    pd = psub.add_parser("delete", help="delete a pool file and its approval entry (permanent)")
    pd.add_argument("pool_file", type=Path)
    pd.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    pd.add_argument("--project-dir", type=Path,
                    help="folder whose config files are checked for use of the pool "
                         "(default: the folder above the pool's)")
    ps = psub.add_parser("show", help="print sample items from a pool for review")
    ps.add_argument("pool_file", type=Path)
    ps.add_argument("-n", type=int, default=20, help="how many items to show")
    return parser


def cmd_validate_config(args: argparse.Namespace) -> int:
    from synthgen.config import check_config

    _, issues = check_config(args.config)
    for issue in issues:
        print(issue, file=sys.stderr)
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]
    if errors or (args.strict and warnings):
        print(f"FAILED: {len(errors)} error(s), {len(warnings)} warning(s)", file=sys.stderr)
        return 1
    print(f"OK: {args.config} ({len(warnings)} warning(s))")
    return 0


def cmd_config_schema(args: argparse.Namespace) -> int:
    from synthgen.config.schema_build import render, write_published_schema
    from synthgen.docs.llm_context import write_published_schema as write_llm_schema
    from synthgen.docs.manifest import write_published_schema as write_manifest_schema

    if args.write:
        print(f"wrote {write_published_schema()}")
        print(f"wrote {write_llm_schema()}")
        print(f"wrote {write_manifest_schema()}")
    else:
        sys.stdout.write(render())
    return 0


def _docs_export(args: argparse.Namespace):
    """Check and make a documentation export. Returns (export, None) or (None, exit code); every
    problem is printed first, and nothing is written."""
    import hashlib

    from synthgen.docs import export as docs_export
    from synthgen.safety import load_safety

    settings = load_safety()
    formats = list(docs_export.LAYOUT) if args.format == "all" else \
        [f.strip() for f in args.format.split(",") if f.strip()]
    unknown = [f for f in formats if f not in docs_export.LAYOUT]
    if unknown or not formats:
        print(f"error: unknown format(s) {', '.join(unknown) or '(none)'}; use "
              f"{', '.join(docs_export.LAYOUT)} or all", file=sys.stderr)
        return None, 2
    try:
        inputs, made = docs_export.export_config(
            args.config, settings, formats=formats, schema_name=args.schema_name,
            around=args.around, depth=args.depth, include_generation=args.include_generation)
    except docs_export.DocsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return None, 1
    failed = False
    for problem in inputs.problems:
        print(f"error: example query {problem.name}: {problem.message}", file=sys.stderr)
        failed = True
    cov = made.coverage
    share = cov["columns_described"] / cov["columns"] if cov["columns"] else 1.0
    print(f"descriptions: {cov['tables_described']} of {cov['tables']} tables, "
          f"{cov['columns_described']} of {cov['columns']} columns ({share:.0%})")
    if args.min_coverage is not None and share < args.min_coverage:
        print(f"error: {share:.0%} of columns have a description, below --min-coverage "
              f"{args.min_coverage:.0%}", file=sys.stderr)
        failed = True
    if failed:
        print("nothing was written", file=sys.stderr)
        return None, 1
    manifest_sha = hashlib.sha256(made.files["manifest.json"]).hexdigest()
    return (made, manifest_sha), 0


def cmd_docs(args: argparse.Namespace) -> int:
    from synthgen.docs import archive

    if not args.out and not args.zip_file:
        print("error: give --out DIR, --zip FILE, or both", file=sys.stderr)
        return 2
    if args.zip_file and not args.zip_file.name.endswith(archive.SUFFIX):
        print(f"error: the zip's name must end in {archive.SUFFIX}", file=sys.stderr)
        return 2
    out = args.out
    if out and out.exists() and any(out.iterdir()) and not args.force:
        print(f"error: {out} is not empty (use --force)", file=sys.stderr)
        return 1
    if args.zip_file and args.zip_file.exists() and not args.force:
        print(f"error: {args.zip_file} already exists (use --force)", file=sys.stderr)
        return 1
    result, code = _docs_export(args)
    if result is None:
        return code
    made, manifest_sha = result
    if args.zip_file:
        try:
            data = archive.build_archive(made)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        args.zip_file.parent.mkdir(parents=True, exist_ok=True)
        args.zip_file.write_bytes(data)
        print(f"wrote {args.zip_file} ({len(data)} bytes, {len(made.files)} entries)")
    for path, data in sorted(made.files.items()) if out else ():
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        print(f"wrote {target} ({len(data)} bytes)")
    print(f"{made.examples} example quer{'y' if made.examples == 1 else 'ies'}; "
          f"manifest sha256 {manifest_sha}")
    return 0


def _make_dataset(config_path: Path, preset: str | None = None):
    """Load config, generate, validate. Returns (dataset, report, safety) or None on failure."""
    from synthgen.config import ConfigError, load_config
    from synthgen.config.presets import PresetError, apply_preset
    from synthgen.engine import GenerationError, generate_dataset
    from synthgen.pools.store import PoolError
    from synthgen.safety import SafetyError, safety_for
    from synthgen.validators import run_validators

    try:
        config = load_config(config_path)
        applied = None
        if preset:
            config, applied = apply_preset(config, preset)
        safety = safety_for(config)
        dataset = generate_dataset(config, safety)
        dataset.preset = applied
        report = run_validators(dataset, safety)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return None
    except (GenerationError, SafetyError, PoolError, PresetError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return None
    for finding in report.findings:
        print(finding, file=sys.stderr)
    return dataset, report, safety


def cmd_validate(args: argparse.Namespace) -> int:
    made = _make_dataset(args.config, args.preset)
    if made is None:
        return 1
    _, report, _ = made
    counts = ", ".join(f"{k}: {v['errors']}e/{v['warnings']}w" for k, v in report.summary().items())
    print(("PASSED" if report.passed else "FAILED") + f" ({counts})")
    return 0 if report.passed else 1


def cmd_summarize(args: argparse.Namespace) -> int:
    import json

    from synthgen.summary import render_text, summarize

    made = _make_dataset(args.config, args.preset)
    if made is None:
        return 1
    dataset, report, safety = made
    summary = summarize(dataset, rows=max(args.rows, 0), sample_seed=args.sample_seed,
                        safety=safety)
    summary["validation"] = {"passed": report.passed, "summary": report.summary()}
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(render_text(summary), end="")
        print(("validation PASSED" if report.passed else "validation FAILED")
              + " (see `synthgen validate` for details)")
    return 0 if report.passed else 1


def cmd_generate(args: argparse.Namespace) -> int:
    from synthgen.audit import build_manifest, write_manifest
    from synthgen.writers import FORMATS, export_dataset

    formats = tuple(f.strip() for f in args.format.split(",") if f.strip())
    bad = [f for f in formats if f not in FORMATS]
    if bad or not formats:
        print(f"error: unknown format(s) {bad or args.format!r}; choose from {', '.join(FORMATS)}",
              file=sys.stderr)
        return 2

    made = _make_dataset(args.config, args.preset)
    if made is None:
        return 1
    dataset, report, safety = made
    if not report.passed:
        print(f"FAILED: {len(report.errors)} validation error(s); nothing was written",
              file=sys.stderr)
        return 1

    out = args.out or Path("out") / f"{args.config.stem}-seed{dataset.config.seed}"
    if out.exists() and any(out.iterdir()) and not args.force:
        print(f"error: {out} is not empty; choose another --out or pass --force", file=sys.stderr)
        return 1
    files = export_dataset(dataset, out, formats)
    manifest = build_manifest(dataset, report, safety)
    write_manifest(manifest, out / "manifest.json")
    rows = sum(dataset.row_counts().values())
    print(f"wrote {len(files)} files ({rows} rows, {len(report.warnings)} warning(s)) to {out}")
    print(f"dataset fingerprint {manifest['dataset_sha256'][:16]}")
    return 0


def _sqlserver_target(args: argparse.Namespace):
    from synthgen.loaders import LoadError
    from synthgen.loaders.databases import require_database_allowed
    from synthgen.loaders.sqlserver import SqlServerTarget
    from synthgen.safety import load_safety

    if not args.database:
        raise ValueError("--database is required with --sqlserver")
    try:
        require_database_allowed(args.database, load_safety())
    except LoadError as exc:
        raise ValueError(str(exc)) from None
    return SqlServerTarget(args.sqlserver, args.database, args.port)


def _credential(args: argparse.Namespace):
    import os

    from synthgen.loaders.auth import default_auth_mode, make_credential

    mode = args.auth or default_auth_mode(os.environ)
    return make_credential(mode, os.environ)


def cmd_load(args: argparse.Namespace) -> int:
    from synthgen.audit import build_manifest, record_target, write_manifest
    from synthgen.loaders import LoadError, SqliteLoader
    from synthgen.loaders.auth import AuthError
    from synthgen.loaders.sqlserver import SqlServerLoader

    if args.sqlite is None and not args.sqlserver:
        print("error: choose a target (--sqlite FILE or --sqlserver SERVER --database NAME)",
              file=sys.stderr)
        return 2
    if args.sqlite is not None and args.sqlserver:
        print("error: choose one target, not both", file=sys.stderr)
        return 2
    made = _make_dataset(args.config, args.preset)
    if made is None:
        return 1
    dataset, report, safety = made
    if not report.passed:
        print(f"FAILED: {len(report.errors)} validation error(s); nothing was loaded",
              file=sys.stderr)
        return 1
    try:
        skip = [*dataset.config.skip_tables, *args.skip_table]
        if args.sqlite is not None:
            loader = SqliteLoader(args.sqlite, replace=args.replace, skip_tables=skip,
                                  existing_schema=args.existing_schema,
                                  empty_first=args.empty_first, safety=safety)
            manifest_file = args.sqlite.with_name(args.sqlite.name + ".manifest.json")
            where = str(args.sqlite)
            confirm_name = args.sqlite.name
        else:
            target = _sqlserver_target(args)
            loader = SqlServerLoader(target, safety, _credential(args), replace=args.replace,
                                     create_schema=not args.existing_schema,
                                     skip_tables=skip, empty_first=args.empty_first)
            stem = f"{args.config.stem}-seed{dataset.config.seed}"
            manifest_file = Path("out") / f"{stem}.sqlserver.manifest.json"
            where = f"{target.host}/{target.database}"
            confirm_name = target.database
        if args.plan or args.empty_first:
            for line in loader.plan(dataset).lines():
                print(line)
            if args.plan:
                return 0
            if args.confirm_database != confirm_name:
                print("error: emptying deletes rows. Check the plan above, then repeat the "
                      f"name to confirm: --confirm-database {confirm_name}", file=sys.stderr)
                return 2
        result = loader.load(dataset)
    except (LoadError, AuthError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    manifest = build_manifest(dataset, report, safety)
    record_target(manifest, result.target_type, created_tables=result.created_tables,
                  **result.details)
    manifest_path = write_manifest(manifest, manifest_file)
    rows = sum(result.rows.values())
    emptied = result.details.get("emptied_rows") or {}
    if emptied:
        print(f"emptied {sum(emptied.values()):,} rows in {len(emptied)} table(s) first")
    print(f"loaded {rows} rows into {len(result.rows)} tables in {where} "
          f"({result.updates} deferred-key updates)")
    print(f"manifest {manifest_path}")
    return 0


def _read_live_schema(args: argparse.Namespace):
    """Introspect the chosen database. Returns (schema, is_sqlite) or raises an expected error."""
    from synthgen.loaders.sqlserver import open_connection
    from synthgen.safety import load_safety
    from synthgen.schema.introspect import introspect_sqlite, introspect_sqlserver

    if args.sqlite is not None and args.sqlserver:
        raise ValueError("choose one database, not both")
    if args.sqlite is not None:
        if not args.sqlite.is_file():
            raise ValueError(f"SQLite file {args.sqlite} not found")
        return introspect_sqlite(str(args.sqlite)), True
    if not args.sqlserver:
        raise ValueError("choose a database (--sqlserver SERVER --database NAME, or --sqlite FILE)")
    conn = open_connection(_sqlserver_target(args), load_safety(), _credential(args))
    try:
        return introspect_sqlserver(conn), False
    finally:
        conn.close()


def cmd_introspect(args: argparse.Namespace) -> int:
    from synthgen.loaders import LoadError
    from synthgen.loaders.auth import AuthError
    from synthgen.safety import SafetyError
    from synthgen.schema.introspect import IntrospectionError
    from synthgen.schema.tsql import emit_tsql

    try:
        schema, is_sqlite = _read_live_schema(args)
    except (LoadError, AuthError, SafetyError, IntrospectionError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2 if "choose" in str(exc) else 1
    if args.out.exists() and not args.force:
        print(f"error: {args.out} exists; pass --force to overwrite it", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(emit_tsql(schema), encoding="utf-8", newline="\n")
    for warning in schema.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    if is_sqlite:
        print("warning: column types are SQLite's, not the original SQL Server types",
              file=sys.stderr)
    columns = sum(len(t.columns) for t in schema.tables.values())
    print(f"wrote {args.out}: {len(schema.tables)} tables, {columns} columns "
          "(structure only; no rows were read)")
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    from synthgen.fsutil import read_script
    from synthgen.scaffold.init import write_starter_config
    from synthgen.schema import parse_ddl
    from synthgen.schema.report import build_report

    if not args.ddl.is_file():
        print(f"error: DDL file {args.ddl} not found", file=sys.stderr)
        return 1
    out = args.out or args.ddl.with_name("config.yaml")
    try:
        scaffold = write_starter_config(args.ddl, out, seed=args.seed, force=args.force)
    except FileExistsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    report = build_report(parse_ddl(read_script(args.ddl)))
    problems = report.of_level("problem")
    print(f"wrote {out} ({scaffold.guessed} column generator(s) guessed)")
    for note in scaffold.notes:
        print(f"  to decide: {note}")
    if problems:
        print(f"{len(problems)} problem(s) in the schema must be fixed first; run "
              f"`synthgen check-schema {args.ddl}` for details", file=sys.stderr)
    print(f"next: synthgen validate-config {out}, then synthgen generate {out}")
    return 0


def cmd_workspace(args: argparse.Namespace) -> int:
    from synthgen.projectbundle import BundleError, export_project, import_project
    from synthgen.workspace import Workspace, WorkspaceError, current_user

    if args.workspace_command is None:
        print("usage: synthgen workspace {create-project,list,export,export-project,"
              "import-project,adopt} ...", file=sys.stderr)
        return 2
    try:
        workspace = Workspace(args.workspace, create=args.workspace_command in {
            "create-project", "import-project"})
        for warning in workspace.warnings:
            print(f"warning: {warning}", file=sys.stderr)
        if args.workspace_command == "create-project":
            if args.blank == (args.ddl is not None):
                print("error: give either --ddl FILE or --blank", file=sys.stderr)
                return 2
            if args.blank:
                project = workspace.create_blank_project(args.name, description=args.description)
                print(f"created {project.path}")
                print(f"next: add tables in the web app (Settings > Schema), or under "
                      f"schema.added in {project.config_path()}")
            else:
                project = workspace.create_project(args.name, args.ddl,
                                                   description=args.description)
                print(f"created {project.path}")
                print(f"next: synthgen check-schema {project.ddl_path}, then edit "
                      f"{project.config_path()}")
        elif args.workspace_command == "list":
            projects = workspace.list_projects()
            for project in projects:
                print(f"{project.name}: {', '.join(project.configs)}"
                      + (f" ({project.manifest['description']})"
                         if project.manifest.get("description") else ""))
            if not projects:
                print(f"no projects in {workspace.root}")
        elif args.workspace_command == "export":
            project = workspace.project(args.name)
            path = project.export_bundle(args.user or current_user(), args.out)
            print(f"wrote {path}")
        elif args.workspace_command == "export-project":
            summary = export_project(workspace, args.name, args.out, by=current_user())
            print(f"wrote {summary.path} ({summary.bytes:,} bytes, {len(summary.files)} files, "
                  f"sha256 {summary.sha256[:16]})")
            if summary.pools:
                print(f"approved pools included: {', '.join(summary.pools)}")
            for left_out in summary.pools_left_out:
                print(f"left out: pool {left_out}")
            for note in summary.notes:
                print(f"note: {note}")
            print("reminder: this file holds fictional data only; check it before sharing it")
        elif args.workspace_command == "import-project":
            try:
                data = args.file.read_bytes()
            except OSError as exc:
                print(f"error: cannot read {args.file}: {exc.strerror}", file=sys.stderr)
                return 1
            result = import_project(workspace, data, args.name, by=current_user(),
                                    source_id=args.source_id)
            print(f"created project {result.name!r} in {result.path} ({result.tables} tables, "
                  f"{result.samples} sample file(s))")
            for warning in result.warnings:
                print(f"warning: {warning}")
            if result.pools_needing_approval:
                print("pools that must be approved here before they can be used: "
                      + ", ".join(result.pools_needing_approval))
        elif args.workspace_command == "adopt":
            project = workspace.project(args.name)
            backup = project.adopt_draft(args.user, args.config)
            print(f"adopted; the previous version is kept as {backup.name}")
    except BundleError as exc:
        for problem in exc.problems:
            print(f"error: {problem}", file=sys.stderr)
        return 1
    except WorkspaceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_check_schema(args: argparse.Namespace) -> int:
    import json

    from synthgen.config import ConfigError, load_config
    from synthgen.schema import parse_ddl
    from synthgen.schema.report import build_report

    path = args.path
    try:
        from synthgen.fsutil import read_script

        if path.suffix.lower() in {".yaml", ".yml"}:
            config = load_config(path)
            path = config.ddl_path
            text = config.ddl_text()          # the DDL file plus what the settings add
        else:
            text = read_script(path)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: cannot read {path}: {exc.strerror or exc}", file=sys.stderr)
        return 1
    report = build_report(parse_ddl(text), ddl_text=text, azure=args.azure)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 1 if report.has_problems else 0

    print(f"{path.name}: {report.tables} table(s), {report.columns} column(s)")
    headings = {"problem": "PROBLEMS: fix these before generating",
                "attention": "NEEDS ATTENTION",
                "note": "NOTES: nothing to do"}
    for level in ("problem", "attention", "note"):
        items = [i for i in report.of_level(level) if i.topic != "read"]
        if not items:
            continue
        print(f"\n{headings[level]} ({len(items)})")
        for item in items:
            where = f"[{item.table}] " if item.table else ""
            print(f"  - {where}{item.message}")
            if item.advice:
                print(f"      what to do: {item.advice}")
    if not report.items or all(i.topic == "read" for i in report.items):
        print("\nNothing to report: the schema was read cleanly.")
    return 1 if report.has_problems else 0


def cmd_drift(args: argparse.Namespace) -> int:
    from synthgen.config import ConfigError, load_config
    from synthgen.loaders import LoadError
    from synthgen.loaders.auth import AuthError
    from synthgen.safety import SafetyError
    from synthgen.schema.diff import diff_schemas
    from synthgen.schema.introspect import IntrospectionError
    from synthgen.schema.sqlite import sqlite_type

    try:
        config = load_config(args.config)
        actual, is_sqlite = _read_live_schema(args)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (LoadError, AuthError, SafetyError, IntrospectionError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2 if "choose" in str(exc) else 1
    if is_sqlite:
        differences = diff_schemas(
            config.schema, actual, compare_sizes=False, compare_checks=False,
            type_of=lambda column: sqlite_type(column) or "TEXT")
    else:
        differences = diff_schemas(config.schema, actual)
    for difference in differences:
        print(difference)
    if differences:
        print(f"DRIFT: {len(differences)} difference(s) between {args.config.name} and the "
              "database", file=sys.stderr)
        return 1
    print("no drift: the database matches the DDL")
    return 0


def cmd_check_target(args: argparse.Namespace) -> int:
    from synthgen.loaders import LoadError
    from synthgen.loaders.auth import AuthError
    from synthgen.loaders.sqlserver import check_target
    from synthgen.safety import SafetyError, load_safety

    if not args.sqlserver:
        print("error: --sqlserver SERVER and --database NAME are required", file=sys.stderr)
        return 2
    try:
        target = _sqlserver_target(args)
        safety = load_safety()
        results = check_target(target, safety, _credential(args),
                               needs_create=not args.existing_schema)
    except (LoadError, AuthError, SafetyError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    failed = not all(r.ok for r in results)
    for r in results:
        print(f"[{'ok' if r.ok else 'FAIL'}] {r.name}: {r.detail}")
    if args.config is not None:
        failed |= _print_compatibility(args.config, target.host)
    return 1 if failed else 0


def _print_compatibility(config_path: Path, host: str) -> bool:
    """Print Azure SQL Database compatibility findings for a config's DDL; True if any error."""
    from synthgen.config import ConfigError, load_config
    from synthgen.schema.azure import check_azure_sql_database, is_azure_sql_database_host

    if not is_azure_sql_database_host(host):
        print(f"[ok] azure-sql-compatibility: not applied ({host} is not an Azure SQL Database "
              "host)")
        return False
    try:
        config = load_config(config_path)
    except ConfigError as exc:
        print(f"[FAIL] azure-sql-compatibility: the config is invalid ({exc})")
        return True
    found = check_azure_sql_database(config.ddl_text())
    if not found:
        print("[ok] azure-sql-compatibility: no known incompatible constructs in the DDL")
        return False
    for issue in found:
        tag = "FAIL" if issue.severity == "error" else "WARN"
        print(f"[{tag}] azure-sql-compatibility: {issue}")
    return any(i.severity == "error" for i in found)


def cmd_pool(args: argparse.Namespace) -> int:
    from synthgen.pools.builder import PoolBuildError
    from synthgen.pools.providers import ProviderError
    from synthgen.pools.spec import PoolSpecError
    from synthgen.pools.store import PoolError
    from synthgen.safety import SafetyError

    handlers = {"build": _pool_build, "approve": _pool_approve, "list": _pool_list,
                "show": _pool_show, "delete": _pool_delete}
    if args.pool_command is None:
        print("usage: synthgen pool {build,approve,list,show,delete} ...", file=sys.stderr)
        return 2
    try:
        return handlers[args.pool_command](args)
    except (PoolSpecError, ProviderError, PoolBuildError, PoolError, SafetyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _pool_build(args: argparse.Namespace) -> int:
    from synthgen.pools import providers
    from synthgen.pools.builder import build_pool
    from synthgen.pools.spec import load_pool_spec
    from synthgen.pools.store import save_pool
    from synthgen.safety import load_safety

    safety = load_safety()
    spec = load_pool_spec(args.spec, safety)
    provider = providers.create_provider(spec.provider, spec.model, safety, **spec.provider_options)
    pool = build_pool(spec, provider, safety)
    path = save_pool(pool, args.out or args.spec.parent)
    print(f"built {len(pool.items)} items with {pool.provenance['provider']}/"
          f"{pool.provenance['model']} in {pool.provenance['requests']} request(s)")
    print(f"saved {path}")
    print("NOT YET USABLE: read a sample (synthgen pool show), then synthgen pool approve")
    return 0


def _pool_approve(args: argparse.Namespace) -> int:
    from synthgen.pools.store import approve_pool
    from synthgen.safety import load_safety

    entry = approve_pool(args.pool_file, args.by, load_safety(), args.note)
    print(f"approved {args.pool_file.name} ({entry['items']} items) by {entry['approved_by']}")
    return 0


def _pool_list(args: argparse.Namespace) -> int:
    from synthgen.pools.store import PoolError, load_pool, read_registry

    registry = read_registry(args.directory)
    files = sorted(args.directory.glob("*.pool.json")) if args.directory.is_dir() else []
    if not files:
        print(f"no pools in {args.directory}")
        return 0
    for path in files:
        try:
            pool = load_pool(path)
        except PoolError as exc:
            print(f"{path.name}: INVALID ({exc})")
            continue
        entry = registry.get(pool.name)
        status = ("approved by " + entry["approved_by"]
                  if entry and entry["sha256"] == pool.sha256 else "not approved")
        print(f"{path.name}: {len(pool.items)} items, {status}")
    return 0


def _pool_delete(args: argparse.Namespace) -> int:
    from synthgen.pools.store import PoolError, delete_blockers, delete_pool

    path = args.pool_file
    if not path.is_file():
        raise PoolError(f"{path.name} does not exist")
    folder = args.project_dir or path.resolve().parent.parent
    texts = {}
    for config in sorted([*folder.glob("*.yaml"), *folder.glob("*.yml")]):
        if not config.name.endswith(".pool.yaml"):
            texts[config.name] = config.read_text(encoding="utf-8", errors="replace")
    blockers = delete_blockers(path, texts)
    if blockers:
        raise PoolError(f"{path.name} is in use by {', '.join(blockers)}; point those configs at "
                        "another pool first. Nothing was deleted.")
    if not args.yes:
        print(f"This permanently deletes {path.name} and its approval. "
              f"Configs were checked in {folder}.")
        try:
            answer = input("Delete it? [y/N] ")
        except (EOFError, OSError):
            raise PoolError("cannot ask for confirmation here; use --yes. "
                            "Nothing was deleted.") from None
        if answer.strip().lower() not in {"y", "yes"}:
            print("cancelled; nothing was deleted")
            return 1
    result = delete_pool(path)
    print(f"deleted {path.name}" + (" and its approval" if result.approval_removed else ""))
    return 0


def _pool_show(args: argparse.Namespace) -> int:
    from synthgen.pools.store import load_pool

    pool = load_pool(args.pool_file)
    for item in pool.items[: max(args.n, 0)]:
        print(f"- {item}")
    print(f"({min(args.n, len(pool.items))} of {len(pool.items)} items; "
          f"{pool.provenance.get('provider')}/{pool.provenance.get('model')})")
    return 0


def cmd_ui(args: argparse.Namespace) -> int:
    try:
        import uvicorn

        from synthgen.ui.app import create_app
    except ImportError:
        print("error: the web app needs its extras: pip install 'synthgen[ui]'", file=sys.stderr)
        return 1
    in_container = args.host != "127.0.0.1"
    if args.groups_header and not args.hosted:
        print("error: --groups-header only works with --hosted (groups are trusted only from a "
              "front end that signs people in)", file=sys.stderr)
        return 1
    if args.display_name_header and not args.hosted:
        print("error: --display-name-header only works with --hosted (the name is trusted only "
              "from a front end that signs people in)", file=sys.stderr)
        return 1
    hosted = None
    if args.hosted:
        from synthgen.ui.security import HostedSettings

        try:
            hosted = HostedSettings(args.public_host or "", args.user_header.lower(),
                                    args.user_rule,
                                    (args.groups_header or "").lower() or None,
                                    (args.display_name_header or "").lower() or None)
        except ValueError as exc:
            print(f"error: --hosted needs --public-host (or SYNTHGEN_PUBLIC_HOST) and valid "
                  f"header names: {exc}", file=sys.stderr)
            return 1
    from synthgen.ui.security import validate_base_path

    try:
        base_path = validate_base_path(args.base_path)
    except ValueError as exc:
        print(f"error: --base-path: {exc}", file=sys.stderr)
        return 1
    app = create_app(args.workspace, port=args.port, hosted=hosted, base_path=base_path)
    shipped = os.environ.get("SYNTHGEN_SEED_PROJECTS")   # set in the Docker image
    if shipped:
        for name in app.state.service.workspace.seed_from(Path(shipped)):
            print(f"added the project {name} that ships with this install")
    url = f"https://{hosted.public_host}{base_path}/" if hosted else f"http://127.0.0.1:{args.port}/"
    print(f"SynthDataGen is running at {url}  (press Ctrl+C to stop)")
    if not in_container and not args.no_browser and not hosted:
        import threading
        import webbrowser

        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    handlers = {"validate-config": cmd_validate_config, "config-schema": cmd_config_schema,
                "generate": cmd_generate, "load": cmd_load, "check-target": cmd_check_target,
                "introspect": cmd_introspect, "drift": cmd_drift,
                "check-schema": cmd_check_schema, "init": cmd_init,
                "summarize": cmd_summarize, "workspace": cmd_workspace,
                "validate": cmd_validate, "pool": cmd_pool, "ui": cmd_ui, "docs": cmd_docs}
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
