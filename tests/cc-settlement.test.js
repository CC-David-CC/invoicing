import { describe, expect, it } from 'vitest';
import { paymentRows } from '../src/lib/acct-csv.js';
import { docStatus } from '../src/lib/doc.js';
import { docTotals, refundableTotal, validCcSettlement } from '../src/lib/money.js';
import { docSpec, receiptSpec } from '../src/lib/pdf-spec.js';
import { reportFor } from '../src/lib/reports.js';
import { paperHTML } from '../src/ui/paper.js';

const reference = 'transfer:' + 'a'.repeat(64);
const receipt = {
  date: '2026-03-10',
  number: 'CC-signed',
  amount: 80,
  ccSettlement: {
    reference, principal: '5000', transferPrincipal: '10000', payerFee: '10000', transferTime: 1773100800,
    payer: 'party:65e32d85-aea1-4b29-9ef7-3d3b04ed069b',
    recipient: 'user:9d33213e-e174-4c04-befd-3c12c03d4706',
  },
  receiptSnapshot: { currency: 'EUR', invoiceNumber: 'INV-12', total: 80, paid: 80, balance: 0 },
};
const invoice = {
  id: 'invoice-a', number: 'INV-12', kind: 'invoice', status: 'sent', currency: 'EUR',
  issueDate: '2026-02-01', dueDate: '2026-03-01', items: [{ name: 'Pump repair', qty: 1, rate: 80 }],
  payments: [receipt],
};
const settings = { business: {}, currency: 'EUR' };

describe('CodiCoin settlements', () => {
  it('clears receivables while excluding CodiCoin from the cash report and refund amount', () => {
    expect(docStatus(invoice, '2026-03-20')).toBe('paid');
    expect(docTotals(invoice)).toMatchObject({ paid: 80, ccApplied: 80, balance: 0 });
    expect(refundableTotal(invoice)).toBe(0);
    expect(paymentRows([invoice], [])).toEqual([]);
    const report = reportFor([invoice], [], { kind: 'year', year: 2026, index: 1 });
    expect(report.totals.EUR).toMatchObject({ collected: 0, outstanding: 0 });
  });

  it('presents tender, invoice value, reference and payer fee on the document and receipt', () => {
    expect(validCcSettlement(receipt.ccSettlement)).toBe(true);
    expect(validCcSettlement({ ...receipt.ccSettlement, principal: '10001' })).toBe(false);
    expect(paperHTML(invoice, null, settings)).toContain('CodiCoin applied');
    const paper = docSpec(invoice, null, settings);
    expect(paper.totals.some(t => t.label === 'CodiCoin applied')).toBe(true);
    const spec = receiptSpec(receipt, invoice, null, settings);
    expect(spec.amount.value).toBe('5,000 CC');
    expect(spec.amount.sub.join(' ')).toContain(reference);
    expect(spec.amount.sub.join(' ')).toContain('10,000 CC');
    expect(spec.totals.find(t => t.label === 'Applied to invoice').value).toContain('80.00');
  });
});
