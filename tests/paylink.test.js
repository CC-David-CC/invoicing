import { describe, it, expect } from 'vitest';
import { docPaymentInstructions } from '../src/lib/paylink.js';

describe('docPaymentInstructions', () => {
  const settings = { paymentInstructions: 'IBAN DE00 1234' };
  const invoice = (over = {}) => ({
    kind: 'invoice',
    number: 'INV-0012',
    currency: 'USD',
    status: 'sent',
    items: [{ qty: 1, rate: 100 }],
    payments: [],
    ...over,
  });

  it('treats a non-string from a restored backup as nothing to print', () => {
    // settings.paymentInstructions = {} made paperHTML throw on every invoice.
    expect(docPaymentInstructions({ paymentInstructions: {} }, invoice(), { paymentInstructions: [] })).toBe(null);
    expect(docPaymentInstructions(settings, invoice(), { paymentInstructions: 42 })).toBe('IBAN DE00 1234');
  });

  it('prints the global instructions while a balance is open', () => {
    expect(docPaymentInstructions(settings, invoice())).toBe('IBAN DE00 1234');
    expect(docPaymentInstructions(settings, invoice({ payments: [{ amount: 40 }] })))
      .toBe('IBAN DE00 1234');
  });

  it('prefers the client\'s own instructions', () => {
    expect(docPaymentInstructions(settings, invoice(), { paymentInstructions: 'Pay via ACME portal' }))
      .toBe('Pay via ACME portal');
    // An empty override inherits, exactly like the other billing defaults.
    expect(docPaymentInstructions(settings, invoice(), { paymentInstructions: '  ' }))
      .toBe('IBAN DE00 1234');
  });

  it('says nothing on settled or void invoices, estimates, or without any text', () => {
    expect(docPaymentInstructions(settings, invoice({ payments: [{ amount: 100 }] }))).toBeNull();
    expect(docPaymentInstructions(settings, invoice({ status: 'void' }))).toBeNull();
    expect(docPaymentInstructions(settings, { ...invoice(), kind: 'quote' })).toBeNull();
    expect(docPaymentInstructions({}, invoice())).toBeNull();
    expect(docPaymentInstructions(settings, null)).toBeNull();
  });
});
