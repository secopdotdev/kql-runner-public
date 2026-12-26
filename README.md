# kql-runner

Run KQL files from the command line against Microsoft Sentinel (Log Analytics) and
Microsoft Defender XDR Advanced Hunting, so your hunting queries can live in git instead
of the portal.

## Status: never run live

**Neither backend has been run against a real tenant or workspace.** The Sentinel backend,
the Defender XDR backend and the MCP server are covered only by tests that mock the Azure
and Microsoft Graph calls. None of the `.kql` files in this repository (all of them test
fixtures under `tests/fixtures/`), and none of the example queries in this README, has
been executed against a live service. The permissions listed below have not been verified
against a live tenant either. Treat the first run as an integration test.

This repository ships no detection content. Bring your own queries.

## What it does

- Runs one `.kql` file against Sentinel, Defender XDR, or both in turn.
- Prints a table, JSON or CSV.
- Flags partial Sentinel results instead of presenting them as complete.
- Retries HTTP 429 (throttling) with exponential backoff.
- Reads optional YAML metadata from the top of a query file.
- Optionally serves the same query function to an MCP client.

The tool calls only the two query endpoints. It has no code that changes anything in your
tenant.

## The two backends

| Backend | Selected by | API | Permission to grant the app registration |
|---|---|---|---|
| Sentinel / Log Analytics | `--backend sentinel` (default) | Azure Monitor Logs query API, via `azure-monitor-query` | Azure RBAC role `Log Analytics Reader` or `Log Analytics Data Reader` on the workspace |
| Defender XDR Advanced Hunting | `--backend defender` | Microsoft Graph `POST /v1.0/security/runHuntingQuery` | Microsoft Graph application permission `ThreatHunting.Read.All`, with admin consent |

Defender Advanced Hunting also needs a license that includes it (for example Defender for
Endpoint Plan 2 or Microsoft 365 E5). The permission alone is not enough.

The two services have different tables and column names (for example `TimeGenerated` in
Log Analytics and `Timestamp` in Advanced Hunting). `--backend both` sends the same text to
both, so it only works for queries that are valid in each.

## Requirements

- Python 3.13
- [uv](https://docs.astral.sh/uv/)
- A Microsoft Entra ID app registration with a client secret for each backend (one
  registration can serve both if you grant it both permissions)

## Install

Clone this repository, then from its root:

```bash
uv sync                  # locked environment, including development tools
uv run kql-runner --help
```

To put the commands on your `PATH` instead (this resolves dependencies afresh and does not
use `uv.lock`):

```bash
uv tool install ".[mcp]"
```

## Configuration

Set these as environment variables, or copy `.env.example` to `.env`. The `.env` file is
read from the **current working directory**.

| Variable | Required | Default | Description |
|---|---|---|---|
| `SENTINEL_RO_TENANT_ID` | yes | | Tenant ID for the Sentinel app registration |
| `SENTINEL_RO_CLIENT_ID` | yes | | Client ID of that registration |
| `SENTINEL_RO_CLIENT_SECRET` | yes | | Its client secret |
| `SENTINEL_WORKSPACE_ID` | yes | | Log Analytics workspace ID (GUID) to query |
| `DEFENDER_RO_TENANT_ID` | yes | | Tenant ID for the Defender app registration |
| `DEFENDER_RO_CLIENT_ID` | yes | | Client ID of that registration |
| `DEFENDER_RO_CLIENT_SECRET` | yes | | Its client secret |
| `SENTINEL_SERVER_TIMEOUT` | no | `180` | Server-side query timeout in seconds |
| `DEFENDER_HTTP_TIMEOUT` | no | `180` | HTTP timeout in seconds |
| `BACKOFF_MAX_RETRIES` | no | `5` | Retries after HTTP 429 |

All seven required variables must be set even if you use only one backend; placeholder
values work for the backend you never select. A `.env` file that contains any other
variable is rejected at startup.

Grant read-only permissions only. `.env` is git-ignored and is meant for local development;
keep real secrets in a secret store.

## Usage

```text
kql-runner [OPTIONS] QUERY_FILE
```

| Option | Values | Default |
|---|---|---|
| `--backend` | `sentinel`, `defender`, `both` | `sentinel` |
| `--timespan` | ISO 8601 duration or `start/duration` interval | `PT1H` |
| `--output` | `table`, `json`, `csv` | `table` |
| `--verbose` | print the query file's metadata before the results | off |

A query file is plain KQL, optionally preceded by YAML metadata:

```text
---
description: "Failed sign-ins by user and address"
mitre_technique: "T1110"
---
SigninLogs
| where ResultType != "0"
| summarize failures = count() by UserPrincipalName, IPAddress
```

If the metadata is not valid YAML, a warning is printed and the whole file is sent as the
query.

```bash
# Sentinel, last hour, table
uv run kql-runner failed-signins.kql

# Sentinel, last 7 days, JSON
uv run kql-runner failed-signins.kql --timespan P7D --output json

# Defender XDR, one day starting at a fixed time, CSV
uv run kql-runner processes.kql --backend defender \
    --timespan 2026-06-01T00:00:00Z/P1D --output csv
```

### Time spans

For Sentinel, `--timespan` accepts days, hours, minutes and seconds (`P7D`, `PT1H`,
`PT30M`, `P1DT2H`) and intervals written `start/duration`; give the start time an offset
or `Z`. Years, months and weeks are rejected. For Defender XDR the string is passed to
Microsoft Graph unchanged, and the service validates it. Time filters inside the query
apply as well.

### Output

- `table` wraps long values. Use `json` or `csv` for scripts.
- `json` is an object: `{"__partial__": false, "rows": [{...}]}`.
- `csv` adds a `__partial__` column to every row.

A partial Sentinel result also prints a `WARNING:` line to stderr. When it has no rows, CSV
shows only the header, so check stderr.

## MCP server

`kql-mcp` is a stdio [Model Context Protocol](https://modelcontextprotocol.io/) server with
one tool, `run_kql(query, backend="sentinel" | "defender", timespan="PT1H")`, which
returns `columns`, `rows`, `partial` and `backend`. It uses the same configuration as the
CLI.

```json
{
  "mcpServers": {
    "kql-runner": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/kql-runner", "--extra", "mcp", "kql-mcp"]
    }
  }
}
```

The connected model can run any query that the app registration is allowed to run, and the
results, which may contain personal and security data, are sent to that model. Connect only
clients and models that are approved to see that data.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | Success, including partial results |
| `1` | Missing or invalid configuration, authentication failure, Defender 403/404, missing query file, or any other backend or network error |
| `2` | Command-line usage error, including an unsupported Sentinel `--timespan` |

Missing configuration, authentication and Defender 403/404 errors print a short message. Other
failures, such as a KQL syntax error, a missing file or exhausted throttling retries,
currently end in a Python traceback.

## Limits

- Never run live (see above).
- Client-secret authentication only: no certificate, managed identity or interactive sign-in.
- Public Microsoft cloud only for Defender XDR (the Graph address is fixed); no sovereign
  cloud setting for either backend.
- One workspace and one query file per run.
- No offline query validation.
- With `--backend both`, the two results are printed one after the other. JSON and CSV
  output then holds two documents with no backend label, and if the second backend fails
  the first result has already been printed.
- `--verbose` writes metadata to stdout, so do not combine it with piped JSON or CSV.
- CSV and table output write empty values as `None` and nested values in Python notation.
- CSV cells are not protected against spreadsheet formula injection. Query results can
  contain attacker-controlled text, so do not open them blindly in a spreadsheet.
- Table and CSV output do not strip terminal escape sequences found in query results.
- The service's own row, size, time-range and rate limits apply.

## Tests

The tests mock all Azure and Graph calls and need no credentials.

```bash
uv run pytest
uv run ruff check .
uv run pyright
```

## License

Copyright (C) 2026 secopdotdev

Licensed under the GNU General Public License, version 3 only (GPL-3.0-only). See
[LICENSE](LICENSE). The software is provided without warranty.
