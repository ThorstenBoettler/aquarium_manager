import { Component, inject, signal } from '@angular/core';
import { t, tl } from '../core/i18n';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { ApiService } from '../core/api';
import { Session } from '../core/session';

@Component({
  selector: 'app-login',
  imports: [FormsModule],
  template: `
    <main>
      <svg class="logo" viewBox="0 0 64 64" aria-hidden="true">
        <path d="M6 36c7-7 14-7 21 0s14 7 21 0 7-4 10-3v21H6z" fill="currentColor" />
        <path d="M6 24c7-7 14-7 21 0s14 7 21 0 7-4 10-3" fill="none" stroke="currentColor" stroke-opacity=".45" stroke-width="3" stroke-linecap="round" />
      </svg>
      <h1>{{ api.title() }}</h1>
      <form class="card" (ngSubmit)="submit()">
        <label for="pin">{{ tr('login.pin_eingeben') }}</label>
        <input id="pin" name="pin" type="password" inputmode="numeric" autocomplete="current-password"
               [(ngModel)]="pin" [disabled]="busy()" autofocus />
        @if (error()) { <p class="error" role="alert">{{ error() }}</p> }
        <button class="btn" type="submit" [disabled]="busy() || !pin">{{ tr('login.anmelden') }}</button>
      </form>
    </main>
  `,
  styles: `
    main { min-height: 100dvh; display: grid; place-content: center; justify-items: center; gap: 12px; padding: 24px; }
    .logo { width: 64px; color: var(--accent); }
    h1 { font-size: 2rem; margin-bottom: 8px; }
    form { display: grid; gap: 14px; width: min(340px, 100%); }
    label { font-weight: 500; }
    input { background: transparent; border: 1px solid var(--card-edge); border-radius: 14px; padding: 14px 16px;
      font-size: 1.4rem; letter-spacing: 0.3em; text-align: center; min-height: 52px; }
    .error { margin: 0; color: var(--alarm); font-size: 0.95rem; }
  `,
})
export class Login {
  protected readonly tr = t;
  api = inject(ApiService);
  private session = inject(Session);
  private router = inject(Router);
  pin = '';
  busy = signal(false);
  error = signal('');

  submit() {
    this.busy.set(true);
    this.error.set('');
    this.api.login(this.pin).subscribe({
      next: ({ token }) => { this.session.setToken(token); this.router.navigateByUrl('/'); },
      error: (e) => {
        this.busy.set(false);
        this.pin = '';
        this.error.set(e.error?.detail ?? tl('control.der_server_ist_nicht'));
      },
    });
  }
}
