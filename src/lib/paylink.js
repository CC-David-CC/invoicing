import { docTotals } from './money.js';

/**
 * The "how to pay" text printed on an invoice: the client's own payment
 * instructions when they have any, the global ones otherwise. Free-form,
 * because bank details differ by country (IBAN, sort code, routing…).
 *
 * Shown only on an invoice that still
 * asks for money. A settled or void invoice must not tell the client how
 * to send more, and an estimate is not a request for payment at all.
 */
export function docPaymentInstructions(settings, doc, client = null) {
  if (!doc || doc.kind !== 'invoice' || doc.status === 'void') return null;
  if (docTotals(doc).balance <= 0.005) return null;
  // A restored backup can carry anything here; a non-string is nothing to
  // print, not a reason for every invoice page to throw.
  const str = (v) => (typeof v === 'string' ? v : '').trim();
  const text = str(client?.paymentInstructions) || str(settings?.paymentInstructions);
  return text || null;
}
