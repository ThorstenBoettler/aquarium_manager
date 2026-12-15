import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { lang } from './i18n';
import { sensorCauseText, sensorTestText } from './sensor';
import { tempUnit } from './units';

describe('Sensorüberwachung: Texte', () => {
  const before = lang();
  const unit = tempUnit();
  beforeAll(() => { lang.set('de'); tempUnit.set('C'); });
  afterAll(() => { lang.set(before); tempUnit.set(unit); });

  it('nennt die Ursache, Unbekanntes neutral', () => {
    expect(sensorCauseText('offline')).toBe('Shelly offline');
    expect(sensorCauseText('read')).toBe('Fühler liefert keinen Wert');
    expect(sensorCauseText('xyz')).toBe('Ursache unbekannt');
    expect(sensorCauseText(null)).toBe('Ursache unbekannt');
  });

  it('fasst „Überwachung testen“ in einer Zeile zusammen', () => {
    expect(sensorTestText({
      ok: true, hints: [],
      direct: { ok: true, value: 24.94 }, temp: { ok: true, value: 24.9, age_s: 300 },
      online: { ok: true, value: true }, heartbeat: { ok: true, age_s: 9, value: 1234 },
    })).toBe('✓ 24,9 °C direkt vom Shelly · ioBroker 24,9 °C · online · Lebenszeichen vor 9 s');
    expect(sensorTestText({
      ok: false, hints: [],
      direct: { ok: false, value: null, error: 'Fühler nicht lesbar' }, heartbeat: { ok: false, age_s: 600 },
    })).toBe('✗ Shelly: Fühler nicht lesbar · Lebenszeichen vor 10 Min. (zu alt)');
  });

  it('ioBroker nicht erreichbar: keine Einzelfehler je Datenpunkt', () => {
    const text = sensorTestText({
      ok: false, hints: [], iobroker_error: 'ioBroker nicht erreichbar',
      temp: { ok: false, error: 'Datenpunkt nicht gefunden' }, online: { ok: false, error: 'Datenpunkt nicht gefunden' },
    });
    expect(text).toBe('✗ ioBroker nicht erreichbar');
  });

  it('rechnet in °F um', () => {
    tempUnit.set('F');
    expect(sensorTestText({ ok: true, hints: [], direct: { ok: true, value: 25 } })).toBe('✓ 77,0 °F direkt vom Shelly');
    tempUnit.set('C');
  });
});
