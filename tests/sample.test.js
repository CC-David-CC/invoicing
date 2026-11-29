import { describe, it, expect, beforeEach, vi } from 'vitest';
import { store, DEFAULT_SETTINGS } from '../src/lib/store.js';
import { sampleDataset, wipeSampleData } from '../src/lib/sample.js';

/* The same workspace fixture that backup.test.js uses, so the wipe can be
   exercised through the real store. */
const kv = new Map();
const files = new Map();
vi.mock('../src/lib/workspace.js', () => ({
  projectFiles: () => fixture.fs,
  projectSettings: () => fixture.kv,
  projectUser: () => fixture.auth.getUser(),
}));
const fixture = {
  auth: { getUser: async () => ({ username: 'test' }) },
  kv: {
    get: async (k) => (kv.has(k) ? kv.get(k) : null),
    set: async (k, v) => { kv.set(k, v); return true; },
  },
  fs: {
    read: async (path) => {
      if (!files.has(path)) {
        const err = new Error('not found');
        err.code = 'subject_does_not_exist';
        throw err;
      }
      return { text: async () => files.get(path) };
    },
    write: async (path, data) => { files.set(path, data); return { path }; },
    delete: async (path) => { files.delete(path); },
  },
};

beforeEach(() => {
  kv.clear();
  files.clear();
});

describe('wipeSampleData', () => {
  it('clears the sample project and keeps its theme and currency', async () => {
    await store.importAll({
      ...sampleDataset({ settings: { ...DEFAULT_SETTINGS } }),
      settings: {
        ...DEFAULT_SETTINGS, theme: 'dark', currency: 'EUR',
        sampleData: true, onboarded: true,
      },
    });
    expect(store.docs().length).toBeGreaterThan(0);
    await wipeSampleData(store);
    expect(store.docs()).toEqual([]);
    expect(store.clients).toEqual([]);
    expect(store.recurring).toEqual([]);
    expect(store.settings.sampleData).toBe(false);
    expect(store.settings.onboarded).toBe(false);
    expect(store.settings.theme).toBe('dark');
    expect(store.settings.currency).toBe('EUR');
  });
});
