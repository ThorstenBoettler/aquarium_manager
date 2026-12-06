import { Component } from '@angular/core';
import { t } from '../core/i18n';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';

@Component({
  selector: 'app-water',
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  template: `
    <h1>{{ tr('costs.wasser') }}</h1>
    <nav class="tabs" [attr.aria-label]="tr('costs.wasser')">
      <a routerLink="/wasser" routerLinkActive="on" [routerLinkActiveOptions]="{ exact: true }">{{ tr('water.werte') }}</a>
      <a routerLink="/wasser/wechsel" routerLinkActive="on">{{ tr('water.wasserwechsel') }}</a>
      <a routerLink="/wasser/parameter" routerLinkActive="on">{{ tr('water.parameter') }}</a>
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
export class WaterPage {
  protected readonly tr = t;}
