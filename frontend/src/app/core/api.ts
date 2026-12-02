import { HttpClient } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';
import { Observable } from 'rxjs';

export type Point = [number, number];
export interface Limits { min: number; max: number }
export interface Stats { min: number; max: number; avg: number }
export interface Alert { level: 'warn' | 'alarm'; text: string }
export type TempState = 'ok' | 'warn' | 'alarm';

export interface TempStatus {
  value: number;
  time: number;
  age_s: number;
  stale: boolean;
  status: TempState;
  trend: 'rising' | 'falling' | 'steady';
  trend_delta_per_h: number;
  limits: Limits;
  stats_24h: Stats | null;
}
export interface Dashboard {
  temperature: TempStatus | null;
  history_24h: Point[];
  alerts: Alert[];
  demo: boolean;
}
export interface History {
  start: number;
  end: number;
  window_s: number;
  limits: Limits;
  stats: Stats | null;
  points: Point[];
}
export interface AuthStatus { auth_required: boolean; authenticated: boolean; title: string }

/** Zahl im deutschen Format, z. B. 25,4 */
export const fmt = (n: number, digits = 1) =>
  n.toLocaleString('de-DE', { minimumFractionDigits: digits, maximumFractionDigits: digits });

@Injectable({ providedIn: 'root' })
export class ApiService {
  private http = inject(HttpClient);
  title = signal('Aquarium');

  authStatus(): Observable<AuthStatus> { return this.http.get<AuthStatus>('/api/auth/status'); }
  login(pin: string): Observable<{ token: string }> { return this.http.post<{ token: string }>('/api/auth/login', { pin }); }
  dashboard(): Observable<Dashboard> { return this.http.get<Dashboard>('/api/dashboard'); }
  history(range: string): Observable<History> { return this.http.get<History>('/api/temperature/history', { params: { range } }); }
  historyCustom(start: Date, end: Date): Observable<History> {
    return this.http.get<History>('/api/temperature/history', {
      params: { start: start.toISOString(), end: end.toISOString() },
    });
  }
}
