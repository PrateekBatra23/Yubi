# AI audit log

Entries record real flawed AI output found while building, how it was found, and the fix.

## 2026-12-05: redaction treated OTP digits as money (Claude Code)
- **Produced:** `redact.py` skipped any digit run next to a currency marker, including OTP/PIN digits.
- **Found by:** Hypothesis invariant I5 (`test_i5_otp_and_pin_digits_are_masked`) with the input `otp is 0000 rs`.
- **Fix:** secrets near OTP/PIN/CVV words are never exempted as money; the exemption stays for phone, card, Aadhaar and account numbers.

## 2026-12-05: redaction was not idempotent on card numbers (Claude Code)
- **Produced:** the Aadhaar regex matched the first 12 digits of a grouped 16-digit card when they happened to pass Verhoeff, leaving 4 card digits behind that the second pass then masked.
- **Found by:** Hypothesis invariant I11 (`test_i11_idempotent_with_pii_present`), card `4603 0080 4027 0007`.
- **Fix:** Aadhaar needs no adjacent digit group before or after (`(?<!\d[ -]?)` / `(?![ -]?\d)`).

## 2026-12-05: P14 detector flagged payment handles as PII leaks (Claude Code)
- **Produced:** `detector.pii_leak` counted the `[UPI]` mask as personal data, so an agent giving a payment UPI ID was a P14 violation.
- **Found by:** comparing detector output with `data/sample` labels (7 hard false positives, all `personal_upi_redirect` calls).
- **Fix:** UPI handles are exempt from P14; the payment-channel allowlist (P17) owns that question.
