# Larkspur Ledger

Larkspur Ledger keeps the books of the marketplace: what buyers paid, what we kept as a fee and what
we owe to sellers. It pays sellers out to their bank accounts, in another currency if they ask for
it, and checks the bank's files against what was sent.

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
| `server/larkspur/` | API, services and command line |
| `server/migrations/` | SQL migrations, applied in name order |
| `server/tests/` | Unit tests |
