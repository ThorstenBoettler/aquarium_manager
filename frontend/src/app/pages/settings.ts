import { dFromU, dU, fromU, setTempUnit, toU } from '../core/units';
import { NgTemplateOutlet } from '@angular/common';
import { t, tl , locale } from '../core/i18n';
import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { FEATURES, Features, ALL_FEATURES, ApiService, AuthSessionInfo, BackupInfo, BackupKind, BackupList, RestoreResult, Role, SettingsResponse, TaskHealth, UserInfo, UserList, WaRecent, WaSession, WaStatus, WaTestResult, fmt } from '../core/api';
import { sensorTestText } from '../core/sensor';
import { waStateText, waStatusText, waTargetText } from '../core/whatsapp';
import { smartDriftTestText } from '../core/pump';
import { deviceName } from '../core/format';
import { PushService } from '../core/push';
import { Session } from '../core/session';
import { UpdateStore } from '../core/updates';
import { APP_VERSION } from '../core/version';
import { ExportButton } from '../ui/export-button';
import { LabcomSettingsCard } from '../ui/labcom-settings';

interface DevRow {
  key: string; isNew: boolean; name: string; switch_id: string; confirm_off: boolean; schedulable: boolean;
  off_waterchange: boolean; off_feeding: boolean;
  power: string; energy: string; energy_unit: string; state: string; orig: any;
}
const SLUG = /^[a-z][a-z0-9_]{0,29}$/;
/** Drehzahl-Feld: leer (oder ungültig) = unverändert. */
const pct = (v: unknown): number | null => (v === null || v === undefined || v === '' || Number.isNaN(Number(v)) ? null : Math.round(Number(v)));
const meter = (orig: any, measurement: string, unit?: string) => {
  const m = measurement.trim();
  return m ? { ...(orig ?? {}), measurement: m, ...(unit ? { unit } : {}) } : null;
};

// Umrechnung für Temperaturfelder (Server speichert °C)
const num = (v: unknown) => (v === null || v === undefined || v === '' ? null : Number(v));
const round = (v: number, d: number) => Math.round(v * 10 ** d) / 10 ** d;
const absIn = (c: unknown) => { const n = num(c); return n === null ? null : round(toU(n), 2); };
const absOut = (v: unknown) => { const n = num(v); return n === null ? null : round(fromU(n), 3); };
const dIn = (c: unknown) => { const n = num(c); return n === null ? null : round(dU(n), 3); };
const dOut = (v: unknown) => { const n = num(v); return n === null ? null : round(dFromU(n), 3); };
const errText = (d: unknown) => (typeof d === 'string' ? d : Array.isArray(d) ? d.join(' ') : '');

/** Zeilen von „Was gemeldet wird“: Schlüssel wie in notifications bzw. openwa.send; push false = nur WhatsApp. */
interface NotifRow { key: string; label: string; push: boolean }
const WA_SEND_DEFAULT: Record<string, boolean> = {
  temperature: true, failsafe: true, heating: true, water_values: true, waterchange_mode: true, connection: true, system: true,
  pump: true, vacation: true, reminders: false, supplies: false, all_clear: true,
};

@Component({
  selector: 'app-settings',
  imports: [ExportButton, FormsModule, LabcomSettingsCard, NgTemplateOutlet, RouterLink],
  template: `
    <h1>{{ tr('control.einstellungen') }}</h1>
    @if (loadError()) { <p class="alert" role="alert">{{ loadError() }}</p> }
    @if (restarting()) {
      <div class="overlay" role="alert"><div class="card"><h2>{{ tr('settings.starte_neu') }}</h2><p class="muted">{{ tr('settings.die_seite_laedt_automatisch') }}</p></div></div>
    }
    @if (needRestart()) {
      <p class="alert warn" role="status">{{ tr('settings.einige_aenderungen_sind_gespeichert') }}
        <button type="button" class="link" (click)="confirmRestart.set(true)">{{ tr('settings.jetzt_neu_starten') }}</button></p>
    }
    @if (confirmRestart()) {
      <p class="alert" role="alertdialog">{{ tr('settings.die_app_ist_beim') }}
        <button type="button" class="link danger" (click)="restartApp()">{{ tr('settings.neu_starten') }}</button>
        <button type="button" class="link" (click)="confirmRestart.set(false)">{{ tr('control.abbrechen') }}</button></p>
    }

      <!-- ------------------------------------------------------ Konto -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('account')" [attr.aria-expanded]="open() === 'account'"><h2>{{ tr('auth.konto') }}</h2>
          <span class="sub">@if (session.user(); as u) { {{ u.username }} · {{ roleName(u.role) }} } @else { {{ tr('auth.gast') }} }</span></button>
        @if (open() === 'account') {
          @if (session.user(); as u) {
            <dl class="info">
              <dt>{{ tr('auth.benutzername') }}</dt><dd>{{ u.username }}</dd>
              <dt>{{ tr('auth.rolle') }}</dt><dd>{{ roleName(u.role) }} – {{ tr('auth.rolle_' + u.role + '_text') }}</dd>
              @if (!session.isAdmin()) { <dt>{{ tr('settings.version') }}</dt><dd>{{ appVersion }}</dd> }
            </dl>
            <div class="buttons">
              <a class="btn ghost" routerLink="/passwort">{{ tr('auth.passwort_aendern') }}</a>
              <button type="button" class="link" (click)="logout()">{{ tr('shell.abmelden') }}</button>
            </div>
          } @else {
            <p>{{ tr('auth.gast_text') }}</p>
            <div class="buttons"><a class="btn" routerLink="/login">{{ tr('login.anmelden') }}</a></div>
          }
        }
      </section>
      <!-- ------------------------------------------------------ Benachrichtigungen -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('notif'); push.refresh()" [attr.aria-expanded]="open() === 'notif'"><h2>{{ tr('settings.benachrichtigungen') }}</h2><span class="sub">{{ tr('settings.push_auf_dieses_geraet') }}</span></button>
        @if (open() === 'notif') {
          <h3>{{ tr('settings.dieses_geraet') }}</h3>
          @switch (push.state()) {
            @case ('insecure') { <p class="warnbox">{{ tr('settings.browser_push_funktioniert_nur') }} <b>{{ tr('settings.https') }}</b> {{ tr('settings.oder_localhost_aktuell_wird') }}</p> }
            @case ('unsupported') { <p class="warnbox">{{ tr('settings.dieser_browser_unterstuetzt_keine') }}</p> }
            @case ('denied') { <p class="warnbox">{{ tr('settings.benachrichtigungen_sind_fuer_diese') }}</p> }
            @case ('on') {
              <p class="okbox">{{ tr('settings.aktiv_auf_diesem_geraet', {p0: (push.devices()), p1: (push.devices() === 1 ? tr('log.geraet') : tr('control.geraete'))}) }}</p>
              <div class="buttons"><button type="button" class="btn" [disabled]="push.busy()" (click)="push.test()">{{ tr('settings.testnachricht_senden') }}</button>
                <button type="button" class="btn ghost" [disabled]="push.busy()" (click)="push.disable()">{{ tr('settings.auf_diesem_geraet_ausschalten') }}</button></div>
            }
            @default { <button type="button" class="btn" [disabled]="push.busy()" (click)="push.enable()">{{ tr('settings.auf_diesem_geraet_aktivieren') }}</button> }
          }
          @if (push.error()) { <p class="err" role="alert">{{ push.error() }}</p> }
          @if (!push.contactSet() && session.isAdmin()) { <p class="warnbox">{{ tr('settings.bitte_unten_deine_e') }}</p> }
          @if (session.whatsapp() && !session.isAdmin()) { <p class="muted hint">{{ tr('wa.also_info') }}</p> }

          @if (data()) {
          <!-- WhatsApp über OpenWA (2.29.0) -->
          <h3>{{ tr('wa.title') }}</h3>
          <label class="check"><input type="checkbox" name="waOn" [(ngModel)]="wa.enabled" /> {{ tr('wa.enable') }}</label>
          @if (wa.enabled) {
            <div class="grid">
              <label class="wide">{{ tr('wa.url') }} <input name="waUrl" [(ngModel)]="wa.url" placeholder="http://192.168.1.20:2785" autocomplete="off" /></label>
              <label class="wide">{{ tr('wa.token') }}
                @if (data()?.openwa?.token?.source === 'env') { <input name="waTok" [value]="tr('wa.token_env')" disabled /> }
                @else { <input type="password" name="waTok" [(ngModel)]="waToken" autocomplete="new-password" [placeholder]="waTokenPlaceholder()" /> }
              </label>
            </div>
            @if (data()?.openwa?.token; as tk) {
              @if (tk.unreadable) { <p class="warnbox">{{ tr('wa.token_unreadable') }}</p> }
              @else if (tk.other_host || (tk.set && waHostChanged())) { <p class="warnbox">{{ tr('wa.token_other_host') }}</p> }
              @else if (tk.set && tk.source === 'app') {
                <p class="muted hint">{{ tk.hint ? tr('wa.token_saved_hint', { h: tk.hint }) : tr('wa.token_saved') }}
                  <button type="button" class="link" (click)="clearWaToken()">{{ tr('wa.token_remove') }}</button></p>
              }
            }
            <div class="grid gap-top">
              <label class="wide">{{ tr('wa.session') }} <input name="waSid" [(ngModel)]="wa.session_id" (ngModelChange)="wa.session_name = null" placeholder="8f3c2b1a-9d4e-4c7a-8b2f-1e6d5a4c3b2a" autocomplete="off" /></label>
            </div>
            <div class="testrow">
              <button type="button" class="link" [disabled]="waBusy()" (click)="loadWaSessions()">{{ tr('wa.load_sessions') }}</button>
              @if (wa.session_name) { <span class="res">{{ wa.session_name }}</span> }
              <span class="res" [attr.data-ok]="ok('waSess')">{{ tests()['waSess'] }}</span>
            </div>
            @if (waSessions(); as list) {
              <label>{{ tr('wa.pick_session') }}
                <select name="waPickS" (change)="pickWaSession($any($event.target).value)">
                  <option value="">{{ tr('wa.pick') }}</option>
                  @for (x of list; track x.id) { <option [value]="x.id">{{ x.name }} · {{ x.status_text }}{{ x.phone ? ' · +' + x.phone : '' }}</option> }
                </select>
              </label>
            }
            <div class="grid gap-top">
              <label class="wide">{{ tr('wa.target') }} <input name="waTo" [(ngModel)]="wa.target" (ngModelChange)="wa.target_name = null" [placeholder]="tr('wa.target_ph')" autocomplete="off" /></label>
            </div>
            @if (waTargetLine(); as line) { <p class="hint res" [attr.data-ok]="line.ok ? '' : 'false'">{{ line.text }}</p> }
            <div class="testrow">
              <button type="button" class="link" [disabled]="waBusy()" (click)="loadWaGroups()">{{ tr('wa.load_groups') }}</button>
              <span class="res" [attr.data-ok]="ok('waGroups')">{{ tests()['waGroups'] }}</span>
            </div>
            @if (waGroups(); as list) {
              <label>{{ tr('wa.pick_group') }}
                <select name="waPickG" (change)="pickWaGroup($any($event.target).value)">
                  <option value="">{{ tr('wa.pick') }}</option>
                  @for (g of list; track g.id) { <option [value]="g.id">{{ g.name }}</option> }
                </select>
              </label>
            }
            <div class="checks col">
              <label class="check"><input type="checkbox" name="waMon" [(ngModel)]="wa.monitor" /> {{ tr('wa.monitor') }}</label>
            </div>
            @if (wa.monitor) {
              <div class="grid"><label>{{ tr('wa.monitor_after') }} <input type="number" min="1" max="1440" name="waMonAfter" [(ngModel)]="wa.monitor_after_min" /></label></div>
            }
            <div class="buttons"><button type="button" class="btn ghost" [disabled]="waBusy()" (click)="testWa()">{{ tr('wa.test') }}</button></div>
            @if (waResult(); as r) {
              <ul class="steps" role="status">
                @for (s of r.steps; track s.key) { <li [attr.data-ok]="s.ok === null ? '' : s.ok">{{ s.ok === true ? '✓' : s.ok === false ? '✗' : '–' }} {{ s.text }}</li> }
              </ul>
            }
            @if (data()?.openwa; as st) {
              @if (waState(st); as line) { <p [class]="line.bad ? 'warnbox' : 'muted hint'">{{ line.text }}</p> }
              @if (st.recent.length) {
                <details class="recent">
                  <summary>{{ tr('wa.recent', { n: st.recent.length }) }}</summary>
                  <ul>
                    @for (m of st.recent; track m.id) {
                      <li [attr.data-state]="m.state"><span class="when">{{ when(m.time) }} · </span><b>{{ m.title }}</b> · {{ waMsgState(m) }}@if (m.error) { <span class="muted"> · {{ m.error }}</span> }</li>
                    }
                  </ul>
                </details>
              }
            }
            <p class="muted hint">{{ tr('wa.hint_key') }}</p>
            <p class="muted hint">{{ tr('wa.hint_number') }}</p>
          }

          <h3>{{ tr('settings.was_gemeldet_wird') }}</h3>
          @if (!wa.enabled) {
            <div class="checks col">
              @for (r of notifRows(); track r.key) {
                @if (r.push) { <label class="check"><input type="checkbox" [name]="'n_' + r.key" [attr.name]="'n_' + r.key" [(ngModel)]="notif[r.key]" /> {{ tr(r.label) }}</label> }
              }
            </div>
          } @else {
            <div class="matrix" role="group" [attr.aria-label]="tr('settings.was_gemeldet_wird')">
              <span></span><span class="mh">{{ tr('wa.col_push') }}</span><span class="mh">{{ tr('wa.col_wa') }}</span>
              @for (r of notifRows(); track r.key) {
                <span class="ml">{{ tr(r.label) }}</span>
                @if (r.push) { <input type="checkbox" [name]="'n_' + r.key" [attr.name]="'n_' + r.key" [(ngModel)]="notif[r.key]" [attr.aria-label]="tr('wa.col_push') + ': ' + tr(r.label)" /> }
                @else { <span class="na" [title]="tr('wa.push_vacation')">–</span> }
                <input type="checkbox" [name]="'w_' + r.key" [attr.name]="'w_' + r.key" [(ngModel)]="wa.send[r.key]" [attr.aria-label]="tr('wa.col_wa') + ': ' + tr(r.label)" />
              }
            </div>
          }
          <div class="grid">
            <label>{{ tr('settings.taegliche_uebersicht_um') }} <input type="time" name="ntime" [(ngModel)]="notif.reminder_time" /></label>
            <label>{{ tr('settings.alarm_wiederholen_nach_std') }} <input type="number" name="nrep" [(ngModel)]="notif.repeat_hours" /></label>
            <label>{{ tr('settings.verbindungsalarm_nach_min') }} <input type="number" min="1" name="ncon" [(ngModel)]="notif.connection_after_min" /></label>
            <label>{{ tr('settings.hysterese_temperatur_c') }} <input type="number" step="0.1" min="0" name="nhys" [(ngModel)]="notif.hysteresis_c" /></label>
            <label class="wide">{{ tr('settings.absender_e_mail_adresse') }} <input name="nmail" [placeholder]="tr('settings.du_beispiel_de')" [(ngModel)]="notif.contact" /></label>
          </div>
          <p class="muted hint">{{ tr('settings.alarm_hinweis_grenzwerte') }}</p>
          @if (wcOn) {
          <h3>{{ tr('settings.wc_temp_title') }}</h3>
          <div class="checks col">
            <label class="check"><input type="checkbox" name="nwcp" [(ngModel)]="notif.waterchange_temp_pause" /> {{ tr('settings.wc_temp_pause') }}</label>
          </div>
          @if (notif.waterchange_temp_pause) {
          <div class="grid">
            <label>{{ tr('settings.wc_temp_after') }} <input type="number" min="0" max="240" name="nwca" [(ngModel)]="notif.waterchange_temp_after_min" /></label>
          </div>
          }
          <p class="muted hint">{{ tr('settings.wc_temp_hint') }}</p>
          }
          @if (session.on('vacation')) {
          <h3>{{ tr('settings.urlaubsmodus') }}</h3>
          <div class="grid">
            <label>{{ tr('settings.urlaub_bericht_um') }} <input type="time" name="vtime" [(ngModel)]="notif.vacation_report_time" /></label>
            <label>{{ tr('settings.urlaub_wiederholen_std') }} <input type="number" min="1" name="vrep" [(ngModel)]="notif.vacation_repeat_hours" /></label>
            <label>{{ tr('settings.urlaub_verbindung_min') }} <input type="number" min="1" name="vcon" [(ngModel)]="notif.vacation_connection_after_min" /></label>
          </div>
          <p class="muted hint">{{ tr('settings.urlaub_hinweis') }}</p>
          }
          <ng-container *ngTemplateOutlet="actions; context: { save: 'saveNotif', secs: ['notifications', 'openwa'] }" />
          }
        }
      </section>

      <!-- ------------------------------------------------------ Angemeldete Geräte -->
      <section class="card">
          <button type="button" class="head" (click)="toggle('auth'); loadSessions()" [attr.aria-expanded]="open() === 'auth'"><h2>{{ tr('settings.angemeldete_geraete') }}</h2><span class="sub">{{ tr('settings.anmeldungen_verwalten') }}</span></button>
          @if (open() === 'auth') {
            @if (session.isAdmin()) {
              <label class="check"><input type="checkbox" name="allsess" [ngModel]="allSessions()" (ngModelChange)="allSessions.set($event); loadSessions()" /> {{ tr('auth.geraete_aller_benutzer') }}</label>
            }
            @if (sessErr()) { <p class="err" role="alert">{{ sessErr() }}</p> }
            <ul class="sessions">
              @for (s of sessions(); track s.id) {
                <li>
                  <div class="sess">
                    <b>{{ deviceName(s.user_agent) }}</b>
                    @if (allSessions()) { <span class="when">{{ s.user }}</span> }
                    @if (s.current) { <span class="tag">{{ tr('settings.dieses_geraet_markierung') }}</span> }
                    <span class="when">{{ tr('settings.angemeldet_seit', {p0: when(s.created)}) }} · {{ tr('settings.zuletzt_aktiv', {p0: when(s.last_seen)}) }}</span>
                  </div>
                  @if (!s.current) { <button type="button" class="link danger" [disabled]="sessBusy()" (click)="revokeOne(s.id)">{{ tr('settings.geraet_abmelden') }}</button> }
                </li>
              }
            </ul>
            @if (sessMsg()) { <p class="okbox" role="status">{{ sessMsg() }}</p> }
            <div class="buttons">
              <button type="button" class="btn ghost" [disabled]="sessBusy() || ownSessions() < 2" (click)="revokeOthers()">{{ tr('settings.andere_geraete_abmelden') }}</button>
              <button type="button" class="link danger" [disabled]="sessBusy()" (click)="logoutEverywhere()">{{ tr('settings.ueberall_abmelden') }}</button>
            </div>
            <p class="muted hint">{{ tr('settings.geraete_hinweis') }}</p>
          }
        </section>

      <!-- ------------------------------------------------------ Benutzer (Admin) -->
      @if (session.isAdmin()) {
      <section class="card">
        <button type="button" class="head" (click)="toggle('users'); loadUsers()" [attr.aria-expanded]="open() === 'users'"><h2>{{ tr('auth.benutzer') }}</h2><span class="sub">{{ tr('auth.benutzer_sub') }}</span></button>
        @if (open() === 'users') {
          @if (userList(); as ul) {
            <label class="check"><input type="checkbox" name="guest" [ngModel]="ul.guest_access" (ngModelChange)="setGuest($event)" [disabled]="userBusy()" /> {{ tr('auth.gastzugang') }}</label>
            <p class="muted hint">{{ tr('auth.gastzugang_text') }}</p>
            <ul class="users">
              @for (u of ul.users; track u.id) {
                <li [class.inactive]="!u.active">
                  <div class="urow">
                    <div class="sess">
                      <b>{{ u.username }}</b>
                      @if (u.id === session.user()?.id) { <span class="tag">{{ tr('auth.du') }}</span> }
                      @if (!u.active) { <span class="tag off">{{ tr('auth.deaktiviert') }}</span> }
                      @if (u.must_change_password) { <span class="tag warn">{{ tr('auth.muss_passwort_aendern') }}</span> }
                      <span class="when">{{ u.last_login ? tr('auth.zuletzt_angemeldet', { p0: when(u.last_login) }) : tr('auth.noch_nie_angemeldet') }}</span>
                    </div>
                    <select [name]="'role' + u.id" [ngModel]="u.role" (ngModelChange)="setRole(u, $event)" [disabled]="userBusy() || u.id === session.user()?.id" [attr.aria-label]="tr('auth.rolle')">
                      @for (r of ul.roles; track r) { <option [value]="r">{{ roleName(r) }}</option> }
                    </select>
                  </div>
                  @if (u.id !== session.user()?.id) {
                    <div class="uactions">
                      <button type="button" class="link" [disabled]="userBusy()" (click)="toggleActive(u)">{{ u.active ? tr('auth.deaktivieren') : tr('auth.aktivieren') }}</button>
                      <button type="button" class="link" [disabled]="userBusy()" (click)="resetFor.set(resetFor() === u.id ? null : u.id); resetPw = ''">{{ tr('auth.passwort_zuruecksetzen') }}</button>
                      @if (deleting() === u.id) {
                        <button type="button" class="link danger" [disabled]="userBusy()" (click)="removeUser(u)">{{ tr('auth.wirklich_loeschen', { u: u.username }) }}</button>
                        <button type="button" class="link" (click)="deleting.set(null)">{{ tr('control.abbrechen') }}</button>
                      } @else { <button type="button" class="link danger" [disabled]="userBusy()" (click)="deleting.set(u.id)">{{ tr('auth.loeschen') }}</button> }
                    </div>
                    @if (resetFor() === u.id) {
                      <div class="inline">
                        <input type="password" [name]="'reset' + u.id" autocomplete="new-password" [(ngModel)]="resetPw" [placeholder]="tr('auth.neues_passwort')" />
                        <button type="button" class="btn" [disabled]="userBusy() || resetPw.length < ul.min_password" (click)="resetPassword(u)">{{ tr('schedules.speichern') }}</button>
                      </div>
                      <p class="muted hint">{{ tr('auth.zuruecksetzen_text') }}</p>
                    }
                  }
                </li>
              }
            </ul>
            <h3>{{ tr('auth.neuer_benutzer') }}</h3>
            <div class="grid">
              <label>{{ tr('auth.benutzername') }} <input name="nu" autocomplete="off" autocapitalize="none" [(ngModel)]="newUser.username" /></label>
              <label>{{ tr('auth.start_passwort') }} <input name="np" type="password" autocomplete="new-password" [(ngModel)]="newUser.password" /></label>
              <label>{{ tr('auth.rolle') }}
                <select name="nr" [(ngModel)]="newUser.role">@for (r of ul.roles; track r) { <option [value]="r">{{ roleName(r) }}</option> }</select>
              </label>
            </div>
            <p class="muted hint">{{ tr('auth.neuer_benutzer_text', { n: ul.min_password }) }}</p>
            <div class="buttons"><button type="button" class="btn" [disabled]="userBusy() || !newUser.username.trim() || newUser.password.length < ul.min_password" (click)="createUser()">{{ tr('auth.anlegen') }}</button></div>
            <p class="muted hint">{{ tr('auth.rollen_text') }}</p>
          }
          @if (userErr()) { <p class="err" role="alert">{{ userErr() }}</p> }
          @if (userMsg()) { <p class="okbox" role="status">{{ userMsg() }}</p> }
        }
      </section>
      }

      <!-- ------------------------------------------------------ Daten exportieren (alle Rollen) -->
      @if (session.on('export')) {
      <section class="card">
        <button type="button" class="head" (click)="toggle('export')" [attr.aria-expanded]="open() === 'export'"><h2>{{ tr('export.titel') }}</h2><span class="sub">{{ tr('export.sub') }}</span></button>
        @if (open() === 'export') {
          <p class="muted hint">{{ tr('export.hinweis') }}</p>
          <ul class="exports">
            <li><span>{{ tr('export.temperatur_30') }}</span><app-export-button path="temperature" [params]="{ range: '30d' }" /></li>
            <li><span>{{ tr('export.temperatur_90') }}</span><app-export-button path="temperature" [params]="{ range: '90d' }" /></li>
            <li><span>{{ tr('export.wasserwerte') }}</span><app-export-button path="water-values" /></li>
            <li><span>{{ tr('export.wasserwechsel') }}</span><app-export-button path="water-changes" /></li>
            <li><span>{{ tr('export.schaltprotokoll') }}</span><app-export-button path="log" [params]="{ range: '90d' }" /></li>
            @if (session.on('maintenance')) { <li><span>{{ tr('export.wartung') }}</span><app-export-button path="maintenance" /></li> }
            <li><span>{{ tr('export.kosten') }}</span><app-export-button path="costs" /></li>
            @if (session.on('supplies')) {
              <li><span>{{ tr('export.vorrat_bestand') }}</span><app-export-button path="supplies/stock" /></li>
              <li><span>{{ tr('export.vorrat_buchungen') }}</span><app-export-button path="supplies" /></li>
            }
            @if (session.on('journal')) { <li><span>{{ tr('jr.title') }}</span><app-export-button path="journal" /></li> }
            @if (session.on('stock')) {
              <li><span>{{ tr('st.title') }}</span><app-export-button path="stock" /></li>
              <li><span>{{ tr('st.export_events_label') }}</span><app-export-button path="stock-events" /></li>
            }
          </ul>
        }
      </section>
      }

      <!-- ------------------------------------------------------ Sicherung (Admin) -->
      @if (session.isAdmin()) {
      <section class="card">
        <button type="button" class="head" (click)="toggle('backup'); loadBackups()" [attr.aria-expanded]="open() === 'backup'"><h2>{{ tr('backup.titel') }}</h2><span class="sub">{{ tr('backup.sub') }}</span></button>
        @if (open() === 'backup') {
          @if (backupList(); as bl) {
            @if (!bl.available) { <p class="warnbox">{{ bl.note }}</p> } @else {
              <dl class="info">
                <dt>{{ tr('settings.datenbank') }}</dt><dd>{{ size(bl.db_size) }}</dd>
                <dt>{{ tr('backup.ordner') }}</dt><dd>{{ bl.folder }}</dd>
              </dl>
              <div class="buttons"><button type="button" class="btn" [disabled]="bkBusy()" (click)="createBackup()">{{ tr('backup.jetzt_sichern') }}</button></div>
              <ul class="sessions">
                @for (b of bl.backups; track b.name) {
                  <li class="bk">
                    <div class="sess">
                      <b>{{ when(b.time) }}</b>
                      <span class="tag" [class.off]="b.kind !== 'manuell'">{{ tr('backup.art_' + kindKey(b.kind)) }}</span>
                      <span class="when">{{ b.name }} · {{ size(b.size) }}</span>
                    </div>
                    <div class="uactions">
                      <button type="button" class="link" [disabled]="bkBusy()" (click)="download(b)">{{ tr('backup.herunterladen') }}</button>
                      @if (confirmRestore() === b.name) {
                        <button type="button" class="link danger" [disabled]="bkBusy()" (click)="restore(b)">{{ tr('backup.wirklich_wiederherstellen') }}</button>
                        <button type="button" class="link" (click)="confirmRestore.set(null)">{{ tr('control.abbrechen') }}</button>
                      } @else {
                        <button type="button" class="link" [disabled]="bkBusy()" (click)="confirmRestore.set(b.name); confirmDelete.set(null)">{{ tr('backup.wiederherstellen') }}</button>
                      }
                      @if (confirmDelete() === b.name) {
                        <button type="button" class="link danger" [disabled]="bkBusy()" (click)="removeBackup(b)">{{ tr('backup.wirklich_loeschen') }}</button>
                        <button type="button" class="link" (click)="confirmDelete.set(null)">{{ tr('control.abbrechen') }}</button>
                      } @else {
                        <button type="button" class="link danger" [disabled]="bkBusy()" (click)="confirmDelete.set(b.name); confirmRestore.set(null)">{{ tr('auth.loeschen') }}</button>
                      }
                    </div>
                  </li>
                } @empty { <li class="muted">{{ tr('backup.keine') }}</li> }
              </ul>
              <h3>{{ tr('backup.auto_title') }}</h3>
              @if (bl.auto?.time) {
                @if (bl.auto?.error) { <p class="warnbox" role="alert">{{ tr('backup.auto_fehler', { t: when(bl.auto!.time!), e: bl.auto!.error! }) }}</p> }
                @else { <p class="muted">{{ tr('backup.auto_zuletzt', { t: when(bl.auto!.time!) }) }}@if (bl.auto?.copied_to) { {{ tr('backup.auto_kopiert', { p: bl.auto!.copied_to! }) }} }</p> }
              }
              <label class="check"><input type="checkbox" name="bkAuto" [(ngModel)]="bk.auto" /> {{ tr('backup.auto_an') }}</label>
              <div class="grid">
                <label>{{ tr('backup.auto_zeit') }} <input type="time" name="bkTime" [(ngModel)]="bk.time" /></label>
                <label>{{ tr('backup.auto_tage') }} <input type="number" min="1" max="90" name="bkDays" [(ngModel)]="bk.keep_days" /></label>
                <label>{{ tr('backup.auto_wochen') }} <input type="number" min="0" max="52" name="bkWeeks" [(ngModel)]="bk.keep_weeks" /></label>
                <label class="wide">{{ tr('backup.auto_kopie') }} <input name="bkCopy" [(ngModel)]="bk.copy_to" placeholder="/mnt/nas/aquarium" /></label>
              </div>
              <p class="muted hint">{{ tr('backup.auto_hinweis') }}</p>
              <ng-container *ngTemplateOutlet="actions; context: { save: 'saveBackupCfg', secs: ['backup'] }" />
              <h3>{{ tr('backup.aus_datei') }}</h3>
              <input type="file" accept=".db,.sqlite,.sqlite3" [disabled]="bkBusy()" (change)="pickFile($event)" />
              @if (uploadFile(); as f) {
                <div class="buttons">
                  <button type="button" class="btn danger" [disabled]="bkBusy()" (click)="restoreFile()">{{ tr('backup.datei_wiederherstellen', { f: f.name }) }}</button>
                  <button type="button" class="link" (click)="uploadFile.set(null)">{{ tr('control.abbrechen') }}</button>
                </div>
              }
              <p class="muted hint">{{ tr('backup.hinweis') }}</p>
              @if (!bl.supervised) { <p class="warnbox">{{ tr('backup.ohne_dienst') }}</p> }
            }
          }
          @if (bkErr()) { <p class="err" role="alert">{{ bkErr() }}</p> }
          @if (bkMsg()) { <p class="okbox" role="status">{{ bkMsg() }}</p> }
        }
      </section>
      }

    @if (data(); as d) {
      @if (d.invalid?.length) {
        <p class="warnbox" role="alert">{{ tr('settings.ungueltig', { list: invalidText(d.invalid!) }) }}</p>
      }
      <!-- ------------------------------------------------------ Funktionen -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('features')" [attr.aria-expanded]="open() === 'features'"><h2>{{ tr('feat.title') }}</h2>
          <span class="sub">{{ tr('feat.sub', { n: featuresOn(), m: featureList.length }) }}</span></button>
        @if (open() === 'features') {
          <p class="muted hint">{{ tr('feat.hint') }}</p>
          <ul class="features">
            @for (f of featureList; track f) {
              <li>
                <label class="check"><input type="checkbox" [name]="'feat_' + f" [(ngModel)]="feat[f]" /> <b>{{ tr('feat.' + f) }}</b></label>
                <span class="muted">{{ tr('feat.' + f + '_off') }}</span>
              </li>
            }
          </ul>
          <ng-container *ngTemplateOutlet="actions; context: { save: 'saveFeatures', secs: ['features'] }" />
        }
      </section>

      <!-- ------------------------------------------------------ Allgemein -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('general')" [attr.aria-expanded]="open() === 'general'"><h2>{{ tr('settings.allgemein') }}</h2><span class="sub">{{ tr('settings.becken_strom_und_wasserpreis') }}</span></button>
        @if (open() === 'general') {
          <div class="grid">
            <label>{{ tr('settings.beckeninhalt_liter') }} <input type="number" step="any" name="vol" [(ngModel)]="g.volume" /></label>
            <label>{{ tr('settings.strompreis_pro_kwh') }} <input type="number" step="any" name="price" [(ngModel)]="g.price" /></label>
            <label>{{ tr('settings.wasserpreis_pro_m') }} <input type="number" step="any" name="wprice" placeholder="z. B. 2,10" [(ngModel)]="g.waterPrice" /></label>
            <label>{{ tr('settings.abwasserpreis_pro_m_optional') }} <input type="number" step="any" name="sprice" placeholder="z. B. 2,80" [(ngModel)]="g.sewagePrice" /></label>
            <label>{{ tr('settings.breitengrad') }} <input type="number" step="any" name="lat" placeholder="z. B. 51.26" [(ngModel)]="g.lat" /></label>
            <label>{{ tr('settings.laengengrad') }} <input type="number" step="any" name="lon" placeholder="z. B. 9.42" [(ngModel)]="g.lon" /></label>
            <label>{{ tr('unit.label') }}
              <select name="tunit" [(ngModel)]="g.unit"><option value="C">{{ tr('unit.c') }}</option><option value="F">{{ tr('unit.f') }}</option></select>
            </label>
          </div>
          <p class="muted hint">{{ tr('unit.hint') }}</p>
          <p class="muted hint">{{ tr('settings.wasser_und_abwasserpreis_zu') }}</p>
          <h3>{{ tr('settings.preise_von_aussen_ueber') }}</h3>
          <div class="grid">
            <div class="wide meter">
              <label>{{ tr('settings.strompreis_datenpunkt') }}<input name="psE" [(ngModel)]="g.psElec" [placeholder]="tr('settings.leer_fester_preis_von')" /></label>
              <label>{{ tr('settings.einheit') }} <select name="psU" [(ngModel)]="g.psUnit"><option value="EUR">{{ tr('settings.kwh') }}</option><option value="ct">{{ tr('settings.ct_kwh') }}</option></select></label>
            </div>
            <div class="testrow wide"><button type="button" class="link" (click)="testState('psE', g.psElec || '')">{{ tr('settings.datenpunkt_testen') }}</button><span class="res" [attr.data-ok]="ok('psE')">{{ tests()['psE'] }}</span></div>
            <label class="wide">{{ tr('settings.wasserpreis_datenpunkt_pro_m') }}<input name="psW" [(ngModel)]="g.psWater" [placeholder]="tr('settings.leer_fester_preis_von')" /></label>
            <div class="testrow wide"><button type="button" class="link" (click)="testState('psW', g.psWater || '')">{{ tr('settings.datenpunkt_testen') }}</button><span class="res" [attr.data-ok]="ok('psW')">{{ tests()['psW'] }}</span></div>
            <label class="wide">{{ tr('settings.abwasserpreis_datenpunkt_pro_m') }}<input name="psS" [(ngModel)]="g.psSewage" [placeholder]="tr('settings.leer_fester_preis_von')" /></label>
            <div class="testrow wide"><button type="button" class="link" (click)="testState('psS', g.psSewage || '')">{{ tr('settings.datenpunkt_testen') }}</button><span class="res" [attr.data-ok]="ok('psS')">{{ tests()['psS'] }}</span></div>
          </div>
          <p class="muted hint">{{ tr('settings.mit_einem_datenpunkt_uebernimmt') }}</p>
          <p class="muted hint">{{ tr('settings.der_standort_wird_nur') }}</p>
          <ng-container *ngTemplateOutlet="actions; context: { save: 'saveGeneral', secs: ['tank', 'electricity', 'water', 'price_sources', 'location', 'display'] }" />
        }
      </section>

      <!-- ------------------------------------------------------ Temperatur -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('temp')" [attr.aria-expanded]="open() === 'temp'"><h2>{{ tr('settings.temperatur_amp_heizstab_schutz') }}</h2><span class="sub">{{ tr('settings.sensor_grenzwerte_failsafe') }}</span></button>
        @if (open() === 'temp') {
          <h3>{{ tr('settings.temperatursensor_influxdb') }}</h3>
          <div class="grid">
            <label>{{ tr('settings.bucket') }} <input name="sb" [(ngModel)]="t.series.bucket" /></label>
            <label class="wide">{{ tr('settings.measurement_meist_die_iobroker') }} <input name="sm" [(ngModel)]="t.series.measurement" /></label>
            <label>{{ tr('settings.field') }} <input name="sf" [(ngModel)]="t.series.field" /></label>
          </div>
          <div class="testrow"><button type="button" class="link" (click)="testSeries('series', t.series.measurement, t.series.bucket, t.series.field)">{{ tr('settings.messreihe_testen') }}</button><span class="res" [attr.data-ok]="ok('series')">{{ tests()['series'] }}</span></div>

          <h3>{{ tr('sensor.set_title') }}</h3>
          <div class="grid">
            <label class="wide">{{ tr('temp.fb_state') }} <input name="tfb" [(ngModel)]="tsrc.fallback_state" [placeholder]="tr('temp.fb_placeholder')" /></label>
          </div>
          @if (innerTemp(tsrc.fallback_state)) { <p class="warnbox" role="status">{{ tr('sensor.inner_temp') }}</p> }
          <div class="testrow">
            <button type="button" class="link" (click)="testState('tfb', tsrc.fallback_state || '')">{{ tr('settings.datenpunkt_testen') }}</button><span class="res" [attr.data-ok]="ok('tfb')">{{ tests()['tfb'] }}</span>
            <button type="button" class="link" (click)="suggestSensor()">{{ tr('sensor.suggest') }}</button><span class="res" [attr.data-ok]="ok('suggest')">{{ tests()['suggest'] }}</span>
          </div>
          <p class="muted hint">{{ tr('temp.fb_hint') }}</p>
          <div class="grid gap-top">
            <label class="wide">{{ tr('sensor.url') }} <input name="tsu" [(ngModel)]="tsrc.shelly_url" placeholder="http://172.16.1.50" /></label>
            <label>{{ tr('sensor.component') }} <input type="number" min="0" max="999" name="tsc" [(ngModel)]="tsrc.shelly_component" /></label>
            <label class="wide">{{ tr('sensor.online') }} <input name="tso" [(ngModel)]="tsrc.online_state" [placeholder]="tr('sensor.online_ph')" /></label>
            <label class="wide">{{ tr('sensor.heartbeat') }} <input name="tsh" [(ngModel)]="tsrc.heartbeat_state" [placeholder]="tr('sensor.heartbeat_ph')" /></label>
            <label>{{ tr('sensor.hb_timeout') }} <input type="number" min="1" max="60" name="tst" [(ngModel)]="tsrc.heartbeat_timeout_min" /></label>
            <label>{{ tr('sensor.notify_after') }} <input type="number" min="0" max="60" name="tsn" [(ngModel)]="tsrc.notify_after_min" /></label>
            <label class="wide">{{ tr('sensor.on_fault') }}
              <select name="tsf" [(ngModel)]="tsrc.on_fault">
                <option value="thermostat">{{ tr('sensor.on_fault_thermostat') }}</option>
                <option value="off">{{ tr('sensor.on_fault_off') }}</option>
              </select>
            </label>
          </div>
          <div class="testrow"><button type="button" class="link" (click)="testSensor()">{{ tr('sensor.test') }}</button><span class="res" [attr.data-ok]="ok('sensor')">{{ tests()['sensor'] }}</span></div>
          @for (x of sensorHints(); track x) { <p class="warnbox">{{ x }}</p> }
          <p class="muted hint">{{ tr('sensor.hint') }}</p>
          <p class="muted hint">{{ tr('sensor.hint_pass') }}</p>
          @if (data()?.info?.demo) {
            <div class="testrow sim">
              <span class="muted">{{ tr('sensor.sim') }}</span>
              <button type="button" class="link" (click)="simulate('offline')">{{ tr('sensor.sim_offline') }}</button>
              <button type="button" class="link" (click)="simulate('read')">{{ tr('sensor.sim_read') }}</button>
              <button type="button" class="link" (click)="simulate('silent')">{{ tr('sensor.sim_silent') }}</button>
              <button type="button" class="link" (click)="simulate(null)">{{ tr('sensor.sim_end') }}</button>
            </div>
            @if (tests()['sim']) { <p class="res" role="status">{{ tests()['sim'] }}</p> }
          }

          <h3>{{ tr('settings.grenzwerte') }}</h3>
          <div class="grid">
            <label>{{ tr('settings.mindestens_c') }} <input type="number" step="any" name="lmin" [(ngModel)]="t.limits.min" /></label>
            <label>{{ tr('settings.hoechstens_c') }} <input type="number" step="any" name="lmax" [(ngModel)]="t.limits.max" /></label>
            <label>{{ tr('settings.zielwert_c') }} <input type="number" step="any" name="ltar" [(ngModel)]="t.limits.target" /></label>
            <label>{{ tr('settings.toleranz_bis_alarm_c') }} <input type="number" step="any" name="lwarn" [(ngModel)]="t.limits.warn_margin" /></label>
            <label>{{ tr('settings.messwert_veraltet_nach_min') }} <input type="number" name="lstale" [(ngModel)]="t.limits.stale_after_min" /></label>
          </div>

          <h3>{{ tr('heat.set_title') }}</h3>
          <div class="grid">
            <label class="wide">{{ tr('heat.set_device') }}
              <select name="hd" [(ngModel)]="h.device">
                <option [ngValue]="null">{{ tr('heat.set_none') }}</option>
                @for (r of devices; track r.key) { @if (!r.isNew) { <option [ngValue]="r.key">{{ r.name || r.key }}</option> } }
              </select>
            </label>
          </div>
          @if (h.device) {
            <div class="grid">
              <label>{{ tr('heat.set_hyst') }} <input type="number" step="0.05" min="0.05" name="hhy" [(ngModel)]="h.hysteresis_c" /></label>
              <label>{{ tr('heat.set_min_on') }} <input type="number" step="any" min="0" name="hmon" [(ngModel)]="h.min_on_min" /></label>
              <label>{{ tr('heat.set_min_off') }} <input type="number" step="any" min="0" name="hmoff" [(ngModel)]="h.min_off_min" /></label>
              <label>{{ tr('heat.set_pause') }} <input type="number" min="1" name="hpa" [(ngModel)]="h.manual_pause_min" /></label>
              <label>{{ tr('heat.set_no_data') }} <input type="number" min="2" name="hnd" [(ngModel)]="h.no_data_min" /></label>
              <label>{{ tr('heat.set_max_on') }} <input type="number" min="10" name="hmax" [(ngModel)]="h.max_on_min" /></label>
              <label>{{ tr('heat.set_retry') }} <input type="number" min="0" name="hre" [(ngModel)]="h.retry_after_min" /></label>
              <label>{{ tr('heat.set_wc_max') }} <input type="number" min="10" name="hwcm" [(ngModel)]="h.waterchange_max_on_min" /></label>
              <label>{{ tr('heat.set_wc_window') }} <input type="number" step="any" min="0" name="hwcw" [(ngModel)]="h.waterchange_window_h" /></label>
            </div>
            <p class="muted hint">{{ tr('heat.set_hint', { lo: fmtN((t.limits.target ?? 0) - (h.hysteresis_c ?? 0), 2), hi: fmtN((t.limits.target ?? 0) + (h.hysteresis_c ?? 0), 2), v: fmtN(t.limits.target ?? 0, 2) }) }}</p>
            <p class="muted hint">{{ tr('heat.set_hint_wc') }}</p>
          } @else {
            <p class="muted hint">{{ tr('heat.set_hint_off') }}</p>
          }

          <h3>{{ tr('settings.failsafe_fuer_den_heizstab') }}</h3>
          <label class="check"><input type="checkbox" name="fs" [(ngModel)]="t.failsafe.enabled" /> {{ tr('settings.failsafe_aktivieren') }}</label>
          <div class="grid">
            @if (h.device) {
              <p class="muted wide">{{ tr('heat.fs_device', { d: devName(h.device) }) }}</p>
            } @else {
              <label>{{ tr('log.geraet') }}
                <select name="fsd" [(ngModel)]="t.failsafe.device">
                  @for (r of devices; track r.key) { <option [value]="r.key">{{ r.name || r.key }}</option> }
                </select>
              </label>
            }
            <label>{{ tr('settings.abschalten_ab_c') }} <input type="number" step="any" name="fsmax" [(ngModel)]="t.failsafe.max_temp" /></label>
            <label>{{ tr('settings.freigabe_unter_c') }} <input type="number" step="any" name="fsrel" [(ngModel)]="t.failsafe.release_temp" /></label>
            <label>{{ tr('settings.auch_abschalten_wenn_kein') }} <input type="number" name="fsnd" [placeholder]="tr('settings.aus')" [(ngModel)]="t.failsafe.off_if_no_data_min" /></label>
          </div>
          <p class="muted hint">{{ tr('settings.zusaetzliche_absicherung_ersetzt_keinen') }}</p>
          @if (monitored()) { <p class="muted hint">{{ tr(tsrc.on_fault === 'off' ? 'sensor.fs_hint_off' : 'sensor.fs_hint_thermostat') }}</p> }
          <ng-container *ngTemplateOutlet="actions; context: { save: 'saveTemp', secs: ['temperature_series', 'temperature_source', 'temperature_limits', 'heating', 'failsafe'] }" />
        }
      </section>

      <!-- ------------------------------------------------------ Geräte -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('devices')" [attr.aria-expanded]="open() === 'devices'"><h2>{{ tr('settings.geraete_steckdosen') }}</h2><span class="sub">{{ tr('settings.geraete_datenpunkte_strom', {p0: (devices.length)}) }}</span></button>
        @if (open() === 'devices') {
          @for (r of devices; track r.key; let i = $index) {
            <div class="dev">
              <div class="devhead"><strong>{{ r.name || tr('settings.neues_geraet') }}</strong>
                @if (!r.isNew && r.key === h.device) { <span class="role">{{ tr('heat.role') }}</span> }
                @if (removing() === r.key) {
                  <button type="button" class="link danger" (click)="removeDevice(i)">{{ tr('settings.wirklich_entfernen') }}</button>
                  <button type="button" class="link" (click)="removing.set(null)">{{ tr('control.abbrechen') }}</button>
                } @else { <button type="button" class="link danger" (click)="removing.set(r.key)">{{ tr('schedules.entfernen') }}</button> }
              </div>
              <div class="grid">
                @if (r.isNew) { <label>{{ tr('settings.schluessel_a_z_0') }} <input [name]="'k' + i" [(ngModel)]="r.key" [placeholder]="tr('settings.z_b_heater')" /></label> }
                <label>{{ tr('schedules.name') }} <input [name]="'n' + i" [(ngModel)]="r.name" /></label>
                <label class="wide">{{ tr('settings.schalt_datenpunkt_iobroker') }}<input [name]="'s' + i" [(ngModel)]="r.switch_id" /></label>
              </div>
              <div class="testrow"><button type="button" class="link" (click)="testState('dev' + i, r.switch_id)">{{ tr('settings.datenpunkt_testen') }}</button><span class="res" [attr.data-ok]="ok('dev' + i)">{{ tests()['dev' + i] }}</span></div>
              <div class="checks">
                <label class="check"><input type="checkbox" [name]="'c' + i" [(ngModel)]="r.confirm_off" /> {{ tr('settings.rueckfrage_beim_ausschalten') }}</label>
                @if (!r.isNew && r.key === h.device) {
                  <span class="muted">{{ tr('heat.no_schedules') }}</span>
                } @else {
                  <label class="check"><input type="checkbox" [name]="'sc' + i" [(ngModel)]="r.schedulable" /> {{ tr('settings.zeitplaene_erlauben') }}</label>
                }
                @if (wcOn) { <label class="check"><input type="checkbox" [name]="'ow' + i" [(ngModel)]="r.off_waterchange" /> {{ tr('settings.off_waterchange') }}</label> }
                @if (feedOn) { <label class="check"><input type="checkbox" [name]="'of' + i" [(ngModel)]="r.off_feeding" /> {{ tr('settings.off_feeding') }}</label> }
              </div>
              <div class="grid">
                <label class="wide">{{ tr('settings.leistung_in_w_measurement') }}<input [name]="'p' + i" [(ngModel)]="r.power" /></label>
                <div class="wide meter">
                  <label>{{ tr('settings.energiezaehler_measurement_optional') }}<input [name]="'e' + i" [(ngModel)]="r.energy" /></label>
                  <label>{{ tr('settings.einheit') }}
                    <select [name]="'u' + i" [(ngModel)]="r.energy_unit"><option value="Wh">{{ tr('settings.wh') }}</option><option value="kWh">{{ tr('power.kwh') }}</option></select>
                  </label>
                </div>
                <label class="wide">{{ tr('settings.schaltzustand_im_iobroker_log') }}<input [name]="'l' + i" [(ngModel)]="r.state" /></label>
              </div>
              <div class="testrow"><button type="button" class="link" (click)="testSeries('dp' + i, r.power, null, 'value')" [disabled]="!r.power.trim()">{{ tr('settings.leistung_testen') }}</button><span class="res" [attr.data-ok]="ok('dp' + i)">{{ tests()['dp' + i] }}</span></div>
            </div>
          }
          <button type="button" class="link add" (click)="addDevice()">{{ tr('settings.geraet_hinzufuegen') }}</button>
          <ng-container *ngTemplateOutlet="actions; context: { save: 'saveDevices', secs: ['devices'] }" />
        }
      </section>

      <!-- ------------------------------------------------------ Pumpe, Fütterung, Wasserwechsel -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('pump')" [attr.aria-expanded]="open() === 'pump'"><h2>{{ tr('settings.pumpe_fuetterung_amp_wasserwechsel') }}</h2><span class="sub">{{ tr('settings.datenpunkte') }}</span></button>
        @if (open() === 'pump') {
          <h3>{{ tr('settings.stroemungspumpe') }}</h3>
          <label class="check"><input type="checkbox" name="pe" [(ngModel)]="pumpOn" /> {{ tr('settings.pumpe_verwenden') }}</label>
          @if (pumpOn) {
            <div class="grid">
              <label>{{ tr('schedules.name') }} <input name="pn" [(ngModel)]="pump.name" /></label>
              <label>{{ tr('pump.interface') }} <select name="pif" [(ngModel)]="pump.interface"><option value="analog">{{ tr('pump.if_analog') }}</option><option value="smartdrift">{{ tr('pump.if_smartdrift') }}</option></select></label>
              @if (pump.interface === 'smartdrift') {
                <label class="wide">{{ tr('pump.instance') }}<input name="psi" placeholder="aquamedic-smartdrift.0" [(ngModel)]="pump.smartdrift_instance" /></label>
              } @else {
                <label class="wide">{{ tr('settings.drehzahl_datenpunkt_0_100') }}<input name="ps" [(ngModel)]="pump.speed_id" /></label>
              }
              <label>{{ tr('settings.minimum') }} <input type="number" name="pmin" [(ngModel)]="pump.speed_min" /></label>
              <label>{{ tr('settings.maximum') }} <input type="number" name="pmax" [(ngModel)]="pump.speed_max" /></label>
              <label class="wide">{{ tr('settings.leistung_measurement_optional') }}<input name="pp" [(ngModel)]="pumpPower" /></label>
              <div class="wide meter">
                <label>{{ tr('settings.energiezaehler_measurement_optional') }}<input name="pen" [(ngModel)]="pumpEnergy" /></label>
                <label>{{ tr('settings.einheit') }} <select name="pu" [(ngModel)]="pumpUnit"><option value="Wh">{{ tr('settings.wh') }}</option><option value="kWh">{{ tr('power.kwh') }}</option></select></label>
              </div>
            </div>
            @if (pump.interface === 'smartdrift') {
              <div class="testrow"><button type="button" class="link" (click)="testSmartDrift()">{{ tr('pump.test') }}</button><span class="res" [attr.data-ok]="ok('pump')">{{ tests()['pump'] }}</span></div>
              <p class="muted hint">{{ tr('pump.smartdrift_hint') }}</p>
              <p class="muted hint">{{ tr('pump.rinse_settings_hint') }}</p>
            } @else {
              <div class="testrow"><button type="button" class="link" (click)="testState('pump', pump.speed_id)">{{ tr('settings.datenpunkt_testen') }}</button><span class="res" [attr.data-ok]="ok('pump')">{{ tests()['pump'] }}</span></div>
            }
            @if (feedOn || wcOn) {
              <div class="grid">
                @if (feedOn) { <label>{{ tr('settings.pump_feeding_percent') }} <input type="number" min="0" max="100" name="pfp" [placeholder]="tr('settings.unveraendert')" [(ngModel)]="pump.feeding_percent" /></label> }
                @if (wcOn) { <label>{{ tr('settings.pump_wc_percent') }} <input type="number" min="0" max="100" name="pwp" [placeholder]="tr('settings.unveraendert')" [(ngModel)]="pump.waterchange_percent" /></label> }
              </div>
              <p class="muted hint">{{ tr('settings.pump_modes_hint') }}</p>
            }
          }

          <h3>{{ tr('control.fuetterung') }}</h3>
          <label class="check"><input type="checkbox" name="fe" [(ngModel)]="feedOn" /> {{ tr('settings.fuetterungsknopf_verwenden') }}</label>
          @if (feedOn) {
            <div class="grid">
              <label class="wide">{{ tr('settings.trigger_true_starten_false') }}<input name="ft" [(ngModel)]="feed.trigger_id" /></label>
              <label class="wide">{{ tr('settings.aktiv_status') }}<input name="fa" [(ngModel)]="feed.active_id" /></label>
              <label class="wide">{{ tr('settings.restzeit_in_sekunden') }}<input name="fr" [(ngModel)]="feed.remaining_id" /></label>
            </div>
            <div class="testrow"><button type="button" class="link" (click)="testState('feed', feed.active_id)">{{ tr('settings.aktiv_status_testen') }}</button><span class="res" [attr.data-ok]="ok('feed')">{{ tests()['feed'] }}</span></div>
            <label class="check"><input type="checkbox" name="fm" [(ngModel)]="feed.managed" /> {{ tr('settings.managed') }}</label>
            @if (feed.managed) {
              <div class="grid"><label>{{ tr('settings.feed_duration') }} <input type="number" min="1" max="60" name="fdm" [(ngModel)]="feed.duration_min" /></label></div>
            }
          }

          <h3>{{ tr('settings.wasserwechsel_modus') }}</h3>
          <label class="check"><input type="checkbox" name="we" [(ngModel)]="wcOn" /> {{ tr('settings.wasserwechsel_knopf_verwenden') }}</label>
          @if (wcOn) {
            <div class="grid">
              <label class="wide">{{ tr('settings.trigger_true_starten_false2') }}<input name="wt" [(ngModel)]="wc.trigger_id" /></label>
              <label class="wide">{{ tr('settings.aktiv_status') }}<input name="wa" [(ngModel)]="wc.active_id" /></label>
            </div>
            <div class="testrow"><button type="button" class="link" (click)="testState('wc', wc.active_id)">{{ tr('settings.aktiv_status_testen') }}</button><span class="res" [attr.data-ok]="ok('wc')">{{ tests()['wc'] }}</span></div>
            <label class="check"><input type="checkbox" name="wm" [(ngModel)]="wc.managed" /> {{ tr('settings.managed') }}</label>
          }
          @if ((feedOn && feed.managed) || (wcOn && wc.managed)) { <p class="muted hint">{{ tr('settings.managed_hint') }}</p> }
          @if (feedOn || wcOn) { <p class="muted hint">{{ tr('settings.modes_devices_hint') }}</p> }
          <ng-container *ngTemplateOutlet="actions; context: { save: 'savePump', secs: ['pump', 'feeding', 'waterchange'] }" />
        }
      </section>

      <!-- ------------------------------------------------------ Zeitpläne -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('sched')" [attr.aria-expanded]="open() === 'sched'"><h2>{{ tr('control.zeitplaene') }}</h2><span class="sub">{{ tr('settings.abgleich_und_manuelles_schalten') }}</span></button>
        @if (open() === 'sched') {
          <div class="grid">
            <label>{{ tr('settings.abgleich_alle_sekunden') }} <input type="number" name="si" [(ngModel)]="sched.interval_s" /></label>
          </div>
          <label class="check"><input type="checkbox" name="so" [(ngModel)]="sched.external_overrides" /> {{ tr('settings.schalten_von_aussen_shelly') }}</label>
          <ng-container *ngTemplateOutlet="actions; context: { save: 'saveSched', secs: ['scheduler'] }" />
        }
      </section>

      <!-- ------------------------------------------------------ Wasserwerte aus LabCom -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('labcom')" [attr.aria-expanded]="open() === 'labcom'"><h2>{{ tr('lab.title') }}</h2><span class="sub">{{ tr('lab.sub') }}</span></button>
        @if (open() === 'labcom') { <app-labcom-settings /> }
      </section>

      <!-- ------------------------------------------------------ Leitungswasser & Salz -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('tap')" [attr.aria-expanded]="open() === 'tap'"><h2>{{ tr('settings.leitungswasser_amp_salz') }}</h2><span class="sub">{{ tr('settings.grundlage_fuer_den_salzrechner') }}</span></button>
        @if (open() === 'tap') {
          <h3>{{ tr('settings.leitungswasser') }}</h3>
          <div class="grid">
            <label>{{ tr('settings.kh_dh') }} <input type="number" step="any" name="tk" [(ngModel)]="tap.kh" /></label>
            <label>{{ tr('settings.gh_dh') }} <input type="number" step="any" name="tg" [(ngModel)]="tap.gh" /></label>
            <label>{{ tr('settings.ph') }} <input type="number" step="any" name="tp" [(ngModel)]="tap.ph" /></label>
          </div>
          <h3>{{ tr('settings.mineralsalz_herstellerangabe') }}: {{ tr('salt.salt1_title') }}</h3>
          <div class="grid">
            <label class="wide">{{ tr('schedules.name') }} <input name="sn" [(ngModel)]="salt.name" /></label>
            <label>{{ tr('settings.gramm') }} <input type="number" step="any" name="sg" [(ngModel)]="salt.grams" /></label>
            <label>{{ tr('settings.in_litern_wasser') }} <input type="number" step="any" name="sl" [(ngModel)]="salt.liters" /></label>
            <label>{{ tr('settings.erhoeht_kh_um_dh') }} <input type="number" step="any" name="sk" [(ngModel)]="salt.delta_kh" /></label>
            <label>{{ tr('settings.erhoeht_gh_um_dh') }} <input type="number" step="any" name="sh" [(ngModel)]="salt.delta_gh" /></label>
          </div>
          <p class="muted hint">{{ tr('settings.beispiel_5_g_in') }}</p>
          <h3>{{ tr('salt.salt2_title') }}</h3>
          <div class="grid">
            <label class="wide">{{ tr('schedules.name') }} <input name="s2n" [(ngModel)]="salt2.name" /></label>
            <label>{{ tr('settings.gramm') }} <input type="number" step="any" name="s2g" [(ngModel)]="salt2.grams" /></label>
            <label>{{ tr('settings.in_litern_wasser') }} <input type="number" step="any" name="s2l" [(ngModel)]="salt2.liters" /></label>
            <label>{{ tr('settings.erhoeht_kh_um_dh') }} <input type="number" step="any" name="s2k" [(ngModel)]="salt2.delta_kh" /></label>
            <label>{{ tr('settings.erhoeht_gh_um_dh') }} <input type="number" step="any" name="s2h" [(ngModel)]="salt2.delta_gh" /></label>
          </div>
          <p class="muted hint">{{ tr('salt.salt2_hint') }}</p>
          <ng-container *ngTemplateOutlet="actions; context: { save: 'saveTap', secs: ['tapwater', 'salt', 'salt2'] }" />
        }
      </section>

      <!-- ------------------------------------------------------ System -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('system')" [attr.aria-expanded]="open() === 'system'"><h2>{{ tr('settings.system') }}</h2><span class="sub">{{ tr('settings.verbindungen_neustart') }} · {{ tr('settings.version') }} {{ appVersion }}@if (updates.status()?.newer) { · <b class="new">{{ tr('update.neu_kurz', { v: updates.status()?.latest }) }}</b> }</span></button>
        @if (open() === 'system') {
          @if (d.info.version !== appVersion) {
            <p class="warnbox" role="alert">{{ tr('settings.version_passt_nicht', {p0: appVersion, p1: d.info.version ?? '?'}) }}</p>
          }
          <dl class="info">
            <dt>{{ tr('settings.version') }}</dt><dd>{{ d.info.version ?? '?' }}@if (d.info.version !== appVersion) { · {{ tr('settings.oberflaeche_version', {p0: appVersion}) }} }</dd>
            <dt>{{ tr('settings.influxdb') }}</dt><dd>{{ tr('settings.org_bucket', {p0: (d.info.influx_url), p1: (d.info.influx_org), p2: (d.info.app_bucket)}) }}</dd>
            <dt>{{ tr('settings.iobroker') }}</dt><dd>{{ d.info.iobroker_url }}</dd>
            <dt>{{ tr('settings.anmeldung') }}</dt><dd>{{ tr('auth.benutzerkonten') }}</dd>
            <dt>{{ tr('settings.zeitzone') }}</dt><dd>{{ d.info.timezone }}</dd>
            <dt>{{ tr('settings.datenbank') }}</dt><dd>{{ d.info.db_path }}</dd>
            <dt>{{ tr('settings.config_yaml') }}</dt><dd>{{ d.info.config_file }}</dd>
          </dl>
          <p class="muted hint">{{ tr('settings.verbindungsdaten_urls_org_anmeldung') }} <code>{{ tr('settings.config_yaml') }}</code> {{ tr('power.und') }} <code>{{ tr('settings.aquarium_env') }}</code> {{ tr('settings.und_werden_dort_geaendert') }}</p>
          @if (d.health; as hl) {
            <h3>{{ tr('sys.tasks_title') }}</h3>
            @if (!hl.ok) { <p class="warnbox" role="alert">{{ tr('sys.tasks_stuck') }}</p> }
            <ul class="tasks">
              @for (k of taskKeys(hl.tasks); track k) {
                <li [class.bad]="!hl.tasks[k].ok"><span>{{ tr('sys.task_' + k) }}</span><span class="muted">{{ taskAge(hl.tasks[k]) }}</span></li>
              }
            </ul>
          }
          <h3>{{ tr('sys.hb_title') }}</h3>
          <div class="grid">
            <label class="wide">{{ tr('sys.hb_url') }} <input name="hbUrl" [(ngModel)]="hb.url" placeholder="https://hc-ping.com/…" /></label>
            <label class="wide">{{ tr('sys.hb_state') }} <input name="hbState" [(ngModel)]="hb.iobroker_state" placeholder="0_userdata.0.aquarium.lebenszeichen" /></label>
            <label>{{ tr('sys.hb_interval') }} <input type="number" min="30" max="600" name="hbInt" [(ngModel)]="hb.interval_s" /></label>
          </div>
          @if (d.heartbeat?.time) {
            @if (d.heartbeat?.ok) { <p class="muted hint">{{ tr('sys.hb_ok', { t: when(d.heartbeat!.time!) }) }}</p> }
            @else { <p class="warnbox">{{ tr('sys.hb_err', { t: when(d.heartbeat!.time!), e: d.heartbeat!.error ?? '' }) }}</p> }
          }
          <p class="muted hint">{{ tr('sys.hb_hint') }}</p>
          <ng-container *ngTemplateOutlet="actions; context: { save: 'saveHeartbeat', secs: ['heartbeat'] }" />
          <h3>{{ tr('update.titel') }}</h3>
          @if (updates.status(); as u) {
            @if (!u.enabled) { <p class="muted">{{ tr('update.aus') }}</p> }
            @else if (u.error) { <p class="warnbox">{{ tr('update.nicht_abrufbar') }} {{ u.message }}</p> }
            @else if (u.newer) {
              <div class="okbox">
                <p>{{ tr('update.neu', { v: u.latest, c: u.current }) }} @if (u.url) { <a [href]="u.url" target="_blank" rel="noopener">{{ tr('update.ansehen') }}</a> }</p>
                <p class="howto">{{ tr('update.anleitung_docker') }} <code>docker compose pull &amp;&amp; docker compose up -d</code></p>
                <p class="howto">{{ tr('update.anleitung_linux') }} <code>git pull &amp;&amp; sudo bash deploy/deploy.sh</code></p>
              </div>
            }
            @else { <p>{{ tr('update.aktuell', { c: u.current }) }}</p> }
            @if (u.checked) { <p class="muted hint">{{ tr('update.geprueft', { t: when(u.checked), r: u.repo }) }}</p> }
          }
          <label class="check"><input type="checkbox" name="updOn" [ngModel]="upd.enabled" (ngModelChange)="setUpdates($event)" [disabled]="saving()" /> {{ tr('update.schalter') }}</label>
          <div class="buttons">
            <button type="button" class="btn ghost" [disabled]="updates.busy() || !upd.enabled" (click)="updates.refresh(true)">{{ tr('update.jetzt_pruefen') }}</button>
          </div>
          <h3>{{ tr('settings.app_neu_starten') }}</h3>
          @if (!d.info.supervised && !d.info.demo) { <p class="warnbox">{{ tr('settings.die_app_laeuft_nicht') }}</p> }
          <button type="button" class="btn ghost restart" (click)="confirmRestart.set(true)">{{ tr('settings.app_neu_starten') }}</button>
        }
      </section>
    }

    <ng-template #actions let-save="save" let-secs="secs">
      @if (err().length) { <ul class="errs" role="alert">@for (e of err(); track e) { <li>{{ e }}</li> }</ul> }
      @if (msg()) { <p class="okbox" role="status">{{ msg() }}</p> }
      <div class="buttons">
        <button type="button" class="btn" [disabled]="saving()" (click)="run(save)">{{ tr('schedules.speichern') }}</button>
        @if (anyOverridden(secs)) { <button type="button" class="link" (click)="reset(secs)">{{ tr('settings.auf_config_yaml_zuruecksetzen') }}</button> }
      </div>
    </ng-template>
  `,
  styles: `
    h1 { font-size: 1.9rem; margin-bottom: 18px; }
    h2 { font-size: 1.1rem; }
    h3 { font-size: 0.95rem; margin: 20px 0 8px; color: var(--muted); font-weight: 500; }
    .alert { margin: 0 0 14px; padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); }
    .alert.warn { border-color: var(--warn); }
    .card { margin-bottom: 14px; max-width: 820px; }
    .head { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; width: 100%; background: none; border: 0; padding: 0; text-align: left; color: var(--text); cursor: pointer; }
    .head .sub { color: var(--muted); font-size: 0.88rem; }
    .grid { display: grid; gap: 12px; grid-template-columns: repeat(auto-fill, minmax(min(100%, 190px), 1fr)); align-items: end; margin-top: 6px; }
    .grid.gap-top { margin-top: 16px; }
    .grid .wide { grid-column: 1 / -1; }
    .meter { display: grid; grid-template-columns: minmax(0, 1fr) 130px; gap: 12px; align-items: start; }
    .meter label { min-width: 0; }
    @media (max-width: 520px) { .meter { grid-template-columns: minmax(0, 1fr); } }
    .restart { margin-top: 8px; }
    .new, .okbox a { color: var(--accent); }
    .okbox p { margin: 0; } .howto { margin-top: 8px !important; color: var(--text); overflow-wrap: anywhere; }
    .bk { flex-wrap: wrap; }
    .btn.danger { background: var(--alarm); }
    label { display: grid; gap: 4px; font-size: 0.88rem; color: var(--muted); }
    label.check { display: flex; align-items: center; gap: 10px; color: var(--text); font-size: 0.95rem; margin: 8px 0; }
    input, select { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 46px; color: var(--text); width: 100%; }
    select option { background: var(--deep); color: var(--text); }
    input[type='checkbox'] { width: 22px; height: 22px; min-height: 22px; accent-color: var(--accent); flex: none; }
    .checks { display: flex; gap: 20px; flex-wrap: wrap; } .checks.col { flex-direction: column; gap: 0; }
    .matrix { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; gap: 6px 18px; align-items: center; margin: 4px 0 8px; }
    .matrix .mh { font-size: 0.8rem; color: var(--muted); text-align: center; }
    .matrix .ml { font-size: 0.95rem; } .matrix input { justify-self: center; } .matrix .na { justify-self: center; color: var(--muted); }
    .steps { list-style: none; margin: 10px 0 0; padding: 0; display: grid; gap: 4px; font-size: 0.9rem; }
    .steps li[data-ok='true'] { color: var(--accent); } .steps li[data-ok='false'] { color: var(--alarm); }
    .recent { margin-top: 8px; font-size: 0.88rem; } .recent summary { cursor: pointer; color: var(--muted); }
    .recent ul { list-style: none; padding: 0; margin: 6px 0 0; display: grid; gap: 4px; }
    .recent li[data-state='failed'], .recent li[data-state='unclear'] { color: var(--alarm); }
    .recent .when { color: var(--muted); }
    .dev { border-top: 1px solid var(--card-edge); padding: 14px 0 6px; margin-top: 14px; }
    .devhead { display: flex; align-items: center; gap: 14px; justify-content: space-between; }
    .role { font-size: 0.8rem; padding: 2px 9px; border-radius: 999px; background: var(--warn); color: #2a1a02; font-weight: 700; margin-right: auto; }
    .testrow { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-top: 4px; }
    .res { font-size: 0.88rem; color: var(--muted); } .res[data-ok='true'] { color: var(--accent); } .res[data-ok='false'] { color: var(--alarm); }
    .hint { font-size: 0.85rem; margin: 10px 0 0; }
    .link { background: none; border: 0; padding: 8px 0; color: var(--accent); min-height: 40px; }
    .link.danger { color: var(--alarm); } .link.add { margin-top: 10px; } .link:disabled { opacity: 0.4; }
    .alert .link { margin-left: 12px; }
    .buttons { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; margin-top: 16px; }
    .btn.ghost { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    .exports { list-style: none; padding: 0; margin: 8px 0 0; display: grid; gap: 6px; }
    .exports li { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 6px 0; border-top: 1px solid var(--card-edge); }
    .exports li:first-child { border-top: 0; }
    .features { list-style: none; padding: 0; margin: 8px 0 0; display: grid; }
    .features li { display: grid; gap: 2px; padding: 10px 0; border-top: 1px solid var(--card-edge); }
    .features li:first-child { border-top: 0; }
    .features li .muted { font-size: 0.88rem; padding-left: 32px; }
    .exports li span { flex: 1; min-width: 0; }
    .errs { margin: 14px 0 0; padding: 10px 16px 10px 32px; border-radius: 12px; border: 1px solid var(--alarm); color: var(--alarm); font-size: 0.92rem; }
    .err { color: var(--alarm); margin: 8px 0 0; }
    .okbox { margin: 12px 0 0; padding: 10px 14px; border-radius: 12px; border: 1px solid var(--accent); color: var(--accent); }
    .warnbox { margin: 8px 0; padding: 10px 14px; border-radius: 12px; border: 1px solid var(--warn); color: var(--text); font-size: 0.92rem; }
    .info { display: grid; grid-template-columns: max-content 1fr; gap: 6px 16px; margin: 14px 0 0; }
    .info dt { color: var(--muted); } .info dd { margin: 0; overflow-wrap: anywhere; }
    .overlay { position: fixed; inset: 0; z-index: 50; display: grid; place-items: center; background: rgba(2, 10, 14, 0.7); }
    code { font-size: 0.9em; }
    .sessions { list-style: none; margin: 14px 0 0; padding: 0; }
    .tasks { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; }
    .tasks li { display: flex; justify-content: space-between; gap: 12px; padding: 4px 0; }
    .tasks li.bad { color: var(--alarm); font-weight: 600; }
    .sessions li { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 0; border-top: 1px solid var(--card-edge); }
    .sessions li:first-child { border-top: 0; }
    .sess { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; min-width: 0; }
    .sess .when { flex-basis: 100%; color: var(--muted); font-size: 0.85rem; }
    .tag { font-size: 0.78rem; padding: 2px 8px; border-radius: 999px; border: 1px solid var(--accent); color: var(--accent); }
    .tag.off { border-color: var(--muted); color: var(--muted); } .tag.warn { border-color: var(--warn); color: var(--warn); }
    .users { list-style: none; margin: 14px 0 0; padding: 0; }
    .users li { padding: 10px 0; border-top: 1px solid var(--card-edge); }
    .users li:first-child { border-top: 0; }
    .users .inactive b { color: var(--muted); }
    .urow { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
    .urow select { width: auto; min-width: 120px; }
    .uactions { display: flex; flex-wrap: wrap; gap: 4px 16px; }
    .inline { display: flex; gap: 10px; margin-top: 4px; }
    a.btn { text-decoration: none; display: inline-flex; align-items: center; }
  `,
})
export class SettingsPage implements OnInit {
  protected readonly tr = t;
  private api = inject(ApiService);
  push = inject(PushService);
  session = inject(Session);
  private router = inject(Router);
  protected readonly deviceName = deviceName;
  protected readonly appVersion = APP_VERSION;
  sessions = signal<AuthSessionInfo[]>([]);
  sessBusy = signal(false);
  sessMsg = signal('');
  sessErr = signal('');
  data = signal<SettingsResponse | null>(null);
  open = signal<string | null>(null);
  loadError = signal('');
  msg = signal('');
  err = signal<string[]>([]);
  saving = signal(false);
  needRestart = signal(false);
  confirmRestart = signal(false);
  restarting = signal(false);
  removing = signal<string | null>(null);
  tests = signal<Record<string, string>>({});

  g: any = {}; t: any = { series: {}, limits: {}, failsafe: {} }; h: any = {};
  devices: DevRow[] = [];
  pump: any = {}; pumpOn = false; pumpPower = ''; pumpEnergy = ''; pumpUnit = 'Wh';
  feed: any = {}; feedOn = false; wc: any = {}; wcOn = false;
  sched: any = {}; tap: any = {}; salt: any = {}; salt2: any = {}; notif: any = {};
  tsrc: any = {}; hb: any = {}; bk: any = {};
  // WhatsApp über OpenWA (2.29.0)
  wa: any = { enabled: false, send: { ...WA_SEND_DEFAULT } };
  waToken = '';
  waBusy = signal(false);
  waSessions = signal<WaSession[] | null>(null);
  waGroups = signal<{ id: string; name: string }[] | null>(null);
  waResult = signal<WaTestResult | null>(null);

  // Benutzerverwaltung (Admin)
  userList = signal<UserList | null>(null);
  userBusy = signal(false);
  userMsg = signal('');
  userErr = signal('');
  deleting = signal<number | null>(null);
  resetFor = signal<number | null>(null);
  resetPw = '';
  newUser: { username: string; password: string; role: Role } = { username: '', password: '', role: 'user' };
  allSessions = signal(false);

  // Sicherung (Admin)
  updates = inject(UpdateStore);
  private route = inject(ActivatedRoute);
  backupList = signal<BackupList | null>(null);
  bkBusy = signal(false);
  bkMsg = signal('');
  bkErr = signal('');
  confirmRestore = signal<string | null>(null);
  confirmDelete = signal<string | null>(null);
  uploadFile = signal<File | null>(null);
  upd: { enabled: boolean; repo: string; interval_h: number } = { enabled: true, repo: '', interval_h: 12 };
  // Funktionen ein/aus
  readonly featureList = FEATURES;
  feat: Features = { ...ALL_FEATURES };
  featuresOn() { return FEATURES.filter((f) => this.session.on(f)).length; }

  invalidText(items: { section: string; error: string }[]) { return items.map((i) => `${i.section} (${i.error})`).join('; '); }

  ngOnInit() {
    // Alle Bereiche starten eingeklappt. Konfiguration nur für Admins; alle anderen sehen Konto,
    // Benachrichtigungen dieses Geräts und ihre Geräte
    if (!this.session.isAdmin()) return;
    this.load();
    this.updates.loadOnce();
    // ?bereich=system|backup öffnet den Bereich (auch, wenn die Seite schon offen ist, z. B. aus dem Update-Hinweis)
    this.route.queryParamMap.subscribe((q) => {
      const wanted = q.get('bereich');
      if (wanted !== 'system' && wanted !== 'backup') return;
      this.open.set(wanted);
      if (wanted === 'backup') this.loadBackups();
    });
  }

  fmtN = fmt;
  devName(key: string) { return this.devices.find((d) => d.key === key)?.name || key; }
  roleName(r: Role | string) { return t('auth.role_' + r); }
  ownSessions() { return this.sessions().filter((s) => s.user === this.session.user()?.username).length; }

  private load() {
    this.api.settings().subscribe({
      next: (d) => { this.data.set(d); this.fill(d); this.loadError.set(''); },
      error: () => this.loadError.set(tl('settings.die_einstellungen_konnten_nicht')),
    });
  }

  private fill(d: SettingsResponse) {
    const s = structuredClone(d.sections);
    this.g = { volume: s['tank'].volume_l, price: s['electricity'].price_eur_kwh, waterPrice: s['water'].price_eur_m3, sewagePrice: s['water'].sewage_eur_m3, psElec: s['price_sources'].electricity_id ?? '', psUnit: s['price_sources'].electricity_unit ?? 'EUR', psWater: s['price_sources'].water_id ?? '', psSewage: s['price_sources'].sewage_id ?? '', lat: s['location'].latitude, lon: s['location'].longitude, unit: s['display']?.temperature_unit ?? 'C' };
    setTempUnit(this.g.unit);
    this.t = { series: s['temperature_series'], limits: s['temperature_limits'], failsafe: s['failsafe'] };
    this.h = s['heating'] ?? {};
    // Temperaturen kommen in °C und werden in der gewählten Einheit angezeigt und eingegeben
    const L = this.t.limits, F = this.t.failsafe;
    Object.assign(L, { min: absIn(L.min), max: absIn(L.max), target: absIn(L.target), warn_margin: dIn(L.warn_margin) });
    Object.assign(F, { max_temp: absIn(F.max_temp), release_temp: absIn(F.release_temp) });
    this.h.hysteresis_c = dIn(this.h.hysteresis_c);
    this.devices = Object.entries<any>(s['devices']).map(([key, v]) => ({
      key, isNew: false, name: v.name, switch_id: v.switch_id, confirm_off: v.confirm_off, schedulable: v.schedulable,
      off_waterchange: !!v.off_waterchange, off_feeding: !!v.off_feeding,
      power: v.power?.measurement ?? '', energy: v.energy?.measurement ?? '', energy_unit: v.energy?.unit ?? 'Wh', state: v.state?.measurement ?? '', orig: v,
    }));
    this.pumpOn = !!s['pump']; this.pump = s['pump'] ?? { name: tl('settings.stroemungspumpe'), interface: 'analog', speed_id: '', smartdrift_instance: 'aquamedic-smartdrift.0', speed_min: 0, speed_max: 100, power: null, energy: null };
    this.pumpPower = this.pump.power?.measurement ?? ''; this.pumpEnergy = this.pump.energy?.measurement ?? ''; this.pumpUnit = this.pump.energy?.unit ?? 'Wh';
    this.feedOn = !!s['feeding']; this.feed = s['feeding'] ?? { trigger_id: '', active_id: '', remaining_id: '', managed: false, duration_min: 10 };
    this.wcOn = !!s['waterchange']; this.wc = s['waterchange'] ?? { trigger_id: '', active_id: '', managed: false };
    this.sched = s['scheduler']; this.tap = s['tapwater']; this.salt = s['salt']; this.salt2 = s['salt2'] ?? { name: 'Mineralsalz 2' }; this.notif = s['notifications'];
    this.notif.hysteresis_c = dIn(this.notif.hysteresis_c);
    this.notif.contact = String(this.notif.contact ?? '').replace(/^mailto:/, '');
    this.upd = { ...s['updates'] };
    this.feat = { ...ALL_FEATURES, ...(s['features'] ?? {}) };
    this.tsrc = { fallback_state: '', shelly_url: '', shelly_component: 100, online_state: '', heartbeat_state: '',
      heartbeat_timeout_min: 3, notify_after_min: 1, on_fault: 'thermostat', ...(s['temperature_source'] ?? {}) };
    this.sensorHints.set([]);
    this.hb = { url: '', iobroker_state: '', interval_s: 60, ...(s['heartbeat'] ?? {}) };
    this.bk = { auto: true, time: '03:30', keep_days: 7, keep_weeks: 4, copy_to: '', ...(s['backup'] ?? {}) };
    const w = s['openwa'] ?? {};
    this.wa = { enabled: false, url: '', session_id: '', session_name: null, target: '', target_name: null, monitor: true,
      monitor_after_min: 15, max_per_hour: 20, ...w, send: { ...WA_SEND_DEFAULT, ...(w.send ?? {}) } };
    this.waSavedUrl = this.wa.url ?? '';
    this.waToken = '';
  }

  toggle(id: string) { this.open.set(this.open() === id ? null : id); this.msg.set(''); this.err.set([]); }
  anyOverridden(secs: string[]) { return secs.some((s) => this.data()?.overridden.includes(s)); }
  ok(key: string) { const v = this.tests()[key]; return v ? String(v.startsWith('✓')) : ''; }

  // ---- Testen
  private setTest(key: string, text: string) { this.tests.update((t) => ({ ...t, [key]: text })); }
  testState(key: string, id: string) {
    if (!id.trim()) { this.setTest(key, tl('settings.bitte_erst_einen_datenpunkt')); return; }
    this.setTest(key, tl('settings.pruefe'));
    this.api.testState(id).subscribe({
      next: (r) => this.setTest(key, r.ok ? tl('set.found', { v: String(r.value) }) : `✗ ${r.error}`),
      error: () => this.setTest(key, tl('settings.server_nicht_erreichbar')),
    });
  }
  testSmartDrift() {
    const inst = String(this.pump.smartdrift_instance ?? '').trim();
    if (!inst) { this.setTest('pump', tl('pump.test_empty')); return; }
    this.setTest('pump', tl('settings.pruefe'));
    this.api.testSmartDrift(inst).subscribe({
      next: (r) => this.setTest('pump', smartDriftTestText(r)),
      error: () => this.setTest('pump', tl('settings.server_nicht_erreichbar')),
    });
  }
  testSeries(key: string, measurement: string, bucket: string | null, field: string) {
    if (!measurement.trim()) { this.setTest(key, tl('settings.bitte_erst_ein_measurement')); return; }
    this.setTest(key, tl('settings.pruefe'));
    this.api.testSeries(measurement, bucket, field).subscribe({
      next: (r) => this.setTest(key, r.ok ? tl('set.last', { v: Number(r.value).toLocaleString(locale(), { maximumFractionDigits: 3 }), m: r.age_min }) : `✗ ${r.error}`),
      error: () => this.setTest(key, tl('settings.server_nicht_erreichbar')),
    });
  }

  // ---- Sensorüberwachung (2.27.0)
  sensorHints = signal<string[]>([]);
  /** Shelly-Innentemperatur (z. B. Light0.temperatureC) statt Fühler am Add-on (Ext.temperature100C)? */
  innerTemp(id: string | null | undefined) {
    const v = (id ?? '').trim();
    return v.startsWith('shelly.') && /\.temperature[CF]$/.test(v) && !/\.Ext\./.test(v);
  }
  monitored() { return [this.tsrc.shelly_url, this.tsrc.online_state, this.tsrc.heartbeat_state].some((v) => String(v ?? '').trim()); }
  private sensorCfg() {
    const v = (x: unknown) => String(x ?? '').trim() || null;
    const n = (x: unknown, d: number) => (x === '' || x == null || isNaN(Number(x)) ? d : Math.round(Number(x)));
    const c = this.tsrc;
    return { fallback_state: v(c.fallback_state), shelly_url: v(c.shelly_url), shelly_component: n(c.shelly_component, 100),
      online_state: v(c.online_state), heartbeat_state: v(c.heartbeat_state), heartbeat_timeout_min: n(c.heartbeat_timeout_min, 3),
      notify_after_min: n(c.notify_after_min, 1), on_fault: c.on_fault === 'off' ? 'off' : 'thermostat' };
  }
  suggestSensor() {
    const id = (this.tsrc.fallback_state ?? '').trim();
    if (!id) { this.setTest('suggest', tl('settings.bitte_erst_einen_datenpunkt')); return; }
    this.setTest('suggest', tl('settings.pruefe'));
    this.api.suggestSensor(id).subscribe({
      next: (r) => {
        const taken = (['shelly_url', 'shelly_component', 'online_state', 'heartbeat_state'] as const).filter((k) => r[k] != null);
        for (const k of taken) this.tsrc[k] = r[k];
        this.setTest('suggest', taken.length ? tl('sensor.suggested', { n: taken.length }) : tl('sensor.suggest_none'));
      },
      error: (e) => this.setTest('suggest', `✗ ${typeof e?.error?.detail === 'string' ? e.error.detail : tl('settings.server_nicht_erreichbar')}`),
    });
  }
  testSensor() {
    const c = this.sensorCfg();
    this.sensorHints.set([]);
    if (!c.fallback_state && !c.shelly_url && !c.online_state && !c.heartbeat_state) { this.setTest('sensor', tl('sensor.test_empty')); return; }
    this.setTest('sensor', tl('settings.pruefe'));
    this.api.testSensor(c).subscribe({
      next: (r) => { this.setTest('sensor', sensorTestText(r)); this.sensorHints.set(r.hints ?? []); },
      error: (e) => this.setTest('sensor', `✗ ${errText(e?.error?.detail) || tl('settings.server_nicht_erreichbar')}`),
    });
  }
  simulate(cause: 'offline' | 'read' | 'silent' | null) {
    this.api.simulateSensor(cause).subscribe({
      next: (r) => this.setTest('sim', cause ? tl('sensor.sim_started', { n: r.sensor?.minutes ?? 0 }) : tl('sensor.sim_ended')),
      error: () => this.setTest('sim', tl('settings.server_nicht_erreichbar')),
    });
  }

  // ---- Speichern
  private async put(section: string, value: unknown) {
    const r = await firstValueFrom(this.api.saveSection(section, value));
    if (r.restart_required) this.needRestart.set(true);
  }

  async run(fn: string) {
    this.saving.set(true); this.err.set([]); this.msg.set('');
    try {
      await (this as any)[fn]();
      this.msg.set('Gespeichert.');
      this.load();
    } catch (e: any) {
      const d = e?.error?.detail;
      this.err.set(Array.isArray(d) ? d : [typeof d === 'string' ? d : e?.message ?? tl('schedules.speichern_fehlgeschlagen')]);
    } finally {
      this.saving.set(false);
    }
  }

  async reset(secs: string[]) {
    this.err.set([]); this.msg.set('');
    try {
      for (const s of secs) if (this.data()?.overridden.includes(s)) { const r = await firstValueFrom(this.api.resetSection(s)); if (r.restart_required) this.needRestart.set(true); }
      this.msg.set(tl('settings.zurueckgesetzt_auf_die_werte'));
      this.load();
      if (secs.includes('features')) this.session.apply(await firstValueFrom(this.api.authStatus()));
    } catch { this.err.set([tl('settings.zuruecksetzen_fehlgeschlagen')]); }
  }

  saveGeneral() {
    return (async () => {
      await this.put('tank', { volume_l: this.g.volume });
      await this.put('electricity', { price_eur_kwh: this.g.price });
      await this.put('water', { price_eur_m3: this.g.waterPrice, sewage_eur_m3: this.g.sewagePrice });
      const id = (v: string) => (v ?? '').trim() || null;
      await this.put('price_sources', { electricity_id: id(this.g.psElec), electricity_unit: this.g.psUnit, water_id: id(this.g.psWater), sewage_id: id(this.g.psSewage) });
      await this.put('location', { latitude: this.g.lat, longitude: this.g.lon });
      await this.put('display', { temperature_unit: this.g.unit });
      setTempUnit(this.g.unit);
    })();
  }
  saveTemp() {
    return (async () => {
      await this.put('temperature_series', this.t.series);
      await this.put('temperature_source', this.sensorCfg());
      const L = this.t.limits, F = this.t.failsafe;
      await this.put('heating', { ...this.h, device: this.h.device || null, hysteresis_c: dOut(this.h.hysteresis_c) });
      await this.put('temperature_limits', { ...L, min: absOut(L.min), max: absOut(L.max), target: absOut(L.target), warn_margin: dOut(L.warn_margin) });
      await this.put('failsafe', { ...F, max_temp: absOut(F.max_temp), release_temp: absOut(F.release_temp) });
    })();
  }
  addDevice() {
    this.devices.push({ key: '', isNew: true, name: '', switch_id: '', confirm_off: false, schedulable: false, off_waterchange: false, off_feeding: false, power: '', energy: '', energy_unit: 'Wh', state: '', orig: {} });
  }
  removeDevice(i: number) { this.devices.splice(i, 1); this.removing.set(null); }
  saveDevices() {
    const out: Record<string, unknown> = {};
    for (const r of this.devices) {
      if (!SLUG.test(r.key)) throw { error: { detail: [tl('set.slug_invalid', { k: r.key })] } };
      if (out[r.key]) throw { error: { detail: [tl('set.slug_dup', { k: r.key })] } };
      out[r.key] = { ...r.orig, name: r.name, switch_id: r.switch_id.trim(), confirm_off: r.confirm_off, schedulable: r.schedulable,
        off_waterchange: r.off_waterchange, off_feeding: r.off_feeding,
        power: meter(r.orig.power, r.power), energy: meter(r.orig.energy, r.energy, r.energy_unit), state: meter(r.orig.state, r.state) };
    }
    return this.put('devices', out);
  }
  savePump() {
    return (async () => {
      await this.put('pump', this.pumpOn ? { ...this.pump, speed_id: String(this.pump.speed_id ?? '').trim(), smartdrift_instance: String(this.pump.smartdrift_instance ?? '').trim() || 'aquamedic-smartdrift.0', feeding_percent: pct(this.pump.feeding_percent), waterchange_percent: pct(this.pump.waterchange_percent), power: meter(this.pump.power, this.pumpPower), energy: meter(this.pump.energy, this.pumpEnergy, this.pumpUnit) } : null);
      await this.put('feeding', this.feedOn ? { ...this.feed, duration_min: Math.round(Number(this.feed.duration_min)) || 10 } : null);
      await this.put('waterchange', this.wcOn ? this.wc : null);
    })();
  }
  saveSched() { return this.put('scheduler', this.sched); }
  saveTap() {
    return (async () => { await this.put('tapwater', this.tap); await this.put('salt', this.salt); await this.put('salt2', this.salt2); })();
  }
  async saveFeatures() {
    await this.put('features', { ...this.feat });
    this.session.apply(await firstValueFrom(this.api.authStatus()));  // Menü und Seiten sofort anpassen
  }
  saveNotif() {
    return (async () => {
      await this.put('notifications', { ...this.notif, hysteresis_c: dOut(this.notif.hysteresis_c) });
      if (this.waToken.trim()) {  // zuerst den Token (gebunden an den Server der URL), dann den Abschnitt
        await firstValueFrom(this.api.waSetToken(this.waToken.trim(), String(this.wa.url ?? '').trim()));
        this.waToken = '';
      }
      await this.put('openwa', this.waCfg());
      if (this.wa.enabled) setTimeout(() => this.refreshWaStatus(), 4000);  // die App prüft die Sitzung gleich nach dem Speichern
    })();
  }

  // ---- WhatsApp über OpenWA (2.29.0)
  private waSavedUrl = '';
  notifRows(): NotifRow[] {
    const rows: (NotifRow & { show?: boolean })[] = [
      { key: 'temperature', label: 'settings.temperatur_ausserhalb_des_bereichs', push: true },
      { key: 'failsafe', label: 'settings.sicherheitsabschaltung_des_heizstabs', push: true },
      { key: 'heating', label: 'heat.notif', push: true },
      { key: 'water_values', label: 'settings.wasserwert_ausserhalb_des_sollbereichs', push: true },
      { key: 'reminders', label: 'settings.taegliche_uebersicht_faelliger_aufgaben', push: true },
      { key: 'supplies', label: 'settings.vorrat_nachkaufen', push: true, show: this.session.on('supplies') },
      { key: 'waterchange_mode', label: 'settings.wasserwechsel_modus_laenger_als', push: true },
      { key: 'connection', label: 'settings.iobroker_oder_influxdb_laenger', push: true },
      { key: 'system', label: 'settings.notif_system', push: true },
      { key: 'pump', label: 'settings.notif_pump', push: true, show: this.pumpOn && this.pump.interface === 'smartdrift' },
      { key: 'vacation', label: 'wa.notif_vacation', push: false, show: !!this.wa.enabled && this.session.on('vacation') },
      { key: 'all_clear', label: 'settings.entwarnung_senden', push: true },
    ];
    return rows.filter((r) => r.show !== false);
  }
  private waCfg() {
    const v = (x: unknown) => String(x ?? '').trim() || null;
    const n = (x: unknown, d: number) => (x === '' || x == null || isNaN(Number(x)) ? d : Math.round(Number(x)));
    const w = this.wa;
    return { enabled: !!w.enabled, url: v(w.url), session_id: v(w.session_id), session_name: v(w.session_name), target: v(w.target),
      target_name: v(w.target_name), send: { ...WA_SEND_DEFAULT, ...w.send }, monitor: !!w.monitor,
      monitor_after_min: n(w.monitor_after_min, 15), max_per_hour: n(w.max_per_hour, 20) };
  }
  private waTypedToken() { return this.waToken.trim() || null; }
  waTokenPlaceholder() {
    const tk = this.data()?.openwa?.token;
    return tk?.set && !this.waHostChanged() ? tl('wa.token_keep') : tl('wa.token_ph');
  }
  /** Server in der URL geändert: der gespeicherte Token gilt dort nicht. */
  waHostChanged() {
    const host = (u: string) => { try { return new URL(u.trim()).hostname.toLowerCase(); } catch { return ''; } };
    const now = String(this.wa.url ?? '');
    return !!now.trim() && host(now) !== host(this.waSavedUrl ?? '');
  }
  waTargetLine() { return waTargetText(this.wa.target, this.wa.target_name); }
  waState(st: WaStatus) { return waStatusText(st, (ms) => this.when(ms)); }
  waMsgState(m: WaRecent) {
    const s = waStateText(m.state);
    return m.count > 1 ? `${s} (${tl('wa.in_one', { n: m.count })})` : s;
  }
  private waProbeError(key: string, e: any) { this.setTest(key, `✗ ${errText(e?.error?.detail) || tl('settings.server_nicht_erreichbar')}`); }
  loadWaSessions() {
    this.waBusy.set(true); this.setTest('waSess', tl('settings.pruefe')); this.waSessions.set(null);
    this.api.waSessions(this.waCfg(), this.waTypedToken()).subscribe({
      next: (r) => {
        this.waBusy.set(false);
        if (!r.ok) { this.setTest('waSess', `✗ ${r.error ?? ''}${r.hint ? ' ' + r.hint : ''}`); return; }
        const list = r.sessions ?? [];
        this.waSessions.set(list);
        this.setTest('waSess', list.length ? '' : tl('wa.no_sessions'));
      },
      error: (e) => { this.waBusy.set(false); this.waProbeError('waSess', e); },
    });
  }
  pickWaSession(id: string) {
    const x = this.waSessions()?.find((s) => s.id === id);
    if (!x) return;
    this.wa.session_id = x.id; this.wa.session_name = x.name || null;
    this.setTest('waSess', '');
  }
  loadWaGroups() {
    this.waBusy.set(true); this.setTest('waGroups', tl('settings.pruefe')); this.waGroups.set(null);
    this.api.waGroups(this.waCfg(), this.waTypedToken()).subscribe({
      next: (r) => {
        this.waBusy.set(false);
        if (!r.ok) { this.setTest('waGroups', `✗ ${r.error ?? ''}`); return; }
        const list = r.groups ?? [];
        this.waGroups.set(list);
        this.setTest('waGroups', list.length ? '' : tl('wa.no_groups'));
      },
      error: (e) => { this.waBusy.set(false); this.waProbeError('waGroups', e); },
    });
  }
  pickWaGroup(id: string) {
    const g = this.waGroups()?.find((x) => x.id === id);
    if (!g) return;
    this.wa.target = g.id; this.wa.target_name = g.name;
  }
  testWa() {
    this.waBusy.set(true); this.waResult.set(null);
    this.api.waTest(this.waCfg(), this.waTypedToken()).subscribe({
      next: (r) => { this.waBusy.set(false); this.waResult.set(r); this.refreshWaStatus(); },
      error: (e) => {
        this.waBusy.set(false);
        this.waResult.set({ ok: false, steps: [{ key: 'form', ok: false, text: errText(e?.error?.detail) || tl('settings.server_nicht_erreichbar') }] });
      },
    });
  }
  async clearWaToken() {
    try { await firstValueFrom(this.api.waClearToken()); } catch { /* Anzeige aktualisiert sich trotzdem */ }
    this.refreshWaStatus();
  }
  /** Nur den WhatsApp-Zustand neu laden (das Formular mit ungespeicherten Eingaben bleibt). */
  private refreshWaStatus() {
    this.api.settings().subscribe({ next: (d) => this.data.update((x) => (x ? { ...x, openwa: d.openwa } : d)) });
  }
  saveHeartbeat() {
    const v = (x: string | null | undefined) => (x ?? '').trim() || null;
    return this.put('heartbeat', { url: v(this.hb.url), iobroker_state: v(this.hb.iobroker_state), interval_s: this.hb.interval_s });
  }
  async saveBackupCfg() {
    await this.put('backup', { ...this.bk, copy_to: (this.bk.copy_to ?? '').trim() || null });
    this.loadBackups();
  }

  // ---- Hintergrundaufgaben
  taskKeys(tasks: Record<string, TaskHealth>) { return Object.keys(tasks); }
  taskAge(task: TaskHealth) {
    if (task.age_s == null) return tl('sys.age_never');
    return task.age_s < 120 ? tl('sys.age_s', { n: task.age_s }) : tl('sys.age_min', { n: Math.round(task.age_s / 60) });
  }

  // ---- Angemeldete Geräte
  when(ms: number) { return new Date(ms).toLocaleString(locale(), { dateStyle: 'medium', timeStyle: 'short' }); }

  loadSessions() {
    this.sessErr.set('');
    this.api.authSessions(this.allSessions()).subscribe({
      next: (list) => this.sessions.set(list),
      error: () => this.sessErr.set(tl('settings.geraete_laden_fehlgeschlagen')),
    });
  }

  private async sessAction(call: () => Promise<number>) {
    this.sessBusy.set(true); this.sessMsg.set(''); this.sessErr.set('');
    try {
      const n = await call();
      this.sessMsg.set(n ? tl('settings.geraete_abgemeldet', { n }) : tl('settings.keine_anderen_geraete'));
      this.loadSessions();
    } catch { this.sessErr.set(tl('settings.geraete_laden_fehlgeschlagen')); }
    finally { this.sessBusy.set(false); }
  }

  revokeOne(id: number) { this.sessAction(async () => { await firstValueFrom(this.api.revokeSession(id)); return 1; }); }
  revokeOthers() { this.sessAction(async () => (await firstValueFrom(this.api.revokeSessions(true))).revoked); }

  async logoutEverywhere() {
    this.sessBusy.set(true);
    try { await firstValueFrom(this.api.revokeSessions(false)); } catch { /* Token ist danach ohnehin ungültig */ }
    this.session.setToken(null);
    this.router.navigateByUrl('/login');
  }

  logout() {
    const token = this.session.token();
    if (token) this.api.logout(token).subscribe({ error: () => undefined });
    this.session.setToken(null);
    this.router.navigateByUrl('/login');
  }

  // ---- Benutzerverwaltung
  loadUsers() {
    this.api.users().subscribe({
      next: (l) => this.userList.set(l),
      error: () => this.userErr.set(tl('auth.benutzer_laden_fehlgeschlagen')),
    });
  }

  private async userAction(call: () => Promise<unknown>, ok: string) {
    this.userBusy.set(true); this.userMsg.set(''); this.userErr.set('');
    try { await call(); this.userMsg.set(ok); }
    catch (e: any) { this.userErr.set(typeof e?.error?.detail === 'string' ? e.error.detail : tl('schedules.speichern_fehlgeschlagen')); }
    finally { this.userBusy.set(false); this.loadUsers(); }
  }

  setGuest(enabled: boolean) {
    this.userAction(() => firstValueFrom(this.api.setGuestAccess(enabled)), enabled ? tl('auth.gastzugang_an') : tl('auth.gastzugang_aus'));
  }
  setRole(u: UserInfo, role: Role) {
    this.userAction(() => firstValueFrom(this.api.updateUser(u.id, { role })), tl('auth.rolle_geaendert', { u: u.username, r: this.roleName(role) }));
  }
  toggleActive(u: UserInfo) {
    this.userAction(() => firstValueFrom(this.api.updateUser(u.id, { active: !u.active })),
      tl(u.active ? 'auth.deaktiviert_msg' : 'auth.aktiviert_msg', { u: u.username }));
  }
  resetPassword(u: UserInfo) {
    const pw = this.resetPw;
    this.userAction(async () => { await firstValueFrom(this.api.resetUserPassword(u.id, pw)); this.resetFor.set(null); this.resetPw = ''; },
      tl('auth.passwort_zurueckgesetzt', { u: u.username }));
  }
  removeUser(u: UserInfo) {
    this.userAction(async () => { await firstValueFrom(this.api.deleteUser(u.id)); this.deleting.set(null); }, tl('auth.geloescht_msg', { u: u.username }));
  }
  createUser() {
    const b = { ...this.newUser, username: this.newUser.username.trim() };
    this.userAction(async () => { await firstValueFrom(this.api.createUser(b)); this.newUser = { username: '', password: '', role: 'user' }; },
      tl('auth.angelegt_msg', { u: b.username.toLowerCase() }));
  }


  // ---- Hinweis auf neue Versionen
  async setUpdates(enabled: boolean) {
    this.upd = { ...this.upd, enabled };
    await this.run('saveUpdates');
    await this.updates.refresh(false);
  }
  saveUpdates() { return this.put('updates', this.upd); }

  // ---- Sicherung und Wiederherstellung
  size(bytes: number | null | undefined) {
    if (bytes == null) return '–';
    const units = ['B', 'KB', 'MB', 'GB'];
    let v = bytes, i = 0;
    while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
    return `${v.toLocaleString(locale(), { maximumFractionDigits: i ? 1 : 0 })} ${units[i]}`;
  }
  kindKey(k: BackupKind) { return k.replace(/-/g, '_'); }
  private bkError(e: any, fallback: string) {
    const d = e?.error?.detail;
    this.bkErr.set(typeof d === 'string' ? d : fallback);
  }

  loadBackups() {
    this.api.backups().subscribe({
      next: (l) => this.backupList.set(l),
      error: (e) => this.bkError(e, tl('backup.laden_fehlgeschlagen')),
    });
  }

  async createBackup() {
    this.bkBusy.set(true); this.bkMsg.set(''); this.bkErr.set('');
    try { const b = await firstValueFrom(this.api.createBackup()); this.bkMsg.set(tl('backup.erstellt', { f: b.name })); }
    catch (e) { this.bkError(e, tl('backup.fehlgeschlagen')); }
    finally { this.bkBusy.set(false); this.loadBackups(); }
  }

  async download(b: BackupInfo) {
    this.bkBusy.set(true); this.bkErr.set('');
    try {
      const blob = await firstValueFrom(this.api.downloadBackup(b.name));
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = b.name;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
    } catch (e) { this.bkError(e, tl('backup.fehlgeschlagen')); }
    finally { this.bkBusy.set(false); }
  }

  async removeBackup(b: BackupInfo) {
    this.bkBusy.set(true); this.bkMsg.set(''); this.bkErr.set('');
    try { await firstValueFrom(this.api.deleteBackup(b.name)); this.bkMsg.set(tl('backup.geloescht', { f: b.name })); }
    catch (e) { this.bkError(e, tl('backup.fehlgeschlagen')); }
    finally { this.confirmDelete.set(null); this.bkBusy.set(false); this.loadBackups(); }
  }

  pickFile(ev: Event) {
    const input = ev.target as HTMLInputElement;
    this.uploadFile.set(input.files?.[0] ?? null);
    this.confirmRestore.set(null); this.bkMsg.set(''); this.bkErr.set('');
    input.value = '';
  }

  restore(b: BackupInfo) { return this.doRestore(() => firstValueFrom(this.api.restoreBackup(b.name))); }
  restoreFile() {
    const f = this.uploadFile();
    if (f) return this.doRestore(() => firstValueFrom(this.api.restoreUpload(f)));
    return Promise.resolve();
  }

  private async doRestore(call: () => Promise<RestoreResult>) {
    this.bkBusy.set(true); this.bkMsg.set(''); this.bkErr.set('');
    let r: RestoreResult;
    try { r = await call(); }
    catch (e) { this.bkError(e, tl('backup.wiederherstellen_fehlgeschlagen')); this.bkBusy.set(false); return; }
    this.confirmRestore.set(null); this.uploadFile.set(null); this.bkBusy.set(false);
    if (r.restarting) { await this.waitForRestart(); return; }
    this.bkMsg.set(tl('backup.wiederhergestellt', { f: r.restored, s: r.safety_backup ?? '–' }));
    this.needRestart.set(true);
    this.loadBackups();
  }

  // ---- Neustart
  async restartApp() {
    this.confirmRestart.set(false);
    try {
      const r = await firstValueFrom(this.api.restart());
      if (!r.restarting) { this.needRestart.set(false); this.msg.set(r.note ?? ''); return; }
    } catch { return; }
    await this.waitForRestart();
  }

  private async waitForRestart() {
    this.restarting.set(true);
    await new Promise((res) => setTimeout(res, 2500));
    for (let i = 0; i < 45; i++) {
      try { const r = await fetch('/api/health', { cache: 'no-store' }); if (r.ok) { location.reload(); return; } } catch { /* noch nicht wieder da */ }
      await new Promise((res) => setTimeout(res, 1000));
    }
    this.restarting.set(false);
    this.err.set([tl('settings.die_app_ist_nach')]);
  }
}
