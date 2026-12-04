# Invoicing for WebOS

Prepare quotes and invoices, record payments, and view receipts. Open **Management → Finance & Sales → Invoicing**. Print or download a PDF for manual delivery.

Signed in, use **New**, **Save** and **Open** in Invoicing to manage projects in your WebOS account. **Export** downloads an editable `.invoicebook`, and **Import** opens one from your device. You can also open an existing `.invoicebook` from **My files**. Anon books are temporary within the guest session.

Use **Settings → Billing locations** to set up issuers with their own currencies and time zones. Choose the location on a quote or invoice. Filter invoice lists and reports by billing location. Receipts keep the issuer and totals recorded when they were issued.

With Node 24.22.3, run `npm ci`, `npm test -- --maxWorkers=2`, and `npm run build`. The JavaScript editor mounts in the WebOS Desktop document host. [Integration and review notes](WEBOS.md)

[Original HeyPuter source revision](https://github.com/HeyPuter/everything/tree/4942b165249ac1bec4109063cee242824877309e/src/invoicing) · [MIT license](LICENSE) · [Third-party notices](public/legal)

PostgreSQL stores accepted invoice revisions and generates the editable project when requested. In **Time billing**, a business manager can choose a saved Time Tracking project or a named timesheet, connect a work project to a customer, and review the resulting draft. A manager can also connect a saved Accounting project so an issued invoice and each payment create separate journals. See [database structure and verification](server/POSTGRES.md).
