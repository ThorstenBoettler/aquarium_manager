import { toU } from './units';
import { HttpClient } from '@angular/common/http';
import { locale } from './i18n';
import { Injectable, inject, signal } from '@angular/core';
import { Observable } from 'rxjs';

export type Point = [number, number];
export interface Limits { min: number; max: number; target?: number | null }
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
  /** Temperaturalarm ruht wegen Wasserwechsel; until = Ende der Nachlaufzeit (null = solange der Modus läuft). */
  alarm_pause?: { until: number | null } | null;
  /** Herkunft des Werts: influx, iobroker (Ersatzquelle) oder shelly (direkt abgefragt). */
  source?: string;
  /** Sensorüberwachung (null = nicht eingerichtet). Bei einem Ausfall ist `value` der letzte gültige Wert. */
  sensor?: SensorStatus | null;
}
export type SensorCause = 'offline' | 'unreachable' | 'read' | 'implausible' | 'silent';
export interface SensorStatus {
  state: 'ok' | 'fault' | 'unknown';
  cause: SensorCause | null;
  since: number | null;
  confirmed: boolean;
  recovering: boolean;
  link: 'offline' | 'silent' | 'unreachable' | null;
  link_since: number | null;
  direct: { value: number | null; at: number | null; error: string | null; fails: number; detail: string | null } | null;
  online: boolean | null;
  heartbeat_age_s: number | null;
  /** [Zeit ms, °C] des letzten gültigen direkten Messwerts */
  last_valid: [number, number] | null;
  on_fault: 'thermostat' | 'off';
  minutes: number | null;
  heartbeat_timeout_min: number;
}
interface SensorCheck { ok: boolean; value?: number | boolean | string | null; age_s?: number | null; error?: string | null }
export interface SensorTestResult {
  ok: boolean; hints: string[]; iobroker_error?: string;
  temp?: SensorCheck; online?: SensorCheck; heartbeat?: SensorCheck; direct?: SensorCheck;
}
export interface SensorSuggestion { online_state: string | null; heartbeat_state: string | null; shelly_url: string | null; shelly_component: number | null }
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
export interface DeviceInfo {
  key: string; name: string; on: boolean | null; confirm_off: boolean; schedulable: boolean; changed: number | null;
  heater?: boolean;
  schedule: { override: boolean; next_change: number | null; next_state: boolean | null } | null;
  /** beim Wasserwechsel bzw. Füttern ausschalten (Einstellungen > Geräte) */
  off_waterchange?: boolean; off_feeding?: boolean;
  /** gerade von Wasserwechsel oder Fütterung gehalten */
  hold?: 'waterchange' | 'feeding' | null;
}
export type HeatingState = 'off' | 'unknown' | 'no_data' | 'sensor' | 'locked' | 'failsafe' | 'pause' | 'waterchange' | 'feeding' | 'heating' | 'idle';
export interface HeatingInfo {
  device: string; name: string; on: boolean | null; state: HeatingState; target: number; hysteresis: number;
  temp: number | null; temp_at: number | null; pause_until: number | null; pause_min: number; pause_scene?: string | null;
  lock: { since: number; run_min: number; limit_min: number; retry_at: number | null } | null;
  on_since: number | null; limit_min: number; extended: boolean; no_data_since: number | null;
  /** Ursache eines Sensorausfalls (Zustand „sensor“) und was dann mit dem Heizstab geschieht */
  sensor?: string | null; on_fault?: 'thermostat' | 'off';
}
export interface PumpInfo {
  name: string; speed: number | null; min: number; max: number;
  waterchange_percent?: number | null; feeding_percent?: number | null; hold?: 'waterchange' | 'feeding' | null;
  /** Ansteuerung: 0–10 V über einen Datenpunkt oder direkt über den SmartDrift-Adapter (2.28.0) */
  interface?: 'analog' | 'smartdrift';
  /** Kleinster Wert über 0, mit dem die Pumpe läuft (SmartDrift: 30), sonst null */
  floor?: number | null;
  device?: SmartDriftInfo | null;
}
export type PumpMode = 'classic' | 'sine' | 'random' | 'constant';
export interface SmartDriftInfo {
  instance: string; known: boolean; found: boolean; connected: boolean; power: boolean | null;
  timer: boolean; feed: boolean; faults: string[]; program: string | null;
  /** 2.30.0: Strömungsmodus und Frequenz (beim eigenen Zeitplan der Pumpe dessen Werte) */
  mode?: PumpMode | null; frequency?: number | null;
  /** Laufendes Programm des Adapters ('rinse' = Spülen) und sein Ende (ms) */
  program_key?: 'rinse' | 'feed' | null; ends_at?: number | null;
  /** Werte, die nach dem Programm zurückkommen */
  restore?: { power: boolean; mode: PumpMode | null; flow: number; frequency: number } | null;
  /** Leistung und Dauer des Spülprogramms aus den Einstellungen der Instanz (null = nicht lesbar) */
  rinse?: { flow: number; minutes: number } | null;
}
export interface SmartDriftTest extends Partial<Omit<SmartDriftInfo, 'instance' | 'known'>> {
  ok: boolean; demo?: boolean; speed?: number | null; error?: string;
}
export interface FeedingInfo { active: boolean | null; remaining_s: number | null }
export interface Controls {
  devices: DeviceInfo[]; pump: PumpInfo | null; feeding: FeedingInfo | null;
  waterchange: { active: boolean | null; since: number | null } | null;
  failsafe: { enabled: boolean; tripped: boolean; reason: string | null; temp: number | null; max: number; release: number; since: number | null; device?: string };
  heating?: HeatingInfo | null;
  pump_schedule: { override: boolean; next_change: number | null; next_percent: number | null } | null;
  /** 2.31.0: Zeitplan der SmartDrift, nur wenn er gewählt ist (Zeitpläne > „Zeitplan von: Pumpe“) */
  pump_device_schedule?: DeviceScheduleBrief | null;
  scenes?: RunningScene[];
  iobroker_ok: boolean; log_error: string | null; demo: boolean; server_time: number;
}
export interface RunningScene { id: number; name: string; icon: string; started: number | null; until: number; user: string | null }
export type SceneAction =
  | { type: 'device'; key: string; on: boolean }
  | { type: 'pump'; percent: number }
  | { type: 'feeding'; start: boolean }
  | { type: 'waterchange'; start: boolean };
export interface SceneTimer { time: string; mode: TimeMode; offset: number; days: number[]; enabled: boolean }
export interface SceneDraft { name: string; icon: string; actions: SceneAction[]; duration_min: number | null; timers: SceneTimer[] }
export interface Scene extends SceneDraft {
  id: number; sort: number; user: string | null; next_run: number | null;
  running: { started: number | null; until: number; user: string | null } | null;
}
export interface SceneTargets {
  devices: { key: string; name: string; heater: boolean; confirm_off: boolean }[];
  pump: { name: string; min: number; max: number; floor?: number | null } | null; feeding: boolean; waterchange: boolean;
}
export interface SceneOverview { scenes: Scene[]; targets: SceneTargets; location_set: boolean; icons: string[] }
export interface SceneRun { errors: { target: string; error: string }[]; until?: number | null; controls: Controls }
export interface TimelineRow {
  key: string; name: string; intervals: [number, number][]; on_s: number; cycles: number;
  daily: { date: string; hours: number }[];
}
export interface Timeline { start: number; end: number; devices: TimelineRow[] }
export interface LogEvent { t: number; device: string; name: string; on: boolean; source: string; user?: string | null; user_deleted?: boolean; scene?: string | null }
export type TimeMode = 'fixed' | 'sunrise' | 'sunset';
export interface Slot {
  start: string; end: string; start_mode: TimeMode; start_offset: number; end_mode: TimeMode; end_offset: number;
  /** Intervall: im Zeitfenster alle interval_every Minuten für interval_on Minuten an (beide leer = durchgehend an) */
  interval_on?: number | null; interval_every?: number | null;
}
export interface SunInfo { sunrise: string; sunset: string }
export interface ScheduleDraft { device: string; name: string; enabled: boolean; days: number[]; slots: Slot[] }
export interface Schedule extends ScheduleDraft { id: number }
export interface ScheduleDevice {
  key: string; name: string; on: boolean | null; has_active: boolean; override: boolean;
  next_change: number | null; next_state: boolean | null; today: [number, number][]; now_min: number;
  schedules: Schedule[];
}
export interface PowerRow {
  key: string; name: string; power_w: number | null; today: number; yesterday: number; week: number; month: number;
  month_cost: number; has_energy: boolean;
}
export interface PowerPeriod { kwh: number; cost: number }
export interface PowerOverview {
  configured: boolean; price: number | null; price_dynamic: boolean; total_w: number | null; demo: boolean;
  periods: { today: PowerPeriod; yesterday: PowerPeriod; week: PowerPeriod; month: PowerPeriod };
  projection: PowerPeriod | null;
  devices: PowerRow[];
  daily: { date: string; devices: Record<string, number>; cost: number }[];
}
export interface PowerHistory {
  start: number; end: number; window_s: number;
  series: { key: string; name: string; points: [number, number][] }[];
}
export interface Reminder { due: number | null; state: 'ok' | 'soon' | 'overdue'; never: boolean }
export type WaterStatus = 'ok' | 'warn' | 'alarm' | 'none';
export interface WaterParam {
  id: number; key: string; name: string; unit: string; decimals: number;
  /** Grenzwerte, die gelten: aus LabCom, wenn dort welche stehen (limits_source), sonst die eigenen. */
  target_value: number | null; target_min: number | null; target_max: number | null; interval_days: number | null; enabled: boolean;
  limits_source?: 'app' | 'labcom';
  /** Die im Aquarien Manager gepflegten Grenzwerte (zum Bearbeiten). */
  own?: { target_value: number | null; target_min: number | null; target_max: number | null };
  /** Kommt der Wert aus LabCom (2.32.0)? */
  labcom?: LabcomValue | null;
  last: { t: number; value: number } | null; status: WaterStatus; reminder: Reminder | null;
  /** Trend der letzten Messungen (null = zu wenige Messungen). */
  trend?: WaterTrend | null;
  /** Messwerte der letzten 90 Tage [ms, Wert] für den Mini-Verlauf. */
  spark?: [number, number][];
}
/** LabCom-Angaben zu einem Wasserwert; current = der letzte Wert stammt aus LabCom, under = als 0 übernommen, weil er
    unter dem Messbereich lag (2.34.0). */
export interface LabcomValue { name: string; current: boolean; issue: LabcomIssue | null; issue_t: number | null; unit: string | null; scale: number; under: boolean }
export type LabcomIssue = 'over' | 'under' | 'text' | 'unit' | 'future' | 'empty';
export interface LabcomStatus {
  enabled: boolean; account_name: string | null; interval_min: number; ok: boolean | null; error: string | null;
  checked: number | null; success: number | null;
}
/** factor = Umrechnung der Einheit (null = automatisch); scale = Skalierungsfaktor für neue Messwerte (2.33.0);
    under_zero = Messung unter dem Messbereich als 0 übernehmen (2.34.0). */
export interface LabcomMapping { parameter: string; limits: boolean; factor: number | null; scale: number; under_zero: boolean }
export interface LabcomConfig {
  enabled: boolean; account_id: number | null; account_name: string | null; interval_min: number; parameters: Record<string, LabcomMapping>;
}
export interface LabcomToken { set: boolean; source: 'env' | 'app' | null; hint: string | null; unreadable: boolean }
export interface LabcomSettings {
  config: LabcomConfig; token: LabcomToken; status: LabcomStatus; overridden: boolean;
  params: { key: string; name: string; unit: string; decimals: number; enabled: boolean }[];
}
/** Parameter einer Messstelle in LabCom mit letztem Messwert; factors = Umrechnung in die Einheit je Wasserwert. */
export interface LabcomParameter {
  name: string; unit: string; value: number | null; t: number | null; issue: LabcomIssue | null; min: number | null; max: number | null;
  factors: Record<string, number | null>;
}
export interface LabcomAccount { id: number; name: string; parameters: LabcomParameter[]; suggest: Record<string, string> }
export interface LabcomProbe { ok: boolean; error: string | null; accounts: LabcomAccount[] }
export interface WaterTrend {
  direction: 'up' | 'down' | 'stable'; rating: 'good' | 'bad' | 'neutral'; per_week: number; n: number; since: number;
  line: [[number, number], [number, number]]; cross: { t: number; bound: number } | null;
}
export interface ParamDraft {
  name: string; unit: string; decimals: number; target_value: number | null; target_min: number | null; target_max: number | null;
  interval_days: number | null; enabled: boolean;
}
export interface WaterSeries {
  key: string; name: string; unit: string; decimals: number; target_value: number | null; target_min: number | null; target_max: number | null;
  points: [number, number][]; stats: Stats | null;
}
export interface WaterEntry { key: string; name: string; t: number; value: number }
export interface WaterChange { id: number; t: number; liters: number | null; percent: number | null; note: string; cost: number | null; user?: string | null; user_deleted?: boolean;
  supplies?: { name: string; amount: number; unit: string }[] }
export interface WaterChanges { volume_l: number | null; price_per_m3: number | null; interval_days: number; reminder: Reminder | null; changes: WaterChange[] }
export interface ReminderItem {
  kind: 'measure' | 'water_change' | 'maintenance'; key: string; name: string; last: number | null; interval_days: number | null;
  due: number | null; state: 'ok' | 'soon' | 'overdue'; never: boolean;
}
export interface MaintenanceTask {
  id: number; name: string; interval_days: number; note: string; enabled: boolean; pre_alert_days: number | null; last: number | null; due: number | null;
  state: 'ok' | 'soon' | 'overdue'; never: boolean; log: { id: number; t: number; note: string; user?: string | null; user_deleted?: boolean }[];
}
export interface JournalPhoto { id: number; w: number; h: number; size: number }
export interface JournalDraft {
  t: number | null; title: string; text: string; category: string; tags: string[];
  medication: string; dose: string; days: number | null;
}
export interface JournalEntry {
  id: number; t: number; title: string; text: string; category: string; tags: string[];
  medication: string | null; dose: string | null; days: number | null;
  user: string | null; user_deleted: boolean; updated: number | null; photos: JournalPhoto[];
}
export interface JournalList {
  entries: JournalEntry[]; total: number; categories: { key: string; count: number }[]; tags: { tag: string; count: number }[];
}
export interface JournalQuery { category?: string; tag?: string; q?: string; start?: number; end?: number; limit?: number; offset?: number }
export interface JournalMarker { id: number; t: number; title: string; category: string }
/** Eingetragener Wasserwechsel als Markierung im Diagramm */
export interface WcMarker { id: number; t: number; liters: number | null; percent: number | null; note: string }
/** Wasserwechsel für Diagramme: Einträge, Zeiträume des Wasserwechsel-Modus [an, aus] in ms, ob es den Modus gibt */
export interface WcMarkers { changes: WcMarker[]; periods: [number, number][]; mode: boolean }
/** Alarm-Abschnitt für Diagramme (2.26.0): kind temp = Temperatur, sonst Störung; Zeiten in ms, laufende enden jetzt;
 *  peak = tiefster (dir low) bzw. höchster Wert in °C; ended = clear | change (Stufe/Richtung) | pause (Wasserwechsel) | restart;
 *  dir beim Sensorausfall (temp:sensor, temp:link, 2.27.0) = Ursache wie SensorCause */
export interface AlarmMarker {
  id: number; key: string; kind: 'temp' | 'sensor' | 'connection' | 'heating' | 'other'; level: number; dir: 'low' | 'high' | SensorCause | null;
  start: number; end: number; running: boolean; peak: number | null; ended: string | null;
}
export type StockKind = 'fish' | 'invertebrate' | 'plant' | 'coral' | 'other';
export type StockEventKind = 'start' | 'add' | 'offspring' | 'remove' | 'loss' | 'count';
export interface StockGroup {
  id: number; name: string; scientific: string; kind: StockKind; count: number; introduced: number; notes: string; tag: string;
  photo: number | null; archived: number | null; animals_active: number; animals_total: number; males: number; females: number;
  /** Preis pro Stück; value = Wert der Art im Becken (null = kein Preis bekannt), unpriced = Tiere ohne Preis */
  price: number | null; value: number | null; unpriced: number;
  /** Steckbrief-Bereiche (Temperatur in °C) für den Abgleich mit den Beckenwerten */
  temp_min: number | null; temp_max: number | null; ph_min: number | null; ph_max: number | null;
}
/** Textfelder des Steckbriefs: Herkunft, weitere Wasserwerte, Endgröße, Aquariengröße, Fortpflanzung, Verhalten, Haltung, Ernährung */
export type StockTextField = 'habitat' | 'water' | 'size' | 'tank' | 'breeding' | 'behavior' | 'keeping' | 'diet';
export interface StockExtra { label: string; text: string }
export interface StockTank { temp: { t: number; v: number } | null; ph: { t: number; v: number } | null }
export interface StockAnimal {
  id: number; name: string; introduced: number | null; sex: 'male' | 'female' | 'unknown'; origin: '' | 'dealer' | 'bred' | 'trade' | null;
  price: number | null; notes: string; photo: number | null; gone: number | null; gone_kind: 'remove' | 'loss' | null;
}
export interface StockEvent {
  id: number; t: number; kind: StockEventKind; amount: number; count: number; note: string; animal_id: number | null; animal: string | null;
  journal_id: number | null; user: string | null; user_deleted: boolean;
}
export interface StockDetail extends StockGroup {
  profile: Record<StockTextField, string>; extra: StockExtra[];
  animals: StockAnimal[]; events: StockEvent[]; history: { t: number; count: number }[]; journal: JournalEntry[];
  user: string | null; user_deleted: boolean;
}
export interface StockSummary { count: number; groups: number; value: number | null; unpriced: number }
export interface StockList { groups: StockGroup[]; summary: Record<StockKind, StockSummary> }
export interface StockGroupDraft extends Partial<Record<StockTextField, string>> {
  name: string; scientific: string; kind: StockKind; count?: number; introduced: number | null; notes: string; tag: string; journal?: boolean;
  price?: number | null; temp_min?: number | null; temp_max?: number | null; ph_min?: number | null; ph_max?: number | null; extra?: StockExtra[];
}
export interface StockEventDraft { kind: Exclude<StockEventKind, 'start'>; t: number | null; amount: number; animal_id: number | null; note: string; journal: boolean }
export interface StockAnimalDraft {
  name: string; introduced: number | null; sex: StockAnimal['sex']; origin: string; price: number | null; notes: string; added?: boolean; journal?: boolean;
}
export interface MaintenanceDraft { name: string; interval_days: number; note: string; enabled: boolean; pre_alert_days: number | null; last_done: number | null }
export type SupplyMode = 'manual' | 'dose' | 'feeding' | 'waterchange';
export type SupplyCategory = 'food' | 'fertilizer' | 'salt' | 'other';
export type SaltLink = 'salt' | 'salt2';
export interface SupplyList { items: SupplyItem[]; feeding_available: boolean; salts: { key: SaltLink; name: string }[] }
export type SupplyState = 'ok' | 'low' | 'empty';
export type SupplyExpiry = 'soon' | 'expired' | null;
export interface SupplyLogEntry { id: number; t: number; kind: 'refill' | 'use' | 'set' | 'wc'; amount: number; note: string; user?: string | null; user_deleted?: boolean }
export interface SupplyItem {
  id: number; name: string; category: SupplyCategory; unit: string; quantity: number; pack_size: number | null; min_quantity: number | null;
  warn_days: number | null; mode: SupplyMode; amount: number | null; interval_days: number; next_dose: number | null; expires: number | null;
  salt_link: SaltLink | null; note: string; enabled: boolean; rate_per_day: number | null; days_left: number | null; state: SupplyState; expiry: SupplyExpiry;
  last_refill: number | null; log: SupplyLogEntry[];
}
export interface SupplyDraft {
  name: string; category: SupplyCategory; unit: string; pack_size: number | null; min_quantity: number | null; warn_days: number | null;
  mode: SupplyMode; amount: number | null; interval_days: number; next_dose: number | null; expires: number | null; note: string; enabled: boolean;
  salt_link: SaltLink | null; quantity?: number | null;
}
export interface SupplyAttention { id: number; name: string; unit: string; quantity: number; days_left: number | null; state: SupplyState; expiry: SupplyExpiry; category: SupplyCategory }
export interface Reminders { items: ReminderItem[]; alerts: Alert[]; supplies?: SupplyAttention[] }
export interface AuthSessionInfo { id: number; user: string; user_agent: string; created: number; last_seen: number; expires: number; current: boolean }
export type Role = 'viewer' | 'user' | 'admin';
export interface Me { id: number; username: string; role: Role; must_change_password: boolean }
export interface AuthStatus {
  authenticated: boolean; user: Me | null; role: Role | null; guest_access: boolean; auth_required: boolean; title: string; version?: string;
  temp_unit?: 'C' | 'F';
  /** Eingeschaltete Funktionen (ab 2.14.0; fehlt bei älterem Server = alles an). */
  features?: Partial<Features>;
  /** Alarme gehen zusätzlich per WhatsApp raus (ab 2.29.0). */
  whatsapp?: boolean;
}
export type Feature = 'scenes' | 'vacation' | 'journal' | 'stock' | 'maintenance' | 'supplies' | 'export';
export type Features = Record<Feature, boolean>;
export const FEATURES: Feature[] = ['scenes', 'vacation', 'journal', 'stock', 'maintenance', 'supplies', 'export'];
export const ALL_FEATURES: Features = { scenes: true, vacation: true, journal: true, stock: true, maintenance: true, supplies: true, export: true };
export interface UserInfo { id: number; username: string; role: Role; active: boolean; must_change_password: boolean; created: number; last_login: number | null }
export interface UserList { users: UserInfo[]; guest_access: boolean; roles: Role[]; min_password: number }

/** Zahl im deutschen Format, z. B. 25,4 */
export const fmtEur = (n: number) => n.toLocaleString(locale(), { style: 'currency', currency: 'EUR' });
/** Temperatur (°C vom Server) in der gewählten Einheit formatiert, ohne Einheitenzeichen */
export const fmtT = (c: number, digits = 1) => fmt(toU(c), digits);
export const fmt = (n: number, digits = 1) =>
  n.toLocaleString(locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits });

@Injectable({ providedIn: 'root' })
export class ApiService {
  private http = inject(HttpClient);
  title = signal('Aquarium');

  authStatus(): Observable<AuthStatus> { return this.http.get<AuthStatus>('/api/auth/status'); }
  login(username: string, password: string): Observable<{ token: string; user: Me }> {
    return this.http.post<{ token: string; user: Me }>('/api/auth/login', { username, password });
  }
  changePassword(current: string, next: string): Observable<{ ok: boolean }> {
    return this.http.post<{ ok: boolean }>('/api/auth/password', { current, new: next });
  }
  users(): Observable<UserList> { return this.http.get<UserList>('/api/users'); }
  createUser(b: { username: string; password: string; role: Role }): Observable<UserInfo> { return this.http.post<UserInfo>('/api/users', b); }
  updateUser(id: number, b: { role?: Role; active?: boolean }): Observable<UserInfo> { return this.http.put<UserInfo>(`/api/users/${id}`, b); }
  resetUserPassword(id: number, password: string): Observable<UserInfo> { return this.http.post<UserInfo>(`/api/users/${id}/password`, { password }); }
  deleteUser(id: number): Observable<{ ok: boolean }> { return this.http.delete<{ ok: boolean }>(`/api/users/${id}`); }
  setGuestAccess(enabled: boolean): Observable<{ guest_access: boolean }> { return this.http.put<{ guest_access: boolean }>('/api/users/guest-access', { enabled }); }
  /** Widerruft das Token serverseitig; es wird ausdrücklich mitgegeben, weil die App es lokal gleich danach löscht. */
  logout(token: string): Observable<{ ok: boolean }> {
    return this.http.post<{ ok: boolean }>('/api/auth/logout', {}, { headers: { Authorization: `Bearer ${token}` } });
  }
  authSessions(allUsers = false): Observable<AuthSessionInfo[]> {
    return this.http.get<AuthSessionInfo[]>('/api/auth/sessions', { params: allUsers ? { all_users: 'true' } : {} });
  }
  revokeSession(id: number): Observable<{ ok: boolean }> { return this.http.delete<{ ok: boolean }>(`/api/auth/sessions/${id}`); }
  revokeSessions(keepCurrent: boolean): Observable<{ revoked: number }> {
    return this.http.delete<{ revoked: number }>('/api/auth/sessions', { params: { keep_current: String(keepCurrent) } });
  }
  dashboard(): Observable<Dashboard> { return this.http.get<Dashboard>('/api/dashboard'); }
  history(range: string): Observable<History> { return this.http.get<History>('/api/temperature/history', { params: { range } }); }
  controls(): Observable<Controls> { return this.http.get<Controls>('/api/controls'); }
  scenes(): Observable<SceneOverview> { return this.http.get<SceneOverview>('/api/scenes'); }
  createScene(b: SceneDraft): Observable<Scene> { return this.http.post<Scene>('/api/scenes', b); }
  updateScene(id: number, b: SceneDraft): Observable<Scene> { return this.http.put<Scene>(`/api/scenes/${id}`, b); }
  deleteScene(id: number): Observable<unknown> { return this.http.delete(`/api/scenes/${id}`); }
  orderScenes(ids: number[]): Observable<{ scenes: Scene[] }> { return this.http.post<{ scenes: Scene[] }>('/api/scenes/order', { ids }); }
  runScene(id: number): Observable<SceneRun> { return this.http.post<SceneRun>(`/api/scenes/${id}/run`, {}); }
  stopScene(id: number): Observable<SceneRun> { return this.http.post<SceneRun>(`/api/scenes/${id}/stop`, {}); }
  heatingResume(): Observable<Controls> { return this.http.post<Controls>('/api/heating/resume', {}); }
  heatingPeriods(p: { range: string } | { start: string; end: string }): Observable<{ periods: [number, number][]; available: boolean }> {
    return this.http.get<{ periods: [number, number][]; available: boolean }>('/api/heating/periods', { params: p });
  }
  setDevice(key: string, on: boolean): Observable<Controls> { return this.http.post<Controls>(`/api/devices/${key}/state`, { on }); }
  setPump(percent: number): Observable<Controls> { return this.http.post<Controls>('/api/pump/speed', { percent }); }
  setPumpWave(b: { mode?: number; frequency?: number }): Observable<Controls> { return this.http.post<Controls>('/api/pump/wave', b); }
  pumpRinse(start: boolean): Observable<Controls> { return this.http.post<Controls>('/api/pump/rinse', { start }); }
  waterchangeMode(start: boolean): Observable<Controls> { return this.http.post<Controls>('/api/waterchange', { start }); }
  feeding(start: boolean): Observable<Controls> { return this.http.post<Controls>('/api/feeding', { start }); }
  timeline(range: string): Observable<Timeline> { return this.http.get<Timeline>('/api/log/timeline', { params: { range } }); }
  events(range: string, device: string): Observable<LogEvent[]> {
    const params: Record<string, string> = { range, limit: '100' };
    if (device) params['device'] = device;
    return this.http.get<LogEvent[]>('/api/log/events', { params });
  }
  schedules(): Observable<{ devices: ScheduleDevice[]; location_set: boolean; sun: SunInfo | null }> { return this.http.get<{ devices: ScheduleDevice[]; location_set: boolean; sun: SunInfo | null }>('/api/schedules'); }
  createSchedule(b: ScheduleDraft): Observable<Schedule> { return this.http.post<Schedule>('/api/schedules', b); }
  updateSchedule(id: number, b: ScheduleDraft): Observable<Schedule> { return this.http.put<Schedule>(`/api/schedules/${id}`, b); }
  deleteSchedule(id: number): Observable<void> { return this.http.delete<void>(`/api/schedules/${id}`); }
  powerOverview(): Observable<PowerOverview> { return this.http.get<PowerOverview>('/api/power/overview'); }
  powerHistory(range: string): Observable<PowerHistory> { return this.http.get<PowerHistory>('/api/power/history', { params: { range } }); }
  reminders(): Observable<Reminders> { return this.http.get<Reminders>('/api/water/reminders'); }
  vacations(): Observable<VacationOverview> { return this.http.get<VacationOverview>('/api/vacations'); }
  vacationCheck(end: number): Observable<FoodCheck> { return this.http.post<FoodCheck>('/api/vacations/check', { end }); }
  createVacation(b: VacationDraft): Observable<Vacation & { food: FoodCheck }> { return this.http.post<Vacation & { food: FoodCheck }>('/api/vacations', b); }
  updateVacation(id: number, b: VacationDraft): Observable<Vacation & { food: FoodCheck }> { return this.http.put<Vacation & { food: FoodCheck }>(`/api/vacations/${id}`, b); }
  endVacation(id: number): Observable<Vacation> { return this.http.post<Vacation>(`/api/vacations/${id}/end`, {}); }
  deleteVacation(id: number): Observable<unknown> { return this.http.delete(`/api/vacations/${id}`); }
  vacationSummary(id: number): Observable<VacationSummary> { return this.http.get<VacationSummary>(`/api/vacations/${id}/summary`); }
  maintenance(): Observable<{ tasks: MaintenanceTask[] }> { return this.http.get<{ tasks: MaintenanceTask[] }>('/api/maintenance'); }
  createMaintenance(b: MaintenanceDraft): Observable<MaintenanceTask> { return this.http.post<MaintenanceTask>('/api/maintenance', b); }
  updateMaintenance(id: number, b: MaintenanceDraft): Observable<MaintenanceTask> { return this.http.put<MaintenanceTask>(`/api/maintenance/${id}`, b); }
  deleteMaintenance(id: number): Observable<unknown> { return this.http.delete(`/api/maintenance/${id}`); }
  maintenanceDone(id: number, b: { t?: number; note?: string }): Observable<MaintenanceTask> { return this.http.post<MaintenanceTask>(`/api/maintenance/${id}/done`, b); }
  supplies(): Observable<SupplyList> { return this.http.get<SupplyList>('/api/supplies'); }
  createSupply(b: SupplyDraft): Observable<SupplyItem> { return this.http.post<SupplyItem>('/api/supplies', b); }
  updateSupply(id: number, b: SupplyDraft): Observable<SupplyItem> { return this.http.put<SupplyItem>(`/api/supplies/${id}`, b); }
  deleteSupply(id: number): Observable<unknown> { return this.http.delete(`/api/supplies/${id}`); }
  supplyBook(id: number, kind: 'refill' | 'use' | 'set', b: { amount?: number; quantity?: number; note?: string; expires?: number | null }): Observable<SupplyItem> {
    return this.http.post<SupplyItem>(`/api/supplies/${id}/${kind}`, b);
  }
  undoSupplyLog(id: number, logId: number): Observable<SupplyItem> { return this.http.delete<SupplyItem>(`/api/supplies/${id}/log/${logId}`); }
  // Tagebuch
  journal(p: JournalQuery = {}): Observable<JournalList> {
    const params: Record<string, string> = {};
    for (const [k, v] of Object.entries(p)) if (v !== undefined && v !== null && v !== '') params[k] = String(v);
    return this.http.get<JournalList>('/api/journal', { params });
  }
  journalEntry(id: number): Observable<JournalEntry> { return this.http.get<JournalEntry>(`/api/journal/${id}`); }
  journalMarkers(start: number, end: number): Observable<{ markers: JournalMarker[] }> {
    return this.http.get<{ markers: JournalMarker[] }>('/api/journal/markers', { params: { start, end } });
  }
  createJournal(b: JournalDraft): Observable<JournalEntry> { return this.http.post<JournalEntry>('/api/journal', b); }
  updateJournal(id: number, b: JournalDraft): Observable<JournalEntry> { return this.http.put<JournalEntry>(`/api/journal/${id}`, b); }
  deleteJournal(id: number): Observable<unknown> { return this.http.delete(`/api/journal/${id}`); }
  addJournalPhoto(id: number, file: Blob): Observable<JournalEntry> {
    return this.http.post<JournalEntry>(`/api/journal/${id}/photos`, file, { headers: { 'Content-Type': file.type || 'application/octet-stream' } });
  }
  deleteJournalPhoto(id: number, photoId: number): Observable<JournalEntry> { return this.http.delete<JournalEntry>(`/api/journal/${id}/photos/${photoId}`); }
  journalPhoto(photoId: number, thumb: boolean): Observable<Blob> {
    return this.http.get(`/api/journal/photos/${photoId}`, { params: thumb ? { thumb: 'true' } : {}, responseType: 'blob' });
  }
  // Bestand
  stock(): Observable<StockList> { return this.http.get<StockList>('/api/stock'); }
  stockGroup(id: number): Observable<StockDetail> { return this.http.get<StockDetail>(`/api/stock/${id}`); }
  stockLabels(): Observable<{ labels: string[] }> { return this.http.get<{ labels: string[] }>('/api/stock/labels'); }
  stockTank(): Observable<StockTank> { return this.http.get<StockTank>('/api/stock/tank'); }
  createStock(b: StockGroupDraft): Observable<StockDetail> { return this.http.post<StockDetail>('/api/stock', b); }
  updateStock(id: number, b: StockGroupDraft): Observable<StockDetail> { return this.http.put<StockDetail>(`/api/stock/${id}`, b); }
  deleteStock(id: number): Observable<unknown> { return this.http.delete(`/api/stock/${id}`); }
  stockEvent(id: number, b: StockEventDraft): Observable<StockDetail> { return this.http.post<StockDetail>(`/api/stock/${id}/events`, b); }
  deleteStockEvent(id: number, eventId: number): Observable<StockDetail> { return this.http.delete<StockDetail>(`/api/stock/${id}/events/${eventId}`); }
  createAnimal(id: number, b: StockAnimalDraft): Observable<StockDetail> { return this.http.post<StockDetail>(`/api/stock/${id}/animals`, b); }
  updateAnimal(id: number, animalId: number, b: StockAnimalDraft): Observable<StockDetail> { return this.http.put<StockDetail>(`/api/stock/${id}/animals/${animalId}`, b); }
  deleteAnimal(id: number, animalId: number): Observable<StockDetail> { return this.http.delete<StockDetail>(`/api/stock/${id}/animals/${animalId}`); }
  /** Foto der Gruppe (animalId leer) oder eines Einzeltiers setzen bzw. entfernen (file null). */
  stockPhoto(id: number, animalId: number | null, file: Blob | null): Observable<StockDetail> {
    const url = animalId ? `/api/stock/${id}/animals/${animalId}/photo` : `/api/stock/${id}/photo`;
    return file ? this.http.put<StockDetail>(url, file, { headers: { 'Content-Type': file.type || 'application/octet-stream' } })
      : this.http.delete<StockDetail>(url);
  }
  stockPhotoBlob(photoId: number, thumb: boolean): Observable<Blob> {
    return this.http.get(`/api/stock/photos/${photoId}`, { params: thumb ? { thumb: 'true' } : {}, responseType: 'blob' });
  }
  deleteMaintenanceLog(id: number, logId: number): Observable<MaintenanceTask> { return this.http.delete<MaintenanceTask>(`/api/maintenance/${id}/log/${logId}`); }
  waterParams(): Observable<WaterParam[]> { return this.http.get<WaterParam[]>('/api/water/parameters'); }
  createParam(b: ParamDraft): Observable<WaterParam> { return this.http.post<WaterParam>('/api/water/parameters', b); }
  updateParam(key: string, b: ParamDraft): Observable<WaterParam> { return this.http.put<WaterParam>(`/api/water/parameters/${key}`, b); }
  deleteParam(key: string): Observable<void> { return this.http.delete<void>(`/api/water/parameters/${key}`); }
  addValues(t: number | null, values: Record<string, number>): Observable<unknown> { return this.http.post('/api/water/values', { t, values }); }
  editValue(key: string, t: number, value: number, newT: number): Observable<unknown> { return this.http.put(`/api/water/values/${key}/${t}`, { value, t: newT }); }
  deleteValue(key: string, t: number): Observable<void> { return this.http.delete<void>(`/api/water/values/${key}/${t}`); }
  waterSeries(key: string, range: string): Observable<WaterSeries> { return this.http.get<WaterSeries>(`/api/water/values/${key}`, { params: { range } }); }
  waterEntries(key: string, limit: number): Observable<WaterEntry[]> { return this.http.get<WaterEntry[]>('/api/water/entries', { params: { key, limit } }); }
  waterChanges(limit?: number): Observable<WaterChanges> {
    return this.http.get<WaterChanges>('/api/water/changes', { params: limit ? { limit } : {} });
  }
  waterChangeMarkers(start: number, end: number, periods = true): Observable<WcMarkers> {
    return this.http.get<WcMarkers>('/api/water/markers', { params: { start, end, periods } });
  }
  alarmMarkers(start: number, end: number): Observable<{ alarms: AlarmMarker[] }> {
    return this.http.get<{ alarms: AlarmMarker[] }>('/api/alarms/markers', { params: { start, end } });
  }
  addChange(b: { t: number | null; liters: number | null; percent: number | null; note: string; supplies?: { id: number; amount: number }[] }): Observable<WaterChange> { return this.http.post<WaterChange>('/api/water/changes', b); }
  deleteChange(id: number): Observable<void> { return this.http.delete<void>(`/api/water/changes/${id}`); }
  setChangeInterval(days: number): Observable<unknown> { return this.http.put('/api/water/settings', { water_change_interval_days: days }); }
  saltCalc(b: { liters: number; kh_before?: number | null; gh_before?: number | null; kh_target?: number | null; gh_target?: number | null }): Observable<SaltPlan> {
    return this.http.post<SaltPlan>('/api/water/salt-calc', b);
  }
  settings(): Observable<SettingsResponse> { return this.http.get<SettingsResponse>('/api/settings'); }
  saveSection(section: string, value: unknown): Observable<{ ok: boolean; restart_required: boolean }> {
    return this.http.put<{ ok: boolean; restart_required: boolean }>(`/api/settings/${section}`, { value });
  }
  resetSection(section: string): Observable<{ ok: boolean; restart_required: boolean }> {
    return this.http.delete<{ ok: boolean; restart_required: boolean }>(`/api/settings/${section}`);
  }
  testState(id: string): Observable<TestResult> { return this.http.post<TestResult>('/api/settings/test-state', { id }); }
  testSeries(measurement: string, bucket: string | null, field: string): Observable<TestResult> {
    return this.http.post<TestResult>('/api/settings/test-series', { measurement, bucket: bucket || null, field: field || 'value' });
  }
  testSmartDrift(instance: string): Observable<SmartDriftTest> { return this.http.post<SmartDriftTest>('/api/settings/test-smartdrift', { instance }); }
  testSensor(value: unknown): Observable<SensorTestResult> { return this.http.post<SensorTestResult>('/api/settings/test-sensor', { value }); }
  suggestSensor(state: string): Observable<SensorSuggestion> { return this.http.post<SensorSuggestion>('/api/settings/suggest-sensor', { state }); }
  waSetToken(token: string, url: string): Observable<WaTokenInfo> { return this.http.put<WaTokenInfo>('/api/settings/openwa/token', { token, url }); }
  waClearToken(): Observable<WaTokenInfo> { return this.http.delete<WaTokenInfo>('/api/settings/openwa/token'); }
  waSessions(value: unknown, token: string | null): Observable<WaSessions> { return this.http.post<WaSessions>('/api/settings/openwa/sessions', { value, token }); }
  waGroups(value: unknown, token: string | null): Observable<WaGroups> { return this.http.post<WaGroups>('/api/settings/openwa/groups', { value, token }); }
  waTest(value: unknown, token: string | null): Observable<WaTestResult> { return this.http.post<WaTestResult>('/api/settings/openwa/test', { value, token }); }
  // ---- Wasserwerte aus LabCom (2.32.0)
  labcomStatus(): Observable<LabcomStatus> { return this.http.get<LabcomStatus>('/api/water/labcom'); }
  labcomRefresh(): Observable<LabcomStatus> { return this.http.post<LabcomStatus>('/api/water/labcom/refresh', {}); }
  labcomSettings(): Observable<LabcomSettings> { return this.http.get<LabcomSettings>('/api/settings/labcom'); }
  labcomSetToken(token: string): Observable<LabcomToken> { return this.http.put<LabcomToken>('/api/settings/labcom/token', { token }); }
  labcomClearToken(): Observable<LabcomToken> { return this.http.delete<LabcomToken>('/api/settings/labcom/token'); }
  labcomProbe(token: string | null): Observable<LabcomProbe> { return this.http.post<LabcomProbe>('/api/settings/labcom/probe', { token }); }
  simulateSensor(cause: 'offline' | 'read' | 'silent' | null): Observable<{ ok: boolean; sensor: SensorStatus | null }> {
    return this.http.post<{ ok: boolean; sensor: SensorStatus | null }>('/api/settings/simulate-sensor', { cause });
  }
  restart(): Observable<{ ok: boolean; restarting: boolean; note?: string; supervised?: boolean }> {
    return this.http.post<{ ok: boolean; restarting: boolean; note?: string; supervised?: boolean }>('/api/system/restart', {});
  }
  backups(): Observable<BackupList> { return this.http.get<BackupList>('/api/system/backups'); }
  createBackup(): Observable<BackupInfo> { return this.http.post<BackupInfo>('/api/system/backups', {}); }
  downloadBackup(name: string): Observable<Blob> { return this.http.get(`/api/system/backups/${encodeURIComponent(name)}`, { responseType: 'blob' }); }
  deleteBackup(name: string): Observable<unknown> { return this.http.delete(`/api/system/backups/${encodeURIComponent(name)}`); }
  restoreBackup(name: string): Observable<RestoreResult> { return this.http.post<RestoreResult>(`/api/system/backups/${encodeURIComponent(name)}/restore`, {}); }
  restoreUpload(file: Blob): Observable<RestoreResult> {
    return this.http.post<RestoreResult>('/api/system/restore', file, { headers: { 'Content-Type': 'application/octet-stream' } });
  }
  updateStatus(force = false): Observable<UpdateStatus> {
    return this.http.get<UpdateStatus>('/api/system/update', { params: force ? { force: 'true' } : {} });
  }
  pushConfig(endpoint?: string): Observable<PushConfig> {
    return this.http.get<PushConfig>('/api/push/config', { params: endpoint ? { endpoint } : {} });
  }
  pushSubscribe(sub: { endpoint: string; keys: { p256dh: string; auth: string } }): Observable<unknown> { return this.http.post('/api/push/subscribe', sub); }
  pushUnsubscribe(endpoint: string): Observable<unknown> { return this.http.post('/api/push/unsubscribe', { endpoint }); }
  pushTest(endpoint?: string): Observable<{ sent: number }> { return this.http.post<{ sent: number }>('/api/push/test', { endpoint: endpoint ?? null }); }
  costsOverview(): Observable<CostsOverview> { return this.http.get<CostsOverview>('/api/costs/overview'); }
  costsRange(start: string, end: string): Observable<CostSummary> { return this.http.get<CostSummary>('/api/costs/range', { params: { start, end } }); }
  pumpSchedules(): Observable<PumpSchedules> { return this.http.get<PumpSchedules>('/api/pump/schedules'); }
  pumpScheduleSource(source: 'app' | 'pump', force = false): Observable<PumpSchedules> {
    return this.http.put<PumpSchedules>('/api/pump/schedule-source', { source, force });
  }
  checkDeviceSchedule(steps: DeviceStep[]): Observable<DeviceScheduleCheck> {
    return this.http.post<DeviceScheduleCheck>('/api/pump/device-schedule/check', { steps });
  }
  writeDeviceSchedule(steps: DeviceStep[]): Observable<PumpSchedules> { return this.http.put<PumpSchedules>('/api/pump/device-schedule', { steps }); }
  restoreDeviceSchedule(): Observable<PumpSchedules> { return this.http.post<PumpSchedules>('/api/pump/device-schedule/restore', {}); }
  resumeDeviceSchedule(): Observable<Controls> { return this.http.post<Controls>('/api/pump/device-schedule/resume', {}); }
  createPumpProfile(b: PumpProfileDraft): Observable<PumpProfile> { return this.http.post<PumpProfile>('/api/pump/schedules', b); }
  updatePumpProfile(id: number, b: PumpProfileDraft): Observable<PumpProfile> { return this.http.put<PumpProfile>(`/api/pump/schedules/${id}`, b); }
  deletePumpProfile(id: number): Observable<void> { return this.http.delete<void>(`/api/pump/schedules/${id}`); }
  historyCustom(start: Date, end: Date): Observable<History> {
    return this.http.get<History>('/api/temperature/history', {
      params: { start: start.toISOString(), end: end.toISOString() },
    });
  }
}

// ---- Salzrechner, Einstellungen, Push ----
export interface SaltBlock {
  name: string; before: number; target: number; tap: number; after_water: number; grams: number; after_salt: number;
  gh_after?: number; kh_after?: number;
}
export interface SaltCombo {
  exact: boolean; salt1: { name: string; grams: number }; salt2: { name: string; grams: number };
  kh_after: number; gh_after: number; kh_target: number; gh_target: number;
}
export interface SaltPlan {
  ready: boolean; missing: string[]; kh: SaltBlock | null; gh: SaltBlock | null; volume_l?: number; change_l?: number;
  combo?: SaltCombo | null;
  product?: string; inputs?: { kh_before: number | null; gh_before: number | null };
}
export interface SettingsResponse {
  sections: Record<string, any>;
  overridden: string[];
  restart_sections: string[];
  /** Gespeicherte Abschnitte, die ungültig sind und deshalb nicht gelten (ab 2.16.0). */
  invalid?: { section: string; error: string }[];
  info: {
    influx_url: string; influx_org: string; app_bucket: string; iobroker_url: string; auth_mode: string; timezone: string;
    db_path: string; config_file: string; demo: boolean; supervised: boolean; version?: string;
  };
  /** Hintergrundaufgaben (ab 2.17.0): wann zuletzt gelaufen, ob in der Frist. */
  health?: { ok: boolean; uptime_s: number; tasks: Record<string, TaskHealth> };
  /** Letztes Lebenszeichen nach außen (ab 2.17.0). */
  heartbeat?: { time: number | null; ok: boolean | null; error: string | null };
  /** WhatsApp über OpenWA (ab 2.29.0): Token (nie der Token selbst), Verbindung, letzte Nachrichten. */
  openwa?: WaStatus;
}
// ---- WhatsApp über OpenWA (2.29.0)
export interface WaTokenInfo { set: boolean; source: 'env' | 'app' | null; hint: string | null; other_host: boolean; unreadable: boolean }
export interface WaRecent { id: string; time: number; title: string; count: number; state: string; error: string | null; attempts: number }
export interface WaStatus {
  enabled: boolean; token: WaTokenInfo; ok: boolean | null; kind: string | null; error: string | null; since: number | null;
  checked: number | null; status: string | null; status_text: string | null; name: string | null; phone: string | null;
  queued: number; sent_last_hour: number; recent: WaRecent[];
}
export interface WaStep { key: string; ok: boolean | null; text: string }
export interface WaTestResult { ok: boolean; steps: WaStep[] }
export interface WaSession { id: string; name: string; status: string | null; status_text: string; phone: string | null }
export interface WaSessions { ok: boolean; sessions?: WaSession[]; error?: string; hint?: string | null }
export interface WaGroups { ok: boolean; groups?: { id: string; name: string }[]; error?: string }
export interface TaskHealth { age_s: number | null; limit_s: number; ok: boolean }
export type BackupKind = 'manuell' | 'automatisch' | 'vor-migration' | 'vor-update' | 'vor-wiederherstellung' | 'hochgeladen' | 'andere';
export interface BackupInfo { name: string; size: number; time: number; kind: BackupKind }
export interface BackupList {
  available: boolean; backups: BackupInfo[]; folder: string | null; db_size: number | null; supervised?: boolean; note?: string;
  /** Letzte automatische Sicherung (ab 2.17.0). */
  auto?: { time?: number; name?: string | null; copied_to?: string | null; error?: string | null };
}
export interface RestoreResult {
  ok: boolean; restored: string; safety_backup: string | null; migrated_from: string | null; restarting: boolean; supervised: boolean;
}
export interface UpdateStatus {
  enabled: boolean; current: string; repo: string; latest: string | null; newer: boolean; url: string | null;
  published: string | null; checked: number | null; error: string | null; message: string | null;
}
export interface TestResult { ok: boolean; value?: unknown; age_min?: number; error?: string }
export interface PushConfig { public_key: string; subscriptions: number; this_device: boolean; contact_set: boolean }

// ---- Kosten ----
export interface CostSummary {
  from: string; to: string; days: number; total: number;
  electricity: { kwh: number; cost: number; devices: { key: string; name: string; kwh: number; cost: number }[] };
  water: { liters: number; cost: number | null; changes: number };
}
export interface CostMonth { month: string; electricity_cost: number; kwh: number; water_cost: number | null; liters: number; total: number }
export interface CostsOverview {
  prices: {
    electricity_kwh: number | null; water_m3: number | null; sewage_m3: number | null; water_total_m3: number | null;
    electricity_dynamic: boolean; water_dynamic: boolean;
  };
  periods: Record<'today' | 'week' | 'month' | 'last30' | 'year', CostSummary>;
  months: CostMonth[];
  unknown_changes: number; has_power: boolean; demo: boolean;
}

// ---- Pumpenplan ----
export interface PumpStep { time: string; percent: number }
export interface PumpProfileDraft { name: string; enabled: boolean; days: number[]; steps: PumpStep[] }
export interface PumpProfile extends PumpProfileDraft { id: number }
export interface PumpStatus {
  desired: number; override: boolean; now_min: number; next_change: number | null; next_percent: number | null; curve: [number, number][];
}
export interface PumpSchedules {
  configured: boolean;
  pump: { name: string; min: number; max: number; speed: number | null; floor?: number | null; interface?: 'analog' | 'smartdrift' } | null;
  profiles: PumpProfile[]; status: PumpStatus | null;
  /** 2.31.0: Zeitplan von der App (nur Strömung) oder von der SmartDrift selbst */
  source?: 'app' | 'pump';
  device?: DeviceSchedule | null;
  /** Kopie des Pumpen-Zeitplans in der App vorhanden (zum Wiederherstellen) */
  copy?: boolean;
}

// ---- Zeitplan der SmartDrift (2.31.0) ----
export type DeviceMode = PumpMode | 'feed' | 'off';
/** Schritt „ab Uhrzeit gilt …“; gap = aus einer Lücke im Plan der Pumpe (dort steht sie) */
export interface DeviceStep {
  time: string; mode: DeviceMode; flow?: number | null; frequency?: number | null; minutes?: number | null;
  wave_form?: 'pulse' | 'crossflow' | null; gap?: boolean;
}
/** Eintrag bzw. Abschnitt, wie er in der Pumpe steht ('gap' = kein Eintrag) */
export interface DeviceEntry {
  start: string; end: string; mode: DeviceMode | 'gap'; flow?: number; frequency?: number; wave_form?: string; minutes?: number;
}
export interface DeviceSchedule {
  mode: 'app' | 'pump'; connected: boolean; timer: boolean; readable: boolean; override: boolean; override_until: number | null;
  now_min: number; count?: number; slots?: DeviceEntry[]; steps?: DeviceStep[]; gaps?: [number, number][]; empty?: boolean;
  /** [Startminute, Endminute, Modus, Strömung] */
  curve?: [number, number, DeviceMode | 'gap', number][];
  now?: DeviceEntry; next?: (DeviceEntry & { at: number }) | null;
}
export interface DeviceScheduleBrief {
  timer: boolean; connected: boolean; override: boolean; override_until: number | null;
  now?: DeviceEntry; next?: (DeviceEntry & { at: number }) | null; empty?: boolean; gaps?: [number, number][];
  /** warum die App die Pumpe gerade nicht nach Plan stellt */
  hold?: 'program' | 'mode' | 'scene' | null;
}
export interface DeviceScheduleCheck { count: number; max: number; slots: DeviceEntry[] }

// ---- Urlaub ----
export interface VacationReport { date: string; tmin: number | null; tmax: number | null; feedings: number | null; issues: string[]; alarms: number }
export interface VacationDraft { start: number; end: number; note: string }
export interface Vacation {
  id: number; start: number; end: number; note: string; user: string | null; state: 'upcoming' | 'active' | 'past';
  days: number; alarms: number; reports: VacationReport[]; finished: boolean;
}
export interface FoodItemCheck {
  id: number; name: string; unit: string; quantity: number; need: number | null; rate_per_day: number | null;
  lasts_until: number | null; enough: boolean | null; expires_before_end: boolean; expires: number | null;
}
export interface FoodCheck { ok: boolean; problems: number; items: FoodItemCheck[]; feedings_per_day: number | null }
export interface VacationOverview {
  active: Vacation | null; upcoming: Vacation[]; recent: Vacation | null; past: Vacation[]; food: FoodCheck | null; report_time: string;
}
export interface VacationSummary extends Vacation {
  until: number;
  temperature: { stats: Stats | null; points: Point[]; limits: Limits };
  feedings: number | null;
  alarm_list: { t: number; title: string; body: string }[];
  electricity: { kwh: number; cost: number; from: string; to: string } | null;
  supplies: { name: string; unit: string; amount: number }[];
}
