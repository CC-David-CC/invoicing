import { expect, it } from 'vitest';
import { billingDate, validLocation, matchesBillingLocation, MAIN_LOCATION } from '../src/lib/locations.js';
import { invoiceFromQuote } from '../src/lib/doc.js';
import { docSpec, receiptSpec } from '../src/lib/pdf-spec.js';
import { captureReceipt } from '../src/lib/money.js';

const west = { id: 'west', name: 'West Office', address: 'Fixture US address', taxId: 'WEST',
  timeZone: 'America/Los_Angeles', currency: 'USD' };
const east = { id: 'east', name: 'East Office', address: 'Fixture Japan address', taxId: 'EAST',
  timeZone: 'Asia/Tokyo', currency: 'JPY' };
const settings = { business: { name: 'Main profile' } };

it('uses the issuer calendar for billing dates and matches local reporting scopes', () => {
  const instant = new Date('2026-09-01T03:00:00Z');
  expect(billingDate(west, instant)).toBe('2026-08-31');
  expect(billingDate(east, instant)).toBe('2026-09-01');
  expect(validLocation(east)).toBe(true);
  expect(validLocation({ ...east, timeZone: 'Asia/Missing' })).toBe(false);
  expect(matchesBillingLocation({ issuer: east }, west.id)).toBe(false);
  expect(matchesBillingLocation({ issuer: west }, MAIN_LOCATION)).toBe(false);
  expect(matchesBillingLocation({}, MAIN_LOCATION)).toBe(true);
});

it('keeps a converted quote and issued receipt linked to their original issuer and currency', () => {
  const invoice = invoiceFromQuote({ issuer: east, currency: 'JPY', items: [{ qty: 1, rate: 50000 }] },
    { id: 'i', number: 'INV-1', issueDate: '2026-09-01', dueDate: '2026-09-15' });
  expect(invoice.issuer).toEqual(east);
  expect(invoice.issuer).not.toBe(east);
  expect(docSpec(invoice, null, settings).biz.name).toBe('East Office');
  const payment = { amount: 20000, date: '2026-09-02', number: 'R-1' };
  payment.receiptSnapshot = captureReceipt(invoice, [payment]);
  const revised = { ...invoice, issuer: west, currency: 'USD', number: 'INV-2' };
  const receipt = receiptSpec(payment, revised, null, settings);
  expect(receipt.biz.name).toBe('East Office');
  expect(receipt.dates[1][1]).toBe('INV-1');
  expect(receipt.totals.map(row => row.value)).toEqual(['¥50,000', '¥20,000', '¥30,000']);
});
