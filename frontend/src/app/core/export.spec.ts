import { describe, expect, it } from 'vitest';
import { fileNameFrom } from './export';

describe('fileNameFrom', () => {
  it('liest den Dateinamen aus Content-Disposition', () => {
    expect(fileNameFrom('attachment; filename="aquarium-wasserwechsel-2026-12-06.csv"', 'x.csv')).toBe('aquarium-wasserwechsel-2026-12-06.csv');
    expect(fileNameFrom('attachment; filename=a.csv', 'x.csv')).toBe('a.csv');
  });
  it('nimmt sonst den Ersatznamen', () => {
    expect(fileNameFrom(null, 'x.csv')).toBe('x.csv');
  });
});
