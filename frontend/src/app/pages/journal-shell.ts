import { Component, inject } from '@angular/core';
import { Session } from '../core/session';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { t } from '../core/i18n';

/** Tagebuch mit zwei Reitern: Einträge und Bestand (Reiter nur, wenn beide Funktionen eingeschaltet sind). */
@Component({
  selector: 'app-journal-shell',
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  template: `
    <h1>{{ tr(session.on('journal') ? 'jr.title' : 'st.title') }}</h1>
    @if (session.on('journal') && session.on('stock')) {
      <nav class="tabs" [attr.aria-label]="tr('jr.title')">
        <a routerLink="/tagebuch" routerLinkActive="on" [routerLinkActiveOptions]="{ exact: true }">{{ tr('st.tab_entries') }}</a>
        <a routerLink="/tagebuch/bestand" routerLinkActive="on">{{ tr('st.title') }}</a>
      </nav>
    }
    <router-outlet />
  `,
  styles: `
    h1 { font-size: 1.9rem; margin-bottom: 14px; }
    .tabs { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 18px; }
    .tabs a { padding: 8px 16px; min-height: 40px; display: inline-flex; align-items: center; border-radius: 999px; border: 1px solid var(--card-edge);
      background: var(--card); color: var(--muted); text-decoration: none; }
    .tabs a.on { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); font-weight: 700; }
  `,
})
export class JournalShell {
  protected readonly tr = t;
  session = inject(Session);
}
