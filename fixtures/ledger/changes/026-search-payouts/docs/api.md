# API

JSON over HTTP, everything under `/api`. Field names are `snake_case`, amounts are whole minor units
next to a `currency`, exchange rates are decimal strings, times are UTC.

## Signing in

`POST /api/session` with `email` and `password` answers with a `token` and the `user`. Send the token
with every other request:

```
Authorization: Bearer <token>
```

Tokens stop working after `server.session_hours`, 8 hours in production. `DELETE /api/session` ends one
early.

Roles are `viewer`, `clerk`, `approver` and `admin`; each may do what the ones before it may.

## Lists

Lists take `limit` (50 by default, 200 at most) and `offset` and answer with
`{"items": [...], "total": 312, "limit": 50, "offset": 0}`, newest first. Short lists such as fee plans,
rates and bank files are complete and have only `items`.

## Errors

```json
{"error": {"code": "invalid", "message": "amount must be a positive whole number", "field": "amount"}}
```

Rely on `code`, not on the message. `field` is null when no single field is to blame.

| Status | Codes |
|---|---|
| 401 | `unauthorized`, `bad_credentials` |
| 403 | `forbidden`, `self_approval` |
| 404 | `not_found` |
| 405 | `method_not_allowed` |
| 409 | `conflict`, `insufficient_funds`, `account_frozen`, `account_closed`, `rate_missing`, `duplicate_file` |
| 422 | `invalid`, `unbalanced`, `below_minimum` |
| 500 | `internal` |

## Main routes

| Route | Role | Does |
|---|---|---|
| `GET /api/accounts` | viewer | Accounts with balances; filter by `kind`, `status`, `q` |
| `POST /api/accounts` | clerk | Opens a seller, buyer or bank account |
| `GET /api/accounts/{id}/lines` | viewer | Movements `from` one day `to` another, both included |
| `POST /api/journal` | approver | Books a manual entry, for example a deposit |
| `POST /api/journal/{id}/reverse` | approver | Books the opposite entry |
| `POST /api/transfers` | clerk | Moves money between two accounts and takes the fee |
| `POST /api/holds` | clerk | Blocks part of a balance for some `days` |
| `POST /api/holds/{id}/extend` | clerk | Adds `days` to a hold, up to `holds.max_days` from today |
| `GET /api/fees/{code}/quote` | viewer | The fee on an `amount` |
| `GET /api/payouts` | viewer | Payouts; filter by `status`, `account_id`, `q` for a part of the reference |
| `GET /api/payouts/quote` | viewer | Fee, rate and margin before a payout is requested |
| `POST /api/payouts` | clerk | Requests a payout |
| `POST /api/payouts/{id}/approve` | approver | Approves it, `/cancel` and `/fail` work alike |
| `POST /api/payout-batches` | approver | Puts approved payouts in one currency into a batch |
| `GET /api/payout-batches/{id}/export` | approver | The file for the bank, CSV |
| `GET /api/statements/{account_id}/{period}` | viewer | A month, add `/csv` for a file |
| `POST /api/recon/files` | clerk | Imports a bank file sent as text in `content`; refuses one it already has |
| `POST /api/rates` | approver | Sets the exchange rates of a day |
| `GET /api/activity` | approver | Who did what |
| `POST /api/webhooks` | admin | Subscribes a URL to events |

## Example

```
GET /api/payouts/quote?account_id=acc_5d1f0c9a7b32&amount=4000&target_currency=USD
```

```json
{
  "amount": 4000, "currency": "EUR", "fee": 25, "net": 3975,
  "target_currency": "USD", "rate": "1.0842", "margin": 22, "payout_amount": 4288
}
```

The margin is in the target currency and already taken off `payout_amount`.

## Webhooks

An endpoint gets the events it subscribed to, for one account or for all of them. The secret is in the
answer to `POST /api/webhooks` and is never shown again.

Events: `transfer.created`, `transfer.reversed`, `payout.approved`, `payout.sent`, `payout.paid`,
`payout.failed`, `payout.cancelled`, `statement.ready`.

```json
{
  "id": "whd_90ab12cd34ef",
  "event": "statement.ready",
  "created_at": "2025-04-01T02:30:04Z",
  "data": {"account_id": "acc_5d1f0c9a7b32", "period": "2025-03", "currency": "EUR", "closing": 184250}
}
```

The event name is also in `X-Larkspur-Event`. `X-Larkspur-Signature` is an HMAC-SHA256 of the raw body;
check it before parsing:

```python
import hashlib
import hmac

def is_genuine(secret: str, body: bytes, header: str) -> bool:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(f"sha256={digest}", header)
```

Answer with any 2xx within five seconds. Otherwise we try again after 1, 2, 4, 8, 16, 32 and 64
minutes and then give up; an admin can send it again from the console. The same `id` may arrive twice.
