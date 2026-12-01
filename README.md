# Invoicing for WebOS

Prepare quotes and invoices, record payments, and view receipts. Open **Office → Invoicing**. Print or download a PDF for manual delivery.

Save an editable `.invoicebook` project in **My files** and reopen it from Files. Anon books are temporary within the guest session.

Use **Settings → Billing locations** to set up issuers with their own currencies and time zones. Choose the location on a quote or invoice. Filter invoice lists and reports by billing location. Receipts keep the issuer and totals recorded when they were issued.

With Node 24.22.3, run `npm ci`, `npm test -- --maxWorkers=2`, and `npm run build`. The JavaScript editor mounts in the WebOS Desktop document host. [Integration and review notes](WEBOS.md)

[Original HeyPuter source revision](https://github.com/HeyPuter/everything/tree/4942b165249ac1bec4109063cee242824877309e/src/invoicing) · [MIT license](LICENSE) · [Third-party notices](public/legal)

Signed-in books can generate their editable project from WebOS PostgreSQL. A business manager can connect approved Time Tracking work to a customer in a saved invoice book. The app creates a draft for review and shows delivery receipts tied to an accepted Files revision. See [database structure and verification](server/POSTGRES.md).
