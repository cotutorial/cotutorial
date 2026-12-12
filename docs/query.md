# Querying cotutorial UriBus runs

`cotutorial query` reads the append-only run streams under
`~/.config/cotutorial/runs/*.uribus.jsonl` and executes the shared
`uribus.query` SQL subset. It is read-only: it never rewrites a stream.

## Backend

The parser and executor live in the standalone `uritime-uribus` package so the
CLI, the TUI and any other consumer share one grammar. Install the optional
extra when the package is available from your configured index:

The extra pins the exact merged `uritime/uribus` revision:

```bash
pip install "cotutorial[query]"
```

The pin is `151d9be2073329a3ed44e758b58e55360234abab` (`uritime/uribus` main after the
record/query/TUI and component-extraction tickets). A fresh environment can also
install it directly:

```bash
pip install "uritime-uribus @ git+https://github.com/uritime/uribus.git@151d9be2073329a3ed44e758b58e55360234abab"
```

During local development, point cotutorial at a checkout instead:

```bash
export COTUTORIAL_URIBUS_SRC=/path/to/uritime/uribus/src
```

If the backend is missing, `cotutorial query` exits with code 2 and names the
package to install. It does not fall back to a second parser.

## Grammar

```
select <fields|*|aggregates>
from records
[where <expr>]
[group by <fields>]
[order by <field [asc|desc]>]
[limit <number>]
```

- Comparisons: `=`, `!=`, `>`, `>=`, `<`, `<=`.
- Set and text: `in (...)`, `not in (...)`, `like`, `not like`.
- Boolean: `and`, `or`, `not`, parentheses.
- Time sugar: `now()`, `now() - interval 24 hour`, `since`, `until`.
- Aggregates: `count`, `min`, `max`, `sum`, `avg`.
- Fields: `event_id`, `kind`, `source`, `status`, `stage`, `run_id`,
  `parent_run_id`, `ticket`, `repo`, `uri`, `summary`, `actor`, `schema`,
  `log_type`, `causation_id`, `urt_at`/`at`/`time`/`timestamp`, `text`, and any
  dotted path such as `metadata.step_id`.

`urt_at` and its aliases compare as UTC microseconds. `select *` returns the
normalized record with the original envelope preserved.

## Examples

```bash
cotutorial query "select kind, count(*) as n from records group by kind order by n desc"
cotutorial query "select event_id, status, summary from records where status = 'failed' order by urt_at desc limit 20" --jsonl
cotutorial query "select event_id from records where run_id = 'run_demo_1' and kind = 'log'"
cotutorial query "select event_id from records where urt_at >= now() - interval 24 hour" --format csv
cotutorial query "select run_id, count(*) as steps from records group by run_id order by steps desc" --kind log
```

## CLI options

| Option | Meaning |
| --- | --- |
| `--runs-dir DIR` | Override `~/.config/cotutorial/runs` (or `COTUTORIAL_RUNS_DIR`) |
| `--format table\|json\|jsonl\|csv` | Output format (default `table`) |
| `--json`, `--jsonl`, `--csv` | Stable aliases for `--format` |
| `--limit N` | Cap the result rows |
| `--sort FIELD` | Add an order when the SQL has none; prefix `-` for descending |
| `--run-id ID` | Filter one run |
| `--kind KIND` | Filter one or more kinds (repeatable) |
| `--status STATUS` | Filter one or more statuses (repeatable) |
| `--stage`, `--source`, `--ticket`, `--repo` | Additional exact filters |
| `--since`, `--until` | Time bounds (ISO or `now() - interval ...`) |
| `--text TEXT` | Free-text filter over the serialized record |
| `--engine sqlite` | Enforced engine; `duckdb`/`clickhouse` are reserved seam values |
| `--tui` | Open the live-tail TUI instead of printing |

The `--sort -urt_at` form is accepted; cotutorial rewrites the leading dash to
an `--sort=-urt_at` value before argparse parses it.

## TUI

```bash
cotutorial tui
cotutorial query --tui
```

Controls: `j/k` move, `/` filter, `s` sort, `g` top, `G` bottom, `R` group by
run, `Enter` detail, `e` export, `r` reload, `q` quit. Failed and blocked rows
are highlighted. Export writes the current filtered and sorted view as JSONL.

The TUI model itself is headless (`uribus.tui.TuiState`), so live-tail reload,
filters, grouping, detail and export are tested without a terminal.
