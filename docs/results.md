# Results

Model: `gemini-3.6-flash` - prompt: `extract_v2` - prices read on VERIFY-AND-FILL-IN-DATE (input $0.75/1M, output $3.75/1M, thinking counted as output).

## 1. One row per registration

| Registration | Decision | Reasons | Warnings | Matches | Requests | Tokens (in/out) | Cost USD |
|---|---|---|---|---|---|---|---|
| REG-001 | rejected | BANK_NAME_MISMATCH | - | - | 3 | 1825/2251 | 0.009810 |
| REG-002 | rejected | CR_INVALID | - | - | 3 | 1783/2561 | 0.010941 |
| REG-003 | rejected | TAX_ID_INVALID | - | - | 3 | 1639/1867 | 0.008230 |
| REG-004 | rejected | DUPLICATE_TAX_ID | - | R9a:V-10027 | 4 | 1772/1789 | 0.008038 |
| REG-005 | rejected | MISSING_FIELD:bank_name, MISSING_FIELD:iban | - | - | 6 | 1687/1193 | 0.005739 |
| REG-006 | error | ClientError | - | - | 4 | 0/0 | 0.000000 |
| REG-007 | error | ClientError | - | - | 4 | 0/0 | 0.000000 |
| REG-008 | rejected | VENDOR_BLOCKED | - | R9c:V-10088 | 3 | 1727/1323 | 0.006256 |
| REG-009 | error | ClientError | - | - | 4 | 0/0 | 0.000000 |
| REG-010 | error | ClientError | - | - | 4 | 0/0 | 0.000000 |
| REG-011 | error | ClientError | - | - | 4 | 0/0 | 0.000000 |
| REG-012 | error | ClientError | - | - | 4 | 0/0 | 0.000000 |
| REG-013 | error | ClientError | - | - | 4 | 0/0 | 0.000000 |
| REG-014 | error | ClientError | - | - | 4 | 0/0 | 0.000000 |
| REG-015 | error | ClientError | - | - | 4 | 0/0 | 0.000000 |
| REG-016 | error | ClientError | - | - | 4 | 0/0 | 0.000000 |
| REG-017 | error | ClientError | - | - | 4 | 0/0 | 0.000000 |
| REG-018 | error | ClientError | - | - | 4 | 0/0 | 0.000000 |
| REG-019 | error | ClientError | - | - | 4 | 0/0 | 0.000000 |
| REG-020 | error | ClientError | - | - | 7 | 987/2057 | 0.008454 |

## 2. Run totals

- Requests needed for 20 registrations: 81 (real API requests in the last run: 69, replayed from cache: 12)
- Tokens: 11420 input, 13041 output (thinking included)
- Estimated cost: $0.057469 = 2.8734 EGP (1 USD = 50.00 EGP)
- Monthly estimate for 40 registrations at paid-tier prices: $0.1149 = 5.75 EGP

## 3. Prompt changes (extract_v1 -> extract_v2)

_Fill in after the real run: 3 cases where extract_v1 got something wrong, what the model returned, and what you changed in the prompt or the code._
