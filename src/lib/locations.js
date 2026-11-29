import { todayISO } from './dates.js';
import { CURRENCIES } from './money.js';

const currencies = new Set(CURRENCIES.map(currency => currency.code));
const calendars = new Map();

export function validLocation(location) {
  return !!(location && typeof location.id === 'string' && /^[\w-]{1,64}$/.test(location.id) &&
    typeof location.name === 'string' && location.name.trim() && location.name.length <= 120 &&
    typeof location.address === 'string' && location.address.length <= 500 &&
    typeof location.taxId === 'string' && location.taxId.length <= 80 &&
    currencies.has(location.currency) && validTimeZone(location.timeZone));
}

function validTimeZone(zone) {
  if (typeof zone !== 'string' || zone.length > 80 || (zone !== 'UTC' && !zone.includes('/'))) return false;
  if (!calendars.has(zone)) {
    try {
      calendars.set(zone, new Intl.DateTimeFormat('en-CA', {
        timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit',
      }));
    } catch {
      return false;
    }
  }
  return true;
}

export function billingDate(location, instant = new Date()) {
  const zone = location?.timeZone;
  if (!validTimeZone(zone)) return todayISO(instant);
  const { year, month, day } = Object.fromEntries(calendars.get(zone).formatToParts(instant)
    .map(part => [part.type, part.value]));
  return `${year}-${month}-${day}`;
}

export function issuerSettings(settings, issuer) {
  if (!issuer) return settings;
  const { name, address, taxId } = issuer;
  return { ...settings, business: { ...settings.business, name, address, taxId } };
}

export const MAIN_LOCATION = '@main';

export function matchesBillingLocation(doc, locationId) {
  return !locationId || (locationId === MAIN_LOCATION ? !doc.issuer : doc.issuer?.id === locationId);
}
