# Invoicing on WebOS

This isolated checkout imports src/invoicing and the root MIT license from HeyPuter/everything at 4942b165249ac1bec4109063cee242824877309e. Run npm ci, npm test -- --maxWorkers=2 --testTimeout=30000 and npm run build. The dependency lock and packaged notices accompany the source.

The .invoicebook file carries the app's versioned backup including invoices by year, client and item records, recurring rules, manual payments, refunds, trash, branding and linked document bytes. The native validator checks backups, followed by document identity, attachment path and byte checks. The WebOS viewer's mountFramedJsonProject supplies private per-document storage. The WebOS index.mjs entry and Files handle account revisions and guest lifetime. Manual recording, local receipts and PDF downloads operate in the browser. Email, public share pages and payment links belong to separate service work. Accounting and Expenses overlap bookkeeping and POS overlaps receipt handling.

## Physical phone replay

1. Open Office → Invoicing, create an invoice, enter a description and rate, then save. Mark it as sent to record its issued state and choose Record payment. Record a partial manual payment and verify the remaining balance.
2. Save as Review.invoicebook. Close, sign in afresh and reopen from My files. Check the payment receipt and balance. Record the balance payment, save and reopen to verify Paid.
3. Try Save as at an occupied name while an edit is pending. Verify the existing file stays intact and the edit can still be saved.
4. Under Anon create a separate invoice, save and reopen the temporary book. A new guest session should show neither the previous guest book nor the account file.
5. In a signed-in book, add two billing locations with different currencies and time zones. Issue a quote from each, convert a quote to an invoice, and check the issuer after saving and reopening. Filter Reports by location and verify each location’s currency and outstanding balance.
