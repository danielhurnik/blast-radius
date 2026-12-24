# Larkspur Ledger

Larkspur Ledger keeps the books of the marketplace: what buyers paid, what we kept as a fee and what
we owe to sellers.

## Quick start

You need Python 3.12 and nothing else. The command line is run from `server/`:

```sh
cd server
python -m larkspur.cli migrate
```

That creates the database `server/var/larkspur.db`; delete the file to start again.

Settings are in `config/base.yaml`. The file named by `LARKSPUR_ENV` (`development` by default) is laid
over it, and `LARKSPUR_DB`, `LARKSPUR_PORT` and `LARKSPUR_LOG_LEVEL` win over both.

## Tests

From the root of the repository:

```sh
python -X utf8 -m unittest discover -s server/tests -t .
```

## Where things live

| Folder | Content |
|---|---|
| `config/` | Settings, one file per environment |
| `server/larkspur/` | Python package and command line |
| `server/migrations/` | SQL migrations, applied in name order |
| `server/tests/` | Unit tests |
