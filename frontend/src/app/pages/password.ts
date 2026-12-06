import { Component, inject, signal } from '@angular/core';
import { t, tl } from '../core/i18n';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { ApiService } from '../core/api';
import { Session } from '../core/session';

export const MIN_PASSWORD = 8;

/** Eigenes Passwort ändern – erzwungen nach der ersten Anmeldung (Standard-Admin, neue Konten) oder freiwillig. */
@Component({
  selector: 'app-password',
  imports: [FormsModule],
  template: `
    <main>
      <form class="card" (ngSubmit)="submit()">
        <h1>{{ tr('auth.passwort_aendern') }}</h1>
        @if (forced()) { <p class="note">{{ tr('auth.passwort_muss_geaendert_werden', { u: session.user()?.username }) }}</p> }
        <input type="text" name="username" autocomplete="username" [value]="session.user()?.username ?? ''" hidden />
        <label for="cur">{{ tr('auth.bisheriges_passwort') }}</label>
        <input id="cur" name="current" type="password" autocomplete="current-password" [(ngModel)]="current" [disabled]="busy()" autofocus />
        <label for="new">{{ tr('auth.neues_passwort') }}</label>
        <input id="new" name="new" type="password" autocomplete="new-password" [(ngModel)]="next" [disabled]="busy()" />
        <label for="rep">{{ tr('auth.passwort_wiederholen') }}</label>
        <input id="rep" name="repeat" type="password" autocomplete="new-password" [(ngModel)]="repeat" [disabled]="busy()" />
        <p class="hint">{{ tr('auth.mindestens_zeichen', { n: min }) }}</p>
        @if (error()) { <p class="error" role="alert">{{ error() }}</p> }
        <button class="btn" type="submit" [disabled]="busy() || !current || !next || !repeat">{{ tr('auth.passwort_speichern') }}</button>
        @if (forced()) {
          <button type="button" class="link" (click)="logout()">{{ tr('shell.abmelden') }}</button>
        } @else {
          <button type="button" class="link" (click)="back()">{{ tr('control.abbrechen') }}</button>
        }
      </form>
    </main>
  `,
  styles: `
    main { min-height: 100dvh; display: grid; place-content: center; padding: 24px; }
    form { display: grid; gap: 10px; width: min(380px, 100%); }
    h1 { font-size: 1.5rem; margin: 0 0 4px; }
    .note { margin: 0 0 6px; padding: 10px 14px; border-radius: 12px; border: 1px solid var(--warn); font-size: 0.95rem; }
    label { font-weight: 500; margin-top: 4px; }
    input { background: transparent; border: 1px solid var(--card-edge); border-radius: 14px; padding: 12px 16px; min-height: 50px; color: var(--text); font-size: 1.05rem; }
    .hint { margin: 0; color: var(--muted); font-size: 0.85rem; }
    .error { margin: 0; color: var(--alarm); font-size: 0.95rem; }
    .btn { margin-top: 8px; }
    .link { background: none; border: 0; color: var(--accent); padding: 8px; min-height: 40px; }
  `,
})
export class PasswordPage {
  protected readonly tr = t;
  protected readonly min = MIN_PASSWORD;
  private api = inject(ApiService);
  session = inject(Session);
  private router = inject(Router);
  current = '';
  next = '';
  repeat = '';
  busy = signal(false);
  error = signal('');
  forced = () => !!this.session.user()?.must_change_password;

  submit() {
    this.error.set('');
    if (this.next.length < MIN_PASSWORD) { this.error.set(tl('auth.mindestens_zeichen', { n: MIN_PASSWORD })); return; }
    if (this.next !== this.repeat) { this.error.set(tl('auth.passwoerter_ungleich')); return; }
    this.busy.set(true);
    this.api.changePassword(this.current, this.next).subscribe({
      next: () => {
        const u = this.session.user();
        if (u) this.session.user.set({ ...u, must_change_password: false });
        this.router.navigateByUrl('/');
      },
      error: (e) => { this.busy.set(false); this.error.set(e.error?.detail ?? tl('control.der_server_ist_nicht')); },
    });
  }

  back() { history.length > 1 ? history.back() : this.router.navigateByUrl('/einstellungen'); }

  logout() {
    const token = this.session.token();
    if (token) this.api.logout(token).subscribe({ error: () => undefined });
    this.session.setToken(null);
    this.router.navigateByUrl('/login');
  }
}
