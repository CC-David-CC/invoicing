import { el } from '../ui/dom.js';
import { field, selectWrap } from '../ui/bits.js';
import { openModal } from '../ui/modal.js';
import { toast } from '../ui/toast.js';
import { store } from '../lib/store.js';
import { CURRENCIES } from '../lib/money.js';
import { validLocation } from '../lib/locations.js';
import { uid } from '../lib/util.js';

export function billingLocationsCard() {
  const list = el('div');
  const card = el('section.card.settings-card', {},
    el('h2.card-title', {}, 'Billing locations'),
    el('p.card-sub', {}, 'Set the issuer name, local dates, and default currency for each location.'),
    list,
    el('div.settings-save', {}, el('button.btn', { type: 'button', disabled: store.readOnly,
      onclick: () => edit() }, 'Add location')));

  function render() {
    list.replaceChildren(...(store.settings.locations ?? []).map(location => el('div.settings-save', {},
      el('div.grow', {}, el('strong', {}, location.name),
        el('div.card-sub', {}, `${location.currency} · ${location.timeZone}`)),
      el('button.btn', { type: 'button', disabled: store.readOnly, 'aria-label': `Edit ${location.name}`,
        onclick: () => edit(location) }, 'Edit'))));
  }

  function edit(location = null) {
    const name = el('input.input', { value: location?.name || '', required: true, maxlength: 120 });
    const address = el('textarea.textarea', { value: location?.address || '', rows: 2, maxlength: 500 });
    const taxId = el('input.input', { value: location?.taxId || '', maxlength: 80 });
    const zones = new Set(['UTC', ...Intl.supportedValuesOf('timeZone')]);
    if (location?.timeZone) zones.add(location.timeZone);
    const zone = el('select.select', {}, [...zones].map(value => el('option', {
      value, selected: value === (location?.timeZone ?? 'UTC'),
    }, value.replaceAll('_', ' '))));
    const curr = el('select.select', {}, CURRENCIES.map(({ code }) => el('option', {
      value: code, selected: code === (location?.currency ?? store.settings.currency),
    }, code)));
    const submit = el('button.btn.btn-primary', { type: 'submit' }, 'Save location');
    const form = el('form.modal-body', { onsubmit: async event => {
      event.preventDefault();
      const next = {
        id: location?.id ?? uid(), name: name.value.trim(), address: address.value.trim(),
        taxId: taxId.value.trim(), currency: curr.value, timeZone: zone.value,
      };
      if (!validLocation(next)) {
        toast('Enter a valid location name, currency, and time zone.', { icon: 'alert' });
        return;
      }
      const locations = store.settings.locations ?? [];
      submit.disabled = true;
      modal.lock('Saving billing location');
      try {
        await store.updateSettings({ locations: location
          ? locations.map(item => item.id === location.id ? next : item) : [...locations, next] });
        render();
        modal.lock(null);
        modal.close();
      } catch (error) {
        console.error(error);
        toast('Could not save the billing location.', { icon: 'alert' });
        modal.lock(null);
        submit.disabled = false;
      }
    } },
    field('Issuer name', name), field('Address', address), field('Tax ID', taxId),
    el('div.field-grid', {}, field('Currency', selectWrap(curr)), field('Time zone', selectWrap(zone))), submit);
    const modal = openModal({ title: location ? 'Edit billing location' : 'Add billing location', content: form });
  }
  render();
  return card;
}
