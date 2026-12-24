# Larkspur Ledger

Larkspur Ledger keeps the books of the marketplace: what buyers paid, what we kept as a fee and what
we owe to sellers. It pays sellers out to their bank accounts, in another currency if they ask for
it, and checks the bank's files against what was sent. The finance team works in the web console;
sellers' own systems hear about transfers and payouts through webhooks.

## Quick start

You need Python 3.12 and nothing else. The command line is run from `server/`:

```sh
cd server
python -m larkspur.cli migrate
python -m larkspur.cli create-user imogen@example.com "Imogen Tarrow" admin
python -m larkspur.cli serve
```

The API then listens on `http://127.0.0.1:8040`. The database is `server/var/larkspur.db`, delete it
to start again. `python -m larkspur.cli --help` lists the other commands.

Settings are in `config/base.yaml`. The file named by `LARKSPUR_ENV` (`development` by default) is laid
over it, and `LARKSPUR_DB`, `LARKSPUR_PORT`, `LARKSPUR_LOG_LEVEL` and `LARKSPUR_SMTP_PASSWORD` win over
both. Do not put the SMTP password into a file.

## Tests

From the root of the repository:

```sh
python -X utf8 -m unittest discover -s server/tests -t .
```

## Jobs

Holds, statements, payout batches, webhooks and mail are handled by jobs. Cron needs a single line,
the schedule itself is in the config:

```
*/5 * * * * cd /srv/larkspur/server && LARKSPUR_ENV=production python3 -m larkspur.cli run-due
```

`python -m larkspur.cli jobs` shows the names and times, `run-job NAME` runs one now.

## Where things live

| Folder | Content |
|---|---|
| `config/` | Settings, one file per environment |
| `server/larkspur/` | API, services, jobs and command line |
| `server/migrations/` | SQL migrations, applied in name order |
| `server/tests/` | Unit tests |
| `console/` | Web console, TypeScript and React |
| `docs/` | Notes for colleagues |

The console is only source code here: this repository has no lockfile and no build for it. It expects
the API under `/api` on its own origin.

## More to read

- [Architecture](docs/architecture.md)
- [API](docs/api.md)
- [Payout runbook](docs/payout-runbook.md)
- [Měsíční účetní závěrka](docs/účetní-závěrka.md) (month-end closing, in Czech)
