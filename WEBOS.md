# Invoicing on WebOS

This isolated checkout imports src/invoicing and the root MIT license from HeyPuter/everything at 4942b165249ac1bec4109063cee242824877309e. Run npm ci, npm test -- --maxWorkers=2 --testTimeout=30000 and npm run build. The dependency lock and packaged notices accompany the source.

The .invoicebook file carries the app's versioned backup including invoices by year, client and item records, recurring rules, manual payments, refunds, trash, branding and linked document bytes. The native validator checks backups, followed by document identity, attachment path and byte checks. The WebOS viewer's mountFramedJsonProject supplies private per-document storage. The WebOS index.mjs entry uses the shared document host and its account catalog client. Signed-in projects use the Invoicing codec, accepted revision checks and the account’s existing grants. Export regenerates the editable backup. Existing named My files projects and Anon temporary Files retain their normal Open flow. Manual recording, local receipts and PDF downloads operate in the browser. Email, public share pages and payment links belong to separate service work. Accounting and Expenses overlap bookkeeping and POS overlaps receipt handling.

The Time Tracking retirement hook removes an unused billing route when its source work project is removed. Approved events, pending reversals and posted delivery receipts retain their source and destination references. The billing consumer still requires the currently authorized owner-manager.

Retirement removes private invoice drafts and unused setup while preserving issued and paid editions, original attachments and posting receipts. Team recovery still requires a current project read grant. When an exhausted manager has approved Time Tracking or invoice-to-Accounting work awaiting delivery, the credit sweep defers retirement. The existing owner-manager delivers the work through the normal commands. The next sweep can then revoke the login and perform cleanup. A funded renewal still posts its normal credit charge while work is pending.

## Physical phone replay

1. Open Management → Finance & Sales → Invoicing, create an invoice, enter a description and rate, then save. Mark it as sent to record its issued state and choose Record payment. Record a partial manual payment and verify the remaining balance.
2. Save the project as Review. Close, sign in afresh and use Open in Invoicing. Check the payment receipt and balance. Record the balance payment, save and reopen to verify Paid. Use Export to download the editable book.
3. Open the same project in a second signed-in session. Save a change in the first session and try to save a different change in the second session. Verify the newer revision survives and the second edit can be saved as a separate project.
4. Under Anon create a separate invoice, save and reopen the temporary book. A new guest session should show neither the previous guest book nor the account file.
5. In a signed-in book, add two billing locations with different currencies and time zones. Issue a quote from each, convert a quote to an invoice, and check the issuer after saving and reopening. Filter Reports by location and verify each location’s currency and outstanding balance.
