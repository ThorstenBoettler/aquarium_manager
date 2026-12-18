import { Component, OnInit, inject, signal } from '@angular/core';
import { t, tl } from '../core/i18n';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { ApiService } from '../core/api';
import { Session } from '../core/session';

@Component({
  selector: 'app-login',
  imports: [FormsModule, RouterLink],
  template: `
    <main>
      <svg class="logo" viewBox="0 0 64 64" aria-hidden="true">
        <path d="M6 36c7-7 14-7 21 0s14 7 21 0 7-4 10-3v21H6z" fill="currentColor" />
        <path d="M6 24c7-7 14-7 21 0s14 7 21 0 7-4 10-3" fill="none" stroke="currentColor" stroke-opacity=".45" stroke-width="3" stroke-linecap="round" />
      </svg>
      <h1>{{ api.title() }}</h1>
      <form class="card" (ngSubmit)="submit()">
        @if (expired()) { <p class="notice" role="status">{{ tr('auth.anmeldung_abgelaufen') }}</p> }
        <label for="user">{{ tr('auth.benutzername') }}</label>
        <input id="user" name="username" autocomplete="username" autocapitalize="none" spellcheck="false"
               [(ngModel)]="username" [disabled]="busy()" autofocus />
        <label for="pw">{{ tr('auth.passwort') }}</label>
        <input id="pw" name="password" type="password" autocomplete="current-password" [(ngModel)]="password" [disabled]="busy()" />
        @if (error()) { <p class="error" role="alert">{{ error() }}</p> }
        <button class="btn" type="submit" [disabled]="busy() || !username.trim() || !password">{{ tr('login.anmelden') }}</button>
        @if (guest()) { <a class="guest" routerLink="/">{{ tr('auth.ohne_anmeldung_ansehen') }}</a> }
      </form>
    </main>
  `,
  styles: `
    main { min-height: 100dvh; display: grid; place-content: center; justify-items: center; gap: 12px; padding: 24px; }
    .logo { width: 64px; color: var(--accent); }
    h1 { font-size: 2rem; margin-bottom: 8px; }
    form { display: grid; gap: 10px; width: min(340px, 100%); }
    label { font-weight: 500; margin-top: 4px; }
    input { background: transparent; border: 1px solid var(--card-edge); border-radius: 14px; padding: 12px 16px;
      font-size: 1.1rem; min-height: 50px; color: var(--text); }
    .btn { margin-top: 8px; }
    .error { margin: 0; color: var(--alarm); font-size: 0.95rem; }
    .guest { text-align: center; color: var(--accent); padding: 8px; }
    .notice { margin: 0 0 4px; font-size: 0.95rem; color: var(--warn); }
  `,
})
export class Login implements OnInit {
  protected readonly tr = t;
  api = inject(ApiService);
  private session = inject(Session);
  private router = inject(Router);
  username = '';
  password = '';
  busy = signal(false);
  error = signal('');
  guest = signal(false);
  /** Hierher geschickt, weil die gespeicherte Anmeldung nicht mehr galt (einmal anzeigen). */
  expired = signal(false);

  ngOnInit() {
    this.expired.set(this.session.expired());
    this.session.expired.set(false);
    this.api.authStatus().subscribe({
      next: (s) => { this.api.title.set(s.title); this.session.apply(s); this.guest.set(s.guest_access); },
      error: () => undefined,
    });
  }

  submit() {
    this.busy.set(true);
    this.error.set('');
    this.api.login(this.username.trim(), this.password).subscribe({
      next: ({ token, user }) => {
        this.session.setToken(token);
        this.session.user.set(user);
        this.router.navigateByUrl(user.must_change_password ? '/passwort' : '/');
      },
      error: (e) => {
        this.busy.set(false);
        this.password = '';
        this.error.set(e.error?.detail ?? tl('control.der_server_ist_nicht'));
      },
    });
  }
}
