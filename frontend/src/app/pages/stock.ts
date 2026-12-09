import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { ApiService, StockDetail, StockGroup, StockKind, StockList, StockTank, fmtEur } from '../core/api';
import { dtf, t, tl } from '../core/i18n';
import { Session } from '../core/session';
import { KIND_COLORS, KIND_ICONS, STOCK_KINDS, kindCount, kindLabel, misfitText, summaryText, valueOf } from '../core/stock';
import { ExportButton } from '../ui/export-button';
import { JournalPhotoView } from '../ui/journal-photo';
import { StockGroupForm } from '../ui/stock-group-form';

type Filter = StockKind | 'all' | 'archive';

/** Bestand: Übersicht als Kacheln mit Foto, gefiltert nach Typ, mit Zusammenfassung. */
@Component({
  selector: 'app-stock',
  imports: [RouterLink, ExportButton, JournalPhotoView, StockGroupForm],
  template: `
    <p class="muted intro">{{ tr(session.on('journal') ? 'st.intro' : 'st.intro_nojournal') }}</p>

    <div class="bar">
      @if (session.canEdit() && !adding()) { <button class="btn" type="button" (click)="adding.set(true)">{{ tr('st.add_group') }}</button> }
      <span class="push-right exports">
        <app-export-button path="stock" [label]="tr('st.export')" />
        <app-export-button path="stock-events" [label]="tr('st.export_events')" />
      </span>
    </div>

    @if (adding()) { <app-stock-group-form (saved)="created($event)" (cancelled)="adding.set(false)" /> }
    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }

    @if (list(); as l) {
      @if (summary()) { <p class="summary">{{ summary() }}</p> }
      @if (worth(); as w) {
        <p class="worth">{{ tr('st.worth') }} <b>{{ eur(w.value ?? 0) }}</b>
          @if (w.unpriced) { <span class="muted"> · {{ tr('st.worth_missing', { n: w.unpriced }) }}</span> }
        </p>
      }
      <div class="chips" role="group" [attr.aria-label]="tr('st.kind')">
        <button type="button" class="chip" [class.on]="filter() === 'all'" (click)="setFilter('all')">{{ tr('st.all') }}</button>
        @for (k of usedKinds(); track k) {
          <button type="button" class="chip" [class.on]="filter() === k" [style.--kc]="color(k)" (click)="setFilter(k)">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path [attr.d]="icon(k)" /></svg>{{ kindLabel(k) }} <small>{{ l.summary[k].groups }}</small>
          </button>
        }
        @if (archived().length) {
          <button type="button" class="chip" [class.on]="filter() === 'archive'" (click)="setFilter('archive')">{{ tr('st.archive') }} <small>{{ archived().length }}</small></button>
        }
      </div>

      <div class="tiles">
        @for (g of shown(); track g.id) {
          <a class="tile card" [routerLink]="['/tagebuch/bestand', g.id]" [style.--kc]="color(g.kind)" [class.gone]="g.archived">
            <div class="img">
              @if (g.photo) { <app-journal-photo [photoId]="g.photo" source="stock" [alt]="g.name" /> }
              @else { <svg class="ph" viewBox="0 0 24 24" aria-hidden="true"><path [attr.d]="icon(g.kind)" /></svg> }
              <b class="count" [attr.aria-label]="countLabel(g)">{{ g.count }}</b>
              @if (!g.archived && misfit(g); as m) {
                <span class="misfit" role="img" [attr.aria-label]="tr('st.misfit', { what: m })" [title]="tr('st.misfit', { what: m })">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 2 20h20L12 3zM12 10v4M12 17v.01" /></svg>
                </span>
              }
            </div>
            <div class="txt">
              <h3>{{ g.name }}</h3>
              @if (g.scientific) { <i class="muted sci">{{ g.scientific }}</i> }
              <span class="meta muted">
                {{ kindLabel(g.kind) }}
                @if (g.animals_active) { · {{ tr('st.n_animals', { n: g.animals_active }) }} }
                @if (g.archived) { · {{ tr('st.archived_on', { d: day(g.archived) }) }} }
              </span>
            </div>
          </a>
        } @empty {
          <p class="muted card empty">{{ l.groups.length ? tr('st.none_filtered') : tr('st.empty') }}</p>
        }
      </div>
    } @else if (!error()) {
      <p class="muted">{{ tr('st.loading') }}</p>
    }
  `,
  styles: `
    .intro { max-width: 62ch; margin: 0 0 16px; }
    .bar { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-bottom: 16px; }
    .exports { display: inline-flex; gap: 8px; flex-wrap: wrap; }
    .alert { padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); max-width: 820px; }
    .summary { font-family: var(--font-display); font-size: 1.25rem; font-weight: 600; margin: 0 0 12px; }
    .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 16px; }
    .chip { display: inline-flex; align-items: center; gap: 6px; background: transparent; border: 1px solid var(--card-edge); border-radius: 999px;
      padding: 4px 12px; min-height: 36px; color: var(--muted); font-size: 0.9rem; }
    .chip svg { width: 18px; height: 18px; fill: none; stroke: var(--kc, currentColor); stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
    .chip small { opacity: 0.7; }
    .chip.on { background: var(--accent); border-color: var(--accent); color: var(--accent-ink); font-weight: 700; }
    .chip.on svg { stroke: currentColor; }
    .tiles { display: grid; gap: 14px; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); }
    .tile { padding: 0; overflow: hidden; display: grid; grid-template-rows: auto 1fr; color: var(--text); text-decoration: none;
      border-top: 4px solid var(--kc); transition: transform 0.15s ease; }
    .tile:hover { transform: translateY(-2px); }
    .tile:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
    .tile.gone { opacity: 0.7; }
    .img { position: relative; aspect-ratio: 4 / 3; background: var(--deep); display: grid; place-items: center; }
    .img app-journal-photo { position: absolute; inset: 0; width: 100%; height: 100%; }
    .ph { width: 44%; height: 44%; fill: none; stroke: var(--kc); stroke-width: 1.3; stroke-linecap: round; stroke-linejoin: round; opacity: 0.85; }
    .count { position: absolute; right: 10px; bottom: 10px; min-width: 40px; height: 40px; padding: 0 10px; border-radius: 20px; display: grid; place-items: center;
      background: rgba(0, 0, 0, 0.62); color: #fff; font-size: 1.15rem; font-weight: 700; backdrop-filter: blur(4px); }
    .misfit { position: absolute; left: 10px; top: 10px; width: 34px; height: 34px; border-radius: 17px; display: grid; place-items: center;
      background: rgba(0, 0, 0, 0.62); backdrop-filter: blur(4px); }
    .misfit svg { width: 20px; height: 20px; fill: none; stroke: var(--warn); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
    .worth { margin: -6px 0 12px; font-size: 1rem; }
    .worth b { font-family: var(--font-display); font-size: 1.1rem; }
    .txt { padding: 10px 14px 14px; display: grid; gap: 2px; align-content: start; min-width: 0; }
    .txt h3 { margin: 0; font-size: 1.05rem; overflow-wrap: anywhere; }
    .sci { font-size: 0.88rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .meta { font-size: 0.82rem; margin-top: 4px; }
    .empty { grid-column: 1 / -1; padding: 18px; max-width: 820px; }
    @media (max-width: 560px) { .tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; } .txt { padding: 8px 10px 10px; } }
  `,
})
export class StockPage implements OnInit {
  protected readonly tr = t;
  protected readonly kindLabel = kindLabel;
  private api = inject(ApiService);
  private router = inject(Router);
  private route = inject(ActivatedRoute);
  session = inject(Session);

  list = signal<StockList | null>(null);
  error = signal('');
  adding = signal(false);
  filter = signal<Filter>('all');

  active = computed(() => (this.list()?.groups ?? []).filter((g) => !g.archived));
  archived = computed(() => (this.list()?.groups ?? []).filter((g) => g.archived));
  usedKinds = computed(() => STOCK_KINDS.filter((k) => (this.list()?.summary[k].groups ?? 0) > 0));
  shown = computed(() => {
    const f = this.filter();
    if (f === 'archive') return this.archived();
    return f === 'all' ? this.active() : this.active().filter((g) => g.kind === f);
  });
  summary = computed(() => {
    const l = this.list(), f = this.filter();
    return l ? summaryText(l, f === 'all' || f === 'archive' ? null : f) : '';
  });

  /** Wert des Besatzes (passend zum Filter); ausgeblendet, solange für keine Art ein Preis eingetragen ist, und im Archiv. */
  worth = computed(() => {
    const l = this.list(), f = this.filter();
    if (!l || f === 'archive' || valueOf(l).value === null) return null;
    return valueOf(l, f === 'all' ? null : f);
  });
  /** Aktuelle Beckentemperatur und letzter pH-Wert für den Abgleich mit den Steckbriefen */
  tank = signal<StockTank | null>(null);

  ngOnInit() {
    const f = this.route.snapshot.queryParamMap.get('typ');
    if (f && (STOCK_KINDS.includes(f as StockKind) || f === 'archive')) this.filter.set(f as Filter);
    this.load();
    this.api.stockTank().subscribe({ next: (t) => this.tank.set(t), error: () => this.tank.set(null) });
  }

  load() {
    this.api.stock().subscribe({
      next: (l) => { this.list.set(l); this.error.set(''); },
      error: () => this.error.set(tl('st.load_failed')),
    });
  }

  setFilter(f: Filter) {
    this.filter.set(f);
    this.router.navigate([], { queryParams: { typ: f === 'all' ? null : f }, replaceUrl: true });
  }

  created(g: StockDetail) {
    this.adding.set(false);
    this.router.navigate(['/tagebuch/bestand', g.id]);
  }

  color = (k: StockKind) => KIND_COLORS[k];
  icon = (k: StockKind) => KIND_ICONS[k];
  countLabel = (g: StockGroup) => kindCount(g.kind, g.count);
  misfit = (g: StockGroup) => misfitText(g, this.tank());
  eur = (n: number) => fmtEur(n);
  day = (ms: number) => dtf({ day: '2-digit', month: '2-digit', year: 'numeric' }).format(ms);
}
