import { Component, DestroyRef, OnInit, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { ApiService, RunningScene, Scene, SceneTargets } from '../core/api';
import { ControlStore } from '../core/controls';
import { t } from '../core/i18n';
import { actionsText, durationText, needsConfirm, remainingText, sceneIcon } from '../core/scenes';
import { Session } from '../core/session';

/** Szenen auf der Steuerungsseite: ein Tipp schaltet mehrere Geräte auf einmal. Nimmt die ganze Breite ein. */
@Component({
  selector: 'app-scenes-card',
  imports: [RouterLink],
  host: { '[class.hidden]': '!visible()' },
  template: `
    <section class="card">
      <div class="head">
        <h2>{{ tr('scn.title') }}</h2>
        @if (session.canEdit()) { <a routerLink="/szenen">{{ tr(scenes().length ? 'scn.manage' : 'scn.create_first') }}</a> }
      </div>
      @if (!scenes().length && loaded()) { <p class="muted small">{{ tr('scn.intro') }}</p> }
      <div class="tiles">
        @for (s of scenes(); track s.id) {
          @let act = running().get(s.id);
          <div class="tile" [class.active]="act">
            <button type="button" class="main" [disabled]="!session.canEdit() || store.busy().has('scene:' + s.id)"
                    [attr.aria-label]="tr('scn.run_aria', { name: s.name })" (click)="tap(s)">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path [attr.d]="icon(s.icon)" /></svg>
              <span class="txt">
                <strong>{{ s.name }}</strong>
                <span class="sub">
                  @if (act) { {{ tr('scn.remaining', { t: remaining(act.until) }) }} }
                  @else if (store.busy().has('scene:' + s.id)) { {{ tr('scn.running_now') }} }
                  @else if (s.duration_min) { {{ tr('scn.for_duration', { t: duration(s.duration_min) }) }} }
                  @else { {{ tr('scn.n_actions', { n: s.actions.length }) }} }
                </span>
              </span>
            </button>
            @if (confirming() === s.id) {
              <div class="confirm" role="alertdialog">
                <span>{{ tr('scn.confirm_off', { names: confirmNames(s) }) }}</span>
                <div class="row">
                  <button type="button" class="link" (click)="run(s)">{{ tr('scn.run') }}</button>
                  <button type="button" class="link muted" (click)="confirming.set(null)">{{ tr('control.abbrechen') }}</button>
                </div>
              </div>
            } @else if (act && session.canEdit()) {
              <button type="button" class="link stop" [disabled]="store.busy().has('scene:' + s.id)" (click)="stop(s)">{{ tr('scn.stop') }}</button>
            }
          </div>
        }
      </div>
    </section>
  `,
  styles: `
    :host { display: block; grid-column: 1 / -1; }
    :host(.hidden) { display: none; }
    .head { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; margin-bottom: 10px; }
    h2 { font-size: 1.1rem; margin: 0; }
    a { color: var(--accent); font-size: 0.9rem; }
    .small { font-size: 0.85rem; margin: 0 0 6px; }
    .tiles { display: grid; gap: 10px; grid-template-columns: repeat(auto-fill, minmax(min(100%, 140px), 1fr)); }
    .tile { border: 1px solid var(--card-edge); border-radius: 14px; display: grid; align-content: start; }
    .tile.active { border-color: var(--accent); background: color-mix(in srgb, var(--accent) 10%, transparent); }
    .main { display: flex; gap: 10px; align-items: center; text-align: left; background: none; border: 0; color: var(--text);
      padding: 12px; min-height: 64px; width: 100%; border-radius: 14px; }
    .main:disabled { cursor: default; color: var(--text); }
    .main:not(:disabled):active { background: rgba(127, 160, 170, 0.14); }
    svg { width: 28px; height: 28px; flex: none; fill: none; stroke: var(--accent); stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
    .txt { display: grid; line-height: 1.25; min-width: 0; }
    strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .sub { font-size: 0.8rem; color: var(--muted); }
    .active .sub { color: var(--accent); font-weight: 600; }
    .link { background: none; border: 0; padding: 0 12px 10px; color: var(--accent); text-align: left; min-height: 32px; }
    .link.muted { color: var(--muted); }
    .stop { color: var(--alarm); }
    .confirm { padding: 0 12px 6px; font-size: 0.85rem; display: grid; gap: 2px; }
    .confirm .row { display: flex; gap: 4px; }
    .confirm .link { padding: 4px 12px 4px 0; }
  `,
})
export class ScenesCard implements OnInit {
  protected readonly tr = t;
  protected readonly icon = sceneIcon;
  protected readonly duration = durationText;
  private api = inject(ApiService);
  private destroyRef = inject(DestroyRef);
  store = inject(ControlStore);
  session = inject(Session);
  scenes = signal<Scene[]>([]);
  targets = signal<SceneTargets | null>(null);
  loaded = signal(false);
  confirming = signal<number | null>(null);
  private now = signal(Date.now());

  /** Ohne Szenen sehen nur Benutzer, die welche anlegen dürfen, die Karte (mit Hinweis). */
  visible = computed(() => this.loaded() && (this.scenes().length > 0 || this.session.canEdit()));
  running = computed(() => new Map<number, RunningScene>((this.store.data()?.scenes ?? []).map((r) => [r.id, r])));

  ngOnInit() {
    this.load();
    const timer = setInterval(() => this.now.set(Date.now()), 15_000);
    this.destroyRef.onDestroy(() => clearInterval(timer));
  }

  load() {
    this.api.scenes().subscribe({
      next: (o) => { this.scenes.set(o.scenes); this.targets.set(o.targets); this.loaded.set(true); },
      error: () => this.loaded.set(true),
    });
  }

  remaining(until: number) { return remainingText(until, this.now()); }
  summary(s: Scene) { return actionsText(s, this.targets()); }
  confirmNames(s: Scene) { return needsConfirm(s, this.targets()).join(', '); }

  tap(s: Scene) {
    if (needsConfirm(s, this.targets()).length && !this.running().has(s.id)) { this.confirming.set(s.id); return; }
    this.run(s);
  }

  run(s: Scene) {
    this.confirming.set(null);
    this.now.set(Date.now());
    this.store.scene(s.id, true);
  }

  stop(s: Scene) { this.store.scene(s.id, false); }
}

