import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { de } from './de';
import { en } from './en';

/** Alle .ts-Quelldateien der App außer Wörterbüchern und Tests. */
function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = join(dir, e.name);
    if (e.isDirectory()) return e.name === 'i18n' ? [] : sources(p);
    return e.name.endsWith('.ts') && !e.name.endsWith('.spec.ts') ? [p] : [];
  });
}

const ROOT = join(process.cwd(), 'src', 'app');
const NAMESPACES = new Set(Object.keys(de).map((k) => k.split('.')[0]));

/** Zeichenketten im Code, die wie Übersetzungsschlüssel aussehen in einfachen Anführungszeichen oder Backticks (Namensraum aus de.ts, z. B. 'period.month'). */
function usedKeys(): { file: string; key: string }[] {
  const out: { file: string; key: string }[] = [];
  for (const file of sources(ROOT)) {
    for (const m of readFileSync(file, 'utf8').matchAll(/['`]([a-z][a-z0-9_]*\.[a-z0-9_.]*)['`]/g)) {
      if (NAMESPACES.has(m[1].split('.')[0])) out.push({ file: file.slice(ROOT.length + 1), key: m[1] });
    }
  }
  return out;
}

describe('Übersetzungsschlüssel im Code', () => {
  const used = usedKeys();

  it('findet Schlüssel im Quellcode', () => {
    expect(used.length).toBeGreaterThan(100);
  });

  it('jeder verwendete Schlüssel steht in de und en', () => {
    // Endet ein Schlüssel auf "." oder "_", wird er im Code ergänzt (z. B. 'sup.cat.' + cat): dann muss es passende Schlüssel geben.
    const missing = (dict: Record<string, string>) => used
      .filter(({ key }) => (/[._]$/.test(key) ? !Object.keys(dict).some((k) => k.startsWith(key)) : !(key in dict)))
      .map(({ file, key }) => `${file}: ${key}`);
    expect(missing(de)).toEqual([]);
    expect(missing(en)).toEqual([]);
  });

  it('keine leeren Übersetzungen', () => {
    const empty = [...Object.entries(de), ...Object.entries(en)].filter(([, v]) => !v.trim()).map(([k]) => k);
    expect(empty).toEqual([]);
  });
});
