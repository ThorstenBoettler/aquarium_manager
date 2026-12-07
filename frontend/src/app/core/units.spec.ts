import { describe, expect, it } from 'vitest';
import { dFromU, dU, fromU, setTempUnit, toU, uSym } from './units';
import { t } from './i18n';

describe('Temperatureinheit', () => {
  it('rechnet °C und °F um', () => {
    setTempUnit('F');
    expect(uSym()).toBe('°F');
    expect(toU(25)).toBeCloseTo(77);
    expect(fromU(77)).toBeCloseTo(25);
    expect(dU(0.5)).toBeCloseTo(0.9);
    expect(dFromU(0.9)).toBeCloseTo(0.5);
    expect(t('settings.zielwert_c')).toContain('°F');
    expect(t('unit.c')).toContain('°C');  // Auswahltext bleibt
    setTempUnit('C');
    expect(toU(25)).toBe(25);
    expect(t('settings.zielwert_c')).toContain('°C');
  });
});
