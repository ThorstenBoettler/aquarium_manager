import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { WaStatus } from './api';
import { lang } from './i18n';
import { waStateText, waStatusText, waTarget, waTargetText } from './whatsapp';

describe('WhatsApp über OpenWA: Empfänger', () => {
  const before = lang();
  beforeAll(() => lang.set('de'));
  afterAll(() => lang.set(before));

  it('macht aus Nummern und Gruppen Chat-IDs wie der Server', () => {
    expect(waTarget('+49 171 1234567')).toEqual({ kind: 'phone', chat: '491711234567@c.us' });
    expect(waTarget('0049 (0)171/1234567')).toEqual({ kind: 'phone', chat: '491711234567@c.us' });
    expect(waTarget('491711234567@s.whatsapp.net')).toEqual({ kind: 'phone', chat: '491711234567@c.us' });
    expect(waTarget('120363000000000001@g.us')).toEqual({ kind: 'group', chat: '120363000000000001@g.us' });
    expect(waTarget('120363000000000001')).toEqual({ kind: 'group', chat: '120363000000000001@g.us' });
    expect(waTarget('491711234567-1600000000')).toEqual({ kind: 'group', chat: '491711234567-1600000000@g.us' });
    expect(waTarget('12345678901@lid')).toEqual({ kind: 'lid', chat: '12345678901@lid' });
    expect(waTarget('  ')).toBeNull();
  });

  it('erklärt falsche Eingaben', () => {
    expect(waTarget('0171 1234567')).toEqual({ error: 'wa.err_country' });
    expect(waTarget('https://chat.whatsapp.com/AbC')).toEqual({ error: 'wa.err_invite' });
    expect(waTarget('Thorsten')).toEqual({ error: 'wa.err_format' });
    expect(waTarget('+49 12')).toEqual({ error: 'wa.err_length' });
    expect(waTargetText('0171 1234567')).toEqual({ text: 'Bitte die Nummer mit Ländervorwahl eingeben, z. B. +49 171 1234567.', ok: false });
  });

  it('zeigt, wohin gesendet wird', () => {
    expect(waTargetText('+49 171 1234567')?.text).toBe('Wird gesendet an: Telefonnummer +491711234567');
    expect(waTargetText('120363000000000001@g.us', 'Aquarium-Alarm')?.text).toBe('Wird gesendet an: Gruppe „Aquarium-Alarm“');
  });
});

describe('WhatsApp über OpenWA: Zustand', () => {
  const before = lang();
  beforeAll(() => lang.set('de'));
  afterAll(() => lang.set(before));
  const base: WaStatus = {
    enabled: true, token: { set: true, source: 'app', hint: '…1234', other_host: false, unreadable: false },
    ok: true, kind: null, error: null, since: null, checked: 1, status: 'ready', status_text: 'verbunden',
    name: 'aquarium', phone: '4915100000000', queued: 0, sent_last_hour: 0, recent: [],
  };

  it('beschreibt die Verbindung', () => {
    expect(waStatusText({ ...base, enabled: false }, () => 'x')).toBeNull();
    expect(waStatusText(base, () => '20:41')).toEqual({ text: 'Verbunden („aquarium“ · +4915100000000), zuletzt geprüft 20:41', bad: false });
    expect(waStatusText({ ...base, ok: false, since: 1, error: 'Sitzung getrennt' }, () => '20:41'))
      .toEqual({ text: 'Gestört seit 20:41: Sitzung getrennt', bad: true });
    expect(waStatusText({ ...base, ok: null }, () => 'x')?.text).toBe('Noch nicht geprüft');
    expect(waStateText('sent')).toBe('angenommen');
    expect(waStateText('xyz')).toBe('fehlgeschlagen');
  });
});
