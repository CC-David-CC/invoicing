import { describe, it, expect } from 'vitest';
import {
  reminderStage, daysLate, dayCount, reminderValues, lastReminder, reminderNote, reminders,
} from '../src/lib/reminders.js';

const TODAY = '2026-08-04';

const invoice = (over = {}) => ({
  kind: 'invoice',
  number: 'INV-0042',
  currency: 'USD',
  issueDate: '2026-06-20',
  dueDate: '2026-07-20',
  items: [{ qty: 1, rate: 1000 }],
  taxRate: 0,
  discountType: 'none',
  discountValue: 0,
  status: 'sent',
  payments: [],
  ...over,
});

describe('reminderStage', () => {
  it('is gentle before and on the due date', () => {
    expect(reminderStage(invoice({ dueDate: '2026-08-20' }), TODAY)).toBe('reminderUpcoming');
    expect(reminderStage(invoice({ dueDate: TODAY }), TODAY)).toBe('reminderUpcoming');
  });

  it('escalates the day after the due date and again at 30 days', () => {
    expect(reminderStage(invoice({ dueDate: '2026-08-03' }), TODAY)).toBe('reminderDue');
    expect(reminderStage(invoice({ dueDate: '2026-07-06' }), TODAY)).toBe('reminderDue');   // 29 days
    expect(reminderStage(invoice({ dueDate: '2026-07-05' }), TODAY)).toBe('reminderLate');  // 30 days
    expect(reminderStage(invoice({ dueDate: '2025-01-01' }), TODAY)).toBe('reminderLate');
  });

  it('treats a missing due date as not yet late', () => {
    expect(reminderStage(invoice({ dueDate: '' }), TODAY)).toBe('reminderUpcoming');
    expect(daysLate(invoice({ dueDate: '' }), TODAY)).toBe(0);
  });

});

describe('dayCount', () => {
  it('reads as prose in singular and plural', () => {
    expect(dayCount(1)).toBe('1 day');
    expect(dayCount(12)).toBe('12 days');
    expect(dayCount(0)).toBe('0 days');
  });
});

describe('reminderValues', () => {
  it('offers days overdue only when overdue, and time left only before due', () => {
    expect(reminderValues(invoice({ dueDate: '2026-08-03' }), TODAY)).toEqual({ days: '1 day', daysUntil: '' });
    expect(reminderValues(invoice({ dueDate: '2026-08-07' }), TODAY)).toEqual({ days: '', daysUntil: '3 days' });
    expect(reminderValues(invoice({ dueDate: TODAY }), TODAY)).toEqual({ days: '', daysUntil: '' });
  });
});

describe('reminder history', () => {
  const withReminders = (dates) => invoice({
    reminders: dates.map((date, i) => ({ id: `r${i}`, date, stage: 'reminderDue', how: 'mail', at: i })),
  });

  it('reads empty history safely', () => {
    expect(reminders(invoice())).toEqual([]);
    expect(reminders(invoice({ reminders: 'nope' }))).toEqual([]);
    expect(lastReminder(invoice())).toBe(null);
    expect(reminderNote(invoice(), TODAY)).toBe('Not reminded yet');
  });

  it('finds the latest reminder whatever order they are stored in', () => {
    expect(lastReminder(withReminders(['2026-07-01', '2026-08-01', '2026-07-15'])).date).toBe('2026-08-01');
  });

  it('distinguishes a first nudge from a third', () => {
    expect(reminderNote(withReminders([TODAY]), TODAY)).toBe('Reminded today');
    expect(reminderNote(withReminders(['2026-08-03']), TODAY)).toBe('Reminded yesterday');
    expect(reminderNote(withReminders(['2026-07-30']), TODAY)).toBe('Reminded 5 days ago');
    expect(reminderNote(withReminders(['2026-07-01', '2026-07-20', '2026-07-30']), TODAY))
      .toBe('Reminded 3×, last 5 days ago');
  });
});
