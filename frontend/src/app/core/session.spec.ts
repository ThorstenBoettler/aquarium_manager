import { signal } from '@angular/core';
import { firstValueFrom, of } from 'rxjs';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiService, AuthStatus, Me } from './api';
import { Session, loadAuthStatus } from './session';

const ME: Me = { id: 1, username: 'thorsten', role: 'admin', must_change_password: false };
const status = (p: Partial<AuthStatus>): AuthStatus => ({
  authenticated: true, user: null, role: null, guest_access: true, auth_required: false, title: 'Aquarium', ...p,
});
const fakeApi = (s: AuthStatus) => ({ authStatus: () => of(s), title: signal('') }) as unknown as ApiService;

describe('loadAuthStatus', () => {
  afterEach(() => localStorage.clear());

  it('übernimmt eine gültige Anmeldung', async () => {
    const session = new Session();
    session.setToken('gueltig');
    const s = await firstValueFrom(loadAuthStatus(fakeApi(status({ user: ME, role: 'admin' })), session));
    expect(s.stale).toBe(false);
    expect(session.canEdit()).toBe(true);
    expect(session.token()).toBe('gueltig');
    expect(session.checkedAt).toBeGreaterThan(0);
  });

  it('erkennt ein Token, das der Server nicht mehr kennt, statt still als Gast weiterzumachen', async () => {
    const session = new Session();
    session.setToken('widerrufen');
    // Gastzugang an: Der Server antwortet „angemeldet als Gast“, nicht mit 401
    const s = await firstValueFrom(loadAuthStatus(fakeApi(status({ role: 'viewer' })), session));
    expect(s.stale).toBe(true);
    expect(session.token()).toBeNull();
    expect(localStorage.getItem('aquarium.token')).toBeNull();
    expect(session.expired()).toBe(true);
  });

  it('ohne gespeichertes Token ist Gast kein Fehler', async () => {
    const session = new Session();
    const s = await firstValueFrom(loadAuthStatus(fakeApi(status({ role: 'viewer' })), session));
    expect(s.stale).toBe(false);
    expect(session.isGuest()).toBe(true);
    expect(session.canEdit()).toBe(false);
    expect(session.expired()).toBe(false);
  });

  it('lässt eine inzwischen neue Anmeldung stehen', async () => {
    const session = new Session();
    session.setToken('alt');
    const api = { authStatus: () => { session.setToken('neu'); return of(status({ role: 'viewer' })); }, title: signal('') } as unknown as ApiService;
    const s = await firstValueFrom(loadAuthStatus(api, session));
    expect(s.stale).toBe(false);
    expect(session.token()).toBe('neu');
  });

  it('neue Anmeldung löscht den Hinweis', () => {
    const session = new Session();
    session.expired.set(true);
    session.setToken(null);
    expect(session.expired()).toBe(true);
    session.setToken('neu');
    expect(session.expired()).toBe(false);
  });
});
