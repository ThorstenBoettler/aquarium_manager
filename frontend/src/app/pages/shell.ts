import { Component, DestroyRef, ElementRef, computed, effect, inject, signal, viewChild } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { NavItem, navActive, splitNav, visibleNav } from '../core/features';
import { t, I18n } from '../core/i18n';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { EMPTY, filter, tap } from 'rxjs';
import { ApiService } from '../core/api';
import { Connection } from '../core/connection';
import { ReminderStore } from '../core/reminders';
import { poll } from '../core/poll';
import { Session, ThemeService, loadAuthStatus } from '../core/session';
import { UpdateStore } from '../core/updates';
import { NgTemplateOutlet } from '@angular/common';

/** So oft (und beim Zurückkommen in die App, wenn länger her) wird der Anmeldestatus neu geholt. */
const AUTH_RECHECK_MS = 60_000;

@Component({
  selector: 'app-shell',
  imports: [RouterOutlet, RouterLink, RouterLinkActive, NgTemplateOutlet],
  template: `
    <div class="layout">
      <nav [attr.aria-label]="tr('shell.hauptnavigation')">
        <a class="brand" routerLink="/">
          <svg viewBox="0 0 64 64" aria-hidden="true"><path d="M6 36c7-7 14-7 21 0s14 7 21 0 7-4 10-3v21H6z" fill="currentColor" /></svg>
          <span>{{ api.title() }}</span>
        </a>
        <!-- Bildschirm: alle Seiten in der Seitenleiste -->
        <ul class="full">
          @for (item of items(); track item.path) {
            <li><ng-container *ngTemplateOutlet="link; context: { $implicit: item }" /></li>
          }
        </ul>
        <!-- Handy: 4 Seiten in der Leiste, der Rest unter „Mehr“ -->
        <ul class="bar">
          @for (item of nav().main; track item.path) {
            <li><ng-container *ngTemplateOutlet="link; context: { $implicit: item }" /></li>
          }
          @if (nav().more.length) {
            <li>
              <button #moreBtn type="button" class="morebtn" [class.active]="moreActive() || moreOpen()" (click)="toggleMore()"
                [attr.aria-expanded]="moreOpen()" aria-controls="more-menu" aria-haspopup="true">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16M4 12h16M4 18h16" /></svg>
                <span>{{ tr('nav.more') }}</span>
                @if (moreBadge(); as b) { <b class="badge" [class.warn]="b.warn" [attr.title]="b.title">{{ b.n }}</b> }
              </button>
            </li>
          }
        </ul>
        @if (moreOpen()) {
          <div class="backdrop" (click)="closeMore()" aria-hidden="true"></div>
          <div id="more-menu" class="more" role="dialog" [attr.aria-label]="tr('nav.more_menu')" (keydown.escape)="closeMore(true)">
            <ul>
              @for (item of nav().more; track item.path) {
                <li><ng-container *ngTemplateOutlet="link; context: { $implicit: item }" /></li>
              }
            </ul>
          </div>
        }
        <ng-template #link let-item>
          <a [routerLink]="item.path" routerLinkActive="active" [routerLinkActiveOptions]="{ exact: item.path === '/' }">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path [attr.d]="item.icon" /></svg>
            <span>{{ tr(item.label) }}</span>
            @if (badge(item.path); as b) { <b class="badge" [class.warn]="b.warn" [attr.title]="b.title">{{ b.n }}</b> }
          </a>
        </ng-template>
        <div class="tools">
          <button type="button" class="langbtn" (click)="i18n.cycle()" [attr.aria-label]="tr('shell.language')" [title]="tr('shell.language')">{{ i18n.lang().toUpperCase() }}</button>
          <button type="button" (click)="theme.toggle()" [attr.aria-label]="theme.mode() === 'dark' ? tr('shell.light') : tr('shell.dark')">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z" /></svg>
          </button>
          @if (session.user(); as u) {
            <button type="button" (click)="logout()" [attr.aria-label]="tr('auth.abmelden_als', { u: u.username })" [title]="tr('auth.abmelden_als', { u: u.username })">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10 4H5v16h5M15 8l4 4-4 4M19 12H9" /></svg>
            </button>
          } @else if (session.isGuest()) {
            <button type="button" (click)="login()" [attr.aria-label]="tr('login.anmelden')" [title]="tr('login.anmelden')">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 4h5v16h-5M9 8l4 4-4 4M13 12H3" /></svg>
            </button>
          }
        </div>
      </nav>
      <main>
        @if (conn.down()) {
          <p class="offline" role="status">{{ tr('shell.keine_verbindung_zum_server') }} <button type="button" (click)="reload()">{{ tr('shell.neu_laden') }}</button></p>
        }
        @if (session.isGuest()) {
          <!-- Gastzugang: Ohne diesen Hinweis fehlen Knöpfe scheinbar grundlos (z. B. auf einem Tablet, dessen Anmeldung weg ist) -->
          <p class="guest" role="status">
            <span>{{ tr('shell.gast_banner') }}</span>
            <a routerLink="/login">{{ tr('login.anmelden') }}</a>
          </p>
        }
        @if (session.isAdmin() && updates.banner(); as u) {
          <p class="update" role="status">
            <span>{{ tr('update.banner', { v: u.latest, c: u.current }) }}</span>
            @if (u.url) { <a [href]="u.url" target="_blank" rel="noopener">{{ tr('update.ansehen') }}</a> }
            <a routerLink="/einstellungen" [queryParams]="{ bereich: 'system' }">{{ tr('update.anleitung') }}</a>
            <button type="button" (click)="updates.dismiss()" [attr.aria-label]="tr('update.ausblenden')" [title]="tr('update.ausblenden')">✕</button>
          </p>
        }
        <router-outlet />
      </main>
    </div>
  `,
  styles: `
    .layout { min-height: 100dvh; display: grid; grid-template-columns: 220px 1fr; }
    nav { position: sticky; top: 0; height: 100dvh; display: flex; flex-direction: column; gap: 28px; padding: 28px 16px;
      border-right: 1px solid var(--card-edge); }
    .brand { display: flex; align-items: center; gap: 10px; color: var(--text); text-decoration: none;
      font-family: var(--font-display); font-weight: 700; font-size: 1.35rem; padding: 0 10px; }
    .brand svg { width: 30px; color: var(--accent); }
    ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 4px; }
    .bar, .more, .backdrop { display: none; }
    .badge { position: absolute; top: 6px; right: 8px; min-width: 18px; height: 18px; padding: 0 5px; border-radius: 9px; background: var(--alarm);
      color: #1a0705; font-size: 0.7rem; font-weight: 700; display: grid; place-items: center; }
    .badge.warn { background: var(--warn); }
    li a, .morebtn { position: relative; display: flex; align-items: center; gap: 12px; padding: 12px; border-radius: 14px; color: var(--muted);
      text-decoration: none; font-weight: 500; }
    li a svg, .morebtn svg, .tools svg { width: 22px; height: 22px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
    li a:hover, .morebtn:hover { color: var(--text); }
    li a.active { color: var(--text); background: var(--card); box-shadow: inset 3px 0 0 var(--accent); }
    .tools { margin-top: auto; display: flex; gap: 8px; padding: 0 8px; }
    .tools button { background: var(--card); border: 1px solid var(--card-edge); color: var(--muted); border-radius: 12px;
      width: 44px; height: 44px; padding: 0; appearance: none; -webkit-appearance: none;
      display: inline-flex; align-items: center; justify-content: center; }
    .tools .langbtn { font-size: 0.8rem; font-weight: 700; letter-spacing: 0.04em; }
    .tools button svg { display: block; flex: none; margin: 0; }
    .tools button:hover { color: var(--text); }
    .offline { margin: 0 0 16px; padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); }
    .offline button { margin-left: 8px; background: none; border: 0; color: var(--accent); text-decoration: underline; padding: 4px; min-height: 32px; }
    .guest { margin: 0 0 16px; padding: 10px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--warn);
      display: flex; flex-wrap: wrap; align-items: center; gap: 6px 16px; max-width: 820px; }
    .guest span { flex: 1 1 260px; }
    .guest a { color: var(--accent); font-weight: 600; padding: 6px 0; }
    .update { margin: 0 0 16px; padding: 10px 12px 10px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--accent);
      display: flex; flex-wrap: wrap; align-items: center; gap: 6px 16px; max-width: 820px; }
    .update span { flex: 1 1 260px; }
    .update a { color: var(--accent); }
    .update button { background: none; border: 0; color: var(--muted); min-width: 36px; min-height: 36px; font-size: 1rem; }
    main { padding: 32px clamp(16px, 3vw, 40px) 48px; min-width: 0; }

    @media (max-width: 860px) {
      .layout { grid-template-columns: 1fr; }
      nav { position: fixed; inset: auto 0 0 0; height: auto; flex-direction: row; align-items: center; z-index: 10;
        padding: 6px 8px calc(6px + env(safe-area-inset-bottom)); gap: 4px; border-right: 0; border-top: 1px solid var(--card-edge);
        background: var(--abyss); }
      .brand { display: none; }
      .tools { position: fixed; top: calc(10px + env(safe-area-inset-top)); right: 14px; z-index: 11; margin: 0; flex-direction: row; gap: 8px; }
      .tools button { width: 40px; height: 40px; background: var(--abyss); }
      .full { display: none; }
      .bar { display: grid; position: relative; z-index: 11; flex: 1; grid-auto-flow: column; grid-auto-columns: 1fr; gap: 2px; }
      .bar li a, .morebtn { flex-direction: column; gap: 2px; font-size: 0.75rem; padding: 8px 4px; width: 100%; min-height: 52px; justify-content: center; }
      .morebtn { background: none; border: 0; font: inherit; font-size: 0.75rem; appearance: none; -webkit-appearance: none; }
      li { min-width: 0; }
      .bar li a span, .morebtn span { max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .bar li a.active, .morebtn.active { box-shadow: none; color: var(--accent); background: transparent; }
      .bar .badge { right: calc(50% - 22px); top: 2px; }
      .backdrop { display: block; position: fixed; inset: 0; z-index: 9; background: rgb(0 0 0 / 0.35); }
      .more { display: block; position: fixed; z-index: 10; left: 8px; right: 8px; bottom: calc(72px + env(safe-area-inset-bottom));
        padding: 10px; border-radius: 18px; background: var(--abyss); border: 1px solid var(--card-edge);
        box-shadow: 0 12px 40px rgb(0 0 0 / 0.35); max-height: calc(100dvh - 140px); overflow-y: auto; }
      .more ul { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; }
      .more li a { flex-direction: column; gap: 6px; padding: 14px 4px; font-size: 0.8rem; text-align: center; background: var(--card); }
      .more li a.active { box-shadow: inset 0 0 0 1px var(--accent); color: var(--accent); }
      .more .badge { right: 10px; top: 8px; }
      main { padding: 60px 14px calc(96px + env(safe-area-inset-bottom)); }
    }
  `,
})
export class Shell {
  protected readonly tr = t;
  protected readonly i18n = inject(I18n);
  api = inject(ApiService);
  theme = inject(ThemeService);
  session = inject(Session);
  reminders = inject(ReminderStore);
  conn = inject(Connection);
  private destroyRef = inject(DestroyRef);
  private router = inject(Router);

  private allItems: NavItem[] = [
    { path: '/', label: 'nav.overview', icon: 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z' },
    { path: '/verlauf', label: 'nav.history', icon: 'M3 17l5-6 4 4 8-9' },
    { path: '/steuerung', label: 'nav.control', icon: 'M5 6h14M5 12h14M5 18h14M9 4v4M15 10v4M8 16v4' },
    { path: '/zeitplaene', label: 'nav.schedules', icon: 'M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 8v4l3 2' },
    { path: '/strom', label: 'nav.costs', icon: 'M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM14.6 9.4a3.2 3.2 0 0 0-2.6-1.3c-1.8 0-3.2 1.4-3.2 3.9s1.4 3.9 3.2 3.9a3.2 3.2 0 0 0 2.6-1.3M7.8 11h5M7.8 13h5' },
    { path: '/vorrat', label: 'nav.supplies', feature: 'supplies', icon: 'M7 3h10v4H7zM6 7h12l-1 14H7zM9 12h6M9 16h6' },
    { path: '/tagebuch', label: 'nav.journal', feature: 'journal', icon: 'M6 3h11a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM4 17a2 2 0 0 1 2-2h12M9 7h5' },
    { path: '/wartung', label: 'nav.maintenance', feature: 'maintenance', icon: 'M14.7 6.3a4 4 0 0 0-5.4 5.1L4 16.7 7.3 20l5.3-5.3a4 4 0 0 0 5.1-5.4l-2.6 2.6-2.4-.6-.6-2.4z' },
    { path: '/protokoll', label: 'nav.log', icon: 'M5 4h14v16H5zM9 9h6M9 13h6M9 17h3' },
    { path: '/wasser', label: 'nav.water', icon: 'M12 3c3.5 4.5 6 7.5 6 11a6 6 0 0 1-12 0c0-3.5 2.5-6.5 6-11z' },
    { path: '/einstellungen', label: 'nav.settings', icon: 'M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6' },
  ];

  /** Menü ohne ausgeschaltete Funktionen. Tagebuch aus, Bestand an: Der Bestand bekommt den Menüpunkt des Tagebuchs. */
  items = computed(() => visibleNav(this.allItems, (f) => this.session.on(f)));
  /** Handy: Leiste und „Mehr“. */
  nav = computed(() => splitNav(this.items()));

  updates = inject(UpdateStore);

  moreOpen = signal(false);
  private url = signal(this.router.url);
  private moreBtn = viewChild<ElementRef<HTMLButtonElement>>('moreBtn');
  private host = inject<ElementRef<HTMLElement>>(ElementRef);
  /** „Mehr“ hervorheben, wenn die offene Seite dort liegt. */
  moreActive = computed(() => this.nav().more.some((i) => navActive(this.url(), i.path)));

  /** Abzeichen je Menüpunkt: überfällige Messungen, überfällige Wartung (rot), knapper Vorrat (gelb). */
  badge(path: string): { n: number; warn: boolean; title: string } | null {
    const r = this.reminders;
    if (path === '/wasser' && r.overdue() > 0) return { n: r.overdue(), warn: false, title: t('nav.overdue', { n: r.overdue() }) };
    if (path === '/wartung' && r.overdueMaintenance() > 0) return { n: r.overdueMaintenance(), warn: false, title: t('nav.overdue', { n: r.overdueMaintenance() }) };
    if (path === '/vorrat' && r.lowSupplies() > 0) return { n: r.lowSupplies(), warn: true, title: t('sup.badge_low') };
    return null;
  }

  /** Summe der Abzeichen unter „Mehr“; rot, sobald eines davon rot ist. */
  moreBadge = computed(() => {
    const bs = this.nav().more.map((i) => this.badge(i.path)).filter((b) => b !== null);
    if (!bs.length) return null;
    return { n: bs.reduce((a, b) => a + b.n, 0), warn: bs.every((b) => b.warn), title: bs.map((b) => b.title).join(' · ') };
  });

  constructor() {
    this.reminders.watch(this.destroyRef);
    // Anmeldestatus nachziehen, solange die App offen ist und sobald sie wieder in den Vordergrund kommt (Handy/Tablet
    // holen eine Home-Bildschirm-App oft nach Stunden zurück, ohne neu zu laden): Ging die erste Abfrage beim Start ins
    // Leere, fehlte sonst bis zum Neuladen die Rolle und damit jeder Knopf; eine nicht mehr gültige Anmeldung führt zur
    // Anmeldeseite, geänderte Rolle oder Funktionsschalter greifen ohne Neuladen.
    poll(this.destroyRef, AUTH_RECHECK_MS, () => Date.now() - this.session.checkedAt < AUTH_RECHECK_MS / 2 ? EMPTY
      : loadAuthStatus(this.api, this.session).pipe(tap((s) => {
        if (s.stale || !s.authenticated) this.router.navigateByUrl('/login');
        else if (s.user?.must_change_password) this.router.navigateByUrl('/passwort');
      })));
    effect(() => { if (this.session.isAdmin()) this.updates.loadOnce(); });
    this.router.events.pipe(filter((e) => e instanceof NavigationEnd), takeUntilDestroyed()).subscribe((e) => {
      this.url.set(e.urlAfterRedirects);
      this.moreOpen.set(false);
    });
  }

  toggleMore() {
    if (this.moreOpen()) { this.closeMore(); return; }
    this.moreOpen.set(true);
    // Fokus auf den ersten Eintrag, damit Tastatur und Screenreader im Menü landen
    setTimeout(() => this.host.nativeElement.querySelector<HTMLElement>('#more-menu a')?.focus());
  }

  closeMore(refocus = false) {
    this.moreOpen.set(false);
    if (refocus) this.moreBtn()?.nativeElement.focus();
  }

  reload() { location.reload(); }

  login() { this.router.navigateByUrl('/login'); }

  logout() {
    // Token serverseitig widerrufen; auch ohne Antwort (offline) lokal abmelden
    const token = this.session.token();
    if (token) this.api.logout(token).subscribe({ error: () => undefined });
    this.session.setToken(null);
    this.router.navigateByUrl('/login');
  }
}
