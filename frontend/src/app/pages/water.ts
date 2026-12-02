import { Component } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';

@Component({
  selector: 'app-water',
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  template: `
    <h1>Wasser</h1>
    <nav class="tabs" aria-label="Wasser">
      <a routerLink="/wasser" routerLinkActive="on" [routerLinkActiveOptions]="{ exact: true }">Werte</a>
      <a routerLink="/wasser/wechsel" routerLinkActive="on">Wasserwechsel</a>
      <a routerLink="/wasser/parameter" routerLinkActive="on">Parameter</a>
    </nav>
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
export class WaterPage {}
