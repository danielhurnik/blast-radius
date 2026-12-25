# I sell through your marketplace in euros and have my money paid out in dollars.

Impact brief, revision 2. Approvals are recorded in the audit log, not here.

The checker confirms that the files and symbols named in the steps and risks exist. It found 16 of 16. It does not check the reasoning or the open questions. Of the files that directly use the edited code, the model has seen 1 of 3.

## Most likely to change

- **E02** `docs/payout-runbook.md`, lines 32 to 40. The runbook describes how to handle unmatched payouts, which is the core of the user's complaint about discrepancies.
- **E03** `format_amount` in `server/larkspur/services/statements.py`, lines 11 to 17. The code formats amounts with cents, which is causing discrepancies reported in the ticket regarding conversion fees.
- **E04** `convert` in `server/larkspur/services/fx.py`, lines 30 to 33. The code converts an amount between currencies using a rate, but doesn't handle discrepancies in the final amount.

## Also worth checking

- **E07** `server/larkspur/services/payouts.py`, lines 10 to 31. The code calculates payouts with currency conversion and fees, mirroring the user's reported discrepancies. The model would change this too, but other pieces are more likely.
- **E08** `Rates` in `console/src/pages/FeesPage.tsx`, lines 102 to 145. This code handles currency conversion and fee calculations, directly related to the user's reported discrepancies. The model would change this too, but other pieces are more likely.
- **E09** `console/src/components/PayoutForm.tsx`, lines 101 to 144. This code displays account balances and currency options, potentially related to payout calculations and discrepancies. The model would change this too, but other pieces are more likely.
- **E11** `console/src/components/TransferForm.tsx`, lines 102 to 131. This code handles currency conversion and fee calculations related to transfers, mirroring the user's reported discrepancies. The model would change this too, but other pieces are more likely.

## Plan

- **Step 1** (E01, E03, E04): Investigate the `format_amount` function in `server/larkspur/services/statements.py` and the `convert` function in `server/larkspur/services/fx.py` to identify the source of the rounding…
- **Step 2** (E07): Review the `quote` function in `server/larkspur/services/payouts.py` to understand how payouts are calculated and converted.
- **Step 3** (E08, E09, E11): Analyze the `Rates` component in `console/src/pages/FeesPage.tsx`, the `PayoutForm` component in `console/src/components/PayoutForm.tsx`, and the `TransferForm` component in…
- **Step 4** (E02): Update `docs/payout-runbook.md` to explicitly document the handling of unmatched payouts and the potential for cent discrepancies.
- **Step 5** (E06): Examine the `fx_rates` table in `server/migrations/003_payouts.sql` to understand how exchange rates are stored and used.
- **Step 6** (E10): Inspect the `save_rates` function in `server/larkspur/handlers/payouts.py` to verify the rate saving process and potential for errors.

## New names

- `rounding_error_analysis`. Detailed investigation of rounding discrepancies in amount formatting and conversion.

## Risks

- Incorrect rounding logic could lead to continued discrepancies. (E01)
- The `convert` function might not handle all edge cases, causing further errors. (E04)
- The payout calculation logic could be flawed, leading to inaccurate payouts. (E07)

## Open questions

- Are there any other currencies involved in the calculations?
- How are the fees calculated and applied?
- What is the source of the discrepancies? Is it a bug or a misunderstanding of the fees?

## Tests that reach this code

- `server/tests/test_payouts.py`, `ConversionTest.test_converts_between_currencies`, `PayoutTest.test_quote`, `PayoutTest.request`: 1 step away
- `server/tests/test_statements.py`, `StatementTest.test_plain_amounts`, `StatementTest.test_csv_keeps_czech_memos`: 1 step away

## Uses the edited code, but the model has not seen it

- `server/larkspur/services/batches.py`, line 78 in `export_csv`: uses E03
- `server/larkspur/services/statements.py`, line 41 in `_equivalent`: uses E04

## Not affected

- **E01** `docs/architecture.md`, lines 23 to 39. This code defines account balances and currency rules, but doesn't handle currency conversion discrepancies reported in the ticket.
- **E05** `docs/api.md`, lines 67 to 80. The code calculates payout amounts with fees and exchange rates, which is the issue described in the ticket.
- **E06** `server/migrations/003_payouts.sql`, lines 1 to 62. This code defines tables for currency exchange rates and payout batches, but doesn't handle the discrepancy in calculations.
- **E10** `save_rates` in `server/larkspur/handlers/payouts.py`, lines 91 to 99. This code saves exchange rates, potentially related to the payout calculation discrepancy reported in the ticket.
- **E12** `console/src/i18n/index.tsx`, lines 2 to 17. This code handles internationalization (i18n) by translating strings based on locale and variables, unrelated to the currency discrepancy.

## Origin

- Repository: `ledger@02ef74f5e3a8`, commit `02ef74f5e3a8b2c3176cd909d7486a4e1019ce38`
- Model: `gemma3:4b`, digest `68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7`, seed 7, prompts of version 1
- Work: 15,758 tokens read and 1,717 written in 106.1 seconds, 22 tokens per second
- Search: `nomic-embed-text`, digest `0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f`, parameters `065b1965c990`
- Ticket: SHA-256 `88b182e5bcc64139ae84a3a6efb86593c38257174f070e19264ce84d718a7da6`
- Brief: SHA-256 `71ba135ced9fea7d1d2d5255a4d04b009b63f80b399532604b1125cd476d637b`, run `126b4bf56a804bdab60207c6dc503087`
