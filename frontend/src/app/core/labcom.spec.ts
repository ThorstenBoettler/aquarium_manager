import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { LabcomParameter, LabcomStatus } from './api';
import { lang } from './i18n';
import { clock, labIssueText, labPreview, labScaleExample, labSource, labStatusText } from './labcom';

describe('Wasserwerte aus LabCom', () => {
  const before = lang();
  beforeAll(() => lang.set('de'));
  afterAll(() => lang.set(before));
  const noon = new Date(2026, 11, 22, 12, 5).getTime();
  const st: LabcomStatus = { enabled: true, account_name: 'Aquarium', interval_min: 15, ok: true, error: null, checked: Date.now(), success: Date.now() };
  const kh: LabcomParameter = { name: 'PL T-Alka', unit: 'mg/l CaCO3', value: 178.48, t: 1, issue: null, min: 142.784, max: 214.176, factors: { kh: 1 / 17.848, x: null } };
  const own = { parameter: 'PL T-Alka', limits: true, factor: null, scale: 1, under_zero: false };

  it('zeigt Uhrzeit, an anderen Tagen mit Datum', () => {
    expect(clock(noon, noon + 3_600_000)).toBe('12:05');
    expect(clock(noon, noon + 86_400_000)).toMatch(/^22\.12\.? 12:05$/);
  });

  it('beschreibt den Abruf', () => {
    expect(labStatusText({ ...st, enabled: false })).toBeNull();
    expect(labStatusText(st)?.text).toContain('LabCom (Aquarium): zuletzt abgerufen ');
    expect(labStatusText({ ...st, ok: null })).toEqual({ text: 'LabCom (Aquarium): noch nicht abgerufen', bad: false });
    expect(labStatusText({ ...st, ok: false, error: 'LabCom nicht erreichbar.', success: null })).toEqual({ text: 'LabCom (Aquarium): LabCom nicht erreichbar.', bad: true });
  });

  it('rechnet Messwert und Grenzwerte in die Einheit der App um', () => {
    const v = labPreview(kh, own, { key: 'kh', unit: '°dH', decimals: 1 }, () => 'heute');
    expect(v).toEqual({ value: '178 mg/l CaCO3 = 10,0 °dH, heute', range: '8,0–12,0 °dH', needsFactor: false });
    expect(labPreview({ ...kh, min: null, max: null }, own, { key: 'kh', unit: '°dH', decimals: 1 }, () => 'heute').range).toBe('');
  });

  it('zeigt am letzten Messwert, was der Skalierungsfaktor macht', () => {
    const target = { key: 'kh', unit: '°dH', decimals: 1 };
    expect(labScaleExample(kh, own, target)).toBe('');
    expect(labScaleExample(kh, { ...own, scale: 2 }, target)).toBe('aus 10,0 werden 20,0 °dH');
    expect(labScaleExample({ ...kh, value: null }, { ...own, scale: 2 }, target)).toBe('');
    expect(labScaleExample(kh, { ...own, scale: 2 }, { ...target, key: 'x' })).toBe('');
    expect(labPreview(kh, { ...own, scale: 2 }, target, () => 'heute').range).toBe('8,0–12,0 °dH');
  });

  it('verlangt einen Faktor, wenn die Einheit nicht passt', () => {
    const target = { key: 'x', unit: 'µS/cm', decimals: 0 };
    expect(labPreview(kh, own, target, () => 'heute').needsFactor).toBe(true);
    expect(labPreview(kh, { ...own, factor: 2 }, target, () => 'heute').needsFactor).toBe(false);
  });

  it('erklärt Messungen ohne brauchbaren Wert', () => {
    const v = { name: 'PL Nitrate', current: false, issue: 'over' as const, issue_t: 1, unit: 'mg/l', scale: 1, under: false };
    expect(labIssueText(v, () => 'heute')).toBe('Letzte Messung über dem Messbereich (heute)');
    expect(labIssueText({ ...v, issue: 'empty' }, () => '')).toBe('');
    expect(labIssueText(null, () => '')).toBe('');
    expect(labSource(v)).toBe('');
    expect(labSource({ ...v, current: true })).toBe(' · LabCom');
    expect(labSource({ ...v, current: true, under: true })).toBe(' · LabCom, unter dem Messbereich');
  });
});
