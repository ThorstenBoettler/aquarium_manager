import { NgTemplateOutlet } from '@angular/common';
import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { ApiService, SettingsResponse } from '../core/api';
import { PushService } from '../core/push';

interface DevRow {
  key: string; isNew: boolean; name: string; switch_id: string; confirm_off: boolean; schedulable: boolean;
  power: string; energy: string; energy_unit: string; state: string; orig: any;
}
const SLUG = /^[a-z][a-z0-9_]{0,29}$/;
const meter = (orig: any, measurement: string, unit?: string) => {
  const m = measurement.trim();
  return m ? { ...(orig ?? {}), measurement: m, ...(unit ? { unit } : {}) } : null;
};

@Component({
  selector: 'app-settings',
  imports: [FormsModule, NgTemplateOutlet],
  template: `
    <h1>Einstellungen</h1>
    @if (loadError()) { <p class="alert" role="alert">{{ loadError() }}</p> }
    @if (restarting()) {
      <div class="overlay" role="alert"><div class="card"><h2>Starte neu …</h2><p class="muted">Die Seite lädt automatisch neu, sobald die App wieder erreichbar ist.</p></div></div>
    }
    @if (needRestart()) {
      <p class="alert warn" role="status">Einige Änderungen sind gespeichert, wirken aber erst nach einem Neustart der App.
        <button type="button" class="link" (click)="confirmRestart.set(true)">Jetzt neu starten</button></p>
    }
    @if (confirmRestart()) {
      <p class="alert" role="alertdialog">Die App ist beim Neustart etwa 5 Sekunden nicht erreichbar. Fortfahren?
        <button type="button" class="link danger" (click)="restartApp()">Neu starten</button>
        <button type="button" class="link" (click)="confirmRestart.set(false)">Abbrechen</button></p>
    }

    @if (data(); as d) {
      <!-- ------------------------------------------------------ Allgemein -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('general')" [attr.aria-expanded]="open() === 'general'"><h2>Allgemein</h2><span class="sub">Becken, Strom- und Wasserpreis, Standort</span></button>
        @if (open() === 'general') {
          <div class="grid">
            <label>Beckeninhalt (Liter) <input type="number" step="any" name="vol" [(ngModel)]="g.volume" /></label>
            <label>Strompreis (€ pro kWh) <input type="number" step="any" name="price" [(ngModel)]="g.price" /></label>
            <label>Wasserpreis (€ pro m³) <input type="number" step="any" name="wprice" placeholder="z. B. 2,10" [(ngModel)]="g.waterPrice" /></label>
            <label>Abwasserpreis (€ pro m³, optional) <input type="number" step="any" name="sprice" placeholder="z. B. 2,80" [(ngModel)]="g.sewagePrice" /></label>
            <label>Breitengrad <input type="number" step="any" name="lat" placeholder="z. B. 51.26" [(ngModel)]="g.lat" /></label>
            <label>Längengrad <input type="number" step="any" name="lon" placeholder="z. B. 9.42" [(ngModel)]="g.lon" /></label>
          </div>
          <p class="muted hint">Wasser- und Abwasserpreis (zu finden auf der Wasserrechnung) werden für die Kosten jedes Wasserwechsels und die Gesamtkosten gebraucht. 1 m³ sind 1000 Liter. Der Abwasserpreis wird zum Wasserpreis addiert; wer keine Abwassergebühr nach Frischwassermaßstab zahlt, lässt ihn leer.</p>
          <h3>Preise von außen über ioBroker (optional)</h3>
          <div class="grid">
            <div class="wide meter">
              <label>Strompreis-Datenpunkt<input name="psE" [(ngModel)]="g.psElec" placeholder="leer = fester Preis von oben" /></label>
              <label>Einheit <select name="psU" [(ngModel)]="g.psUnit"><option value="EUR">€/kWh</option><option value="ct">ct/kWh</option></select></label>
            </div>
            <div class="testrow wide"><button type="button" class="link" (click)="testState('psE', g.psElec || '')">Datenpunkt testen</button><span class="res" [attr.data-ok]="ok('psE')">{{ tests()['psE'] }}</span></div>
            <label class="wide">Wasserpreis-Datenpunkt (€ pro m³)<input name="psW" [(ngModel)]="g.psWater" placeholder="leer = fester Preis von oben" /></label>
            <div class="testrow wide"><button type="button" class="link" (click)="testState('psW', g.psWater || '')">Datenpunkt testen</button><span class="res" [attr.data-ok]="ok('psW')">{{ tests()['psW'] }}</span></div>
            <label class="wide">Abwasserpreis-Datenpunkt (€ pro m³, optional)<input name="psS" [(ngModel)]="g.psSewage" placeholder="leer = fester Preis von oben" /></label>
            <div class="testrow wide"><button type="button" class="link" (click)="testState('psS', g.psSewage || '')">Datenpunkt testen</button><span class="res" [attr.data-ok]="ok('psS')">{{ tests()['psS'] }}</span></div>
          </div>
          <p class="muted hint">Mit einem Datenpunkt übernimmt die App den aktuellen Preis aus ioBroker, z. B. einen dynamischen Strompreis. Sie schreibt jede Preisänderung mit und bewertet den Verbrauch stundengenau mit dem jeweils gültigen Preis, Wasserwechsel mit dem Preis zum Zeitpunkt des Wechsels. Vor dem ersten mitgeschriebenen Wert und bei Ausfall gilt der feste Preis von oben.</p>
          <p class="muted hint">Der Standort wird nur für Zeitpläne nach Sonnenauf- und -untergang gebraucht. Beide Felder leer lassen schaltet das ab. Koordinaten findest du z. B. per Rechtsklick in Online-Karten.</p>
          <ng-container *ngTemplateOutlet="actions; context: { save: 'saveGeneral', secs: ['tank', 'electricity', 'water', 'price_sources', 'location'] }" />
        }
      </section>

      <!-- ------------------------------------------------------ Temperatur -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('temp')" [attr.aria-expanded]="open() === 'temp'"><h2>Temperatur &amp; Heizstab-Schutz</h2><span class="sub">Sensor, Grenzwerte, Failsafe</span></button>
        @if (open() === 'temp') {
          <h3>Temperatursensor (InfluxDB)</h3>
          <div class="grid">
            <label>Bucket <input name="sb" [(ngModel)]="t.series.bucket" /></label>
            <label class="wide">Measurement (meist die ioBroker-State-ID) <input name="sm" [(ngModel)]="t.series.measurement" /></label>
            <label>Field <input name="sf" [(ngModel)]="t.series.field" /></label>
          </div>
          <div class="testrow"><button type="button" class="link" (click)="testSeries('series', t.series.measurement, t.series.bucket, t.series.field)">Messreihe testen</button><span class="res" [attr.data-ok]="ok('series')">{{ tests()['series'] }}</span></div>

          <h3>Grenzwerte</h3>
          <div class="grid">
            <label>Mindestens (°C) <input type="number" step="any" name="lmin" [(ngModel)]="t.limits.min" /></label>
            <label>Höchstens (°C) <input type="number" step="any" name="lmax" [(ngModel)]="t.limits.max" /></label>
            <label>Zielwert (°C) <input type="number" step="any" name="ltar" [(ngModel)]="t.limits.target" /></label>
            <label>Toleranz bis Alarm (°C) <input type="number" step="any" name="lwarn" [(ngModel)]="t.limits.warn_margin" /></label>
            <label>Messwert veraltet nach (Min.) <input type="number" name="lstale" [(ngModel)]="t.limits.stale_after_min" /></label>
          </div>

          <h3>Failsafe für den Heizstab</h3>
          <label class="check"><input type="checkbox" name="fs" [(ngModel)]="t.failsafe.enabled" /> Failsafe aktivieren</label>
          <div class="grid">
            <label>Gerät
              <select name="fsd" [(ngModel)]="t.failsafe.device">
                @for (r of devices; track r.key) { <option [value]="r.key">{{ r.name || r.key }}</option> }
              </select>
            </label>
            <label>Abschalten ab (°C) <input type="number" step="any" name="fsmax" [(ngModel)]="t.failsafe.max_temp" /></label>
            <label>Freigabe unter (°C) <input type="number" step="any" name="fsrel" [(ngModel)]="t.failsafe.release_temp" /></label>
            <label>Auch abschalten, wenn kein Wert seit (Min.) <input type="number" name="fsnd" placeholder="aus" [(ngModel)]="t.failsafe.off_if_no_data_min" /></label>
          </div>
          <p class="muted hint">Zusätzliche Absicherung, ersetzt keinen Hardware-Schutz (Thermostat, Shelly, ioBroker-Skript).</p>
          <ng-container *ngTemplateOutlet="actions; context: { save: 'saveTemp', secs: ['temperature_series', 'temperature_limits', 'failsafe'] }" />
        }
      </section>

      <!-- ------------------------------------------------------ Geräte -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('devices')" [attr.aria-expanded]="open() === 'devices'"><h2>Geräte (Steckdosen)</h2><span class="sub">{{ devices.length }} Geräte, Datenpunkte, Strom</span></button>
        @if (open() === 'devices') {
          @for (r of devices; track r.key; let i = $index) {
            <div class="dev">
              <div class="devhead"><strong>{{ r.name || 'Neues Gerät' }}</strong>
                @if (removing() === r.key) {
                  <button type="button" class="link danger" (click)="removeDevice(i)">Wirklich entfernen</button>
                  <button type="button" class="link" (click)="removing.set(null)">Abbrechen</button>
                } @else { <button type="button" class="link danger" (click)="removing.set(r.key)">Entfernen</button> }
              </div>
              <div class="grid">
                @if (r.isNew) { <label>Schlüssel (a–z, 0–9, _) <input [name]="'k' + i" [(ngModel)]="r.key" placeholder="z. B. heater" /></label> }
                <label>Name <input [name]="'n' + i" [(ngModel)]="r.name" /></label>
                <label class="wide">Schalt-Datenpunkt (ioBroker)<input [name]="'s' + i" [(ngModel)]="r.switch_id" /></label>
              </div>
              <div class="testrow"><button type="button" class="link" (click)="testState('dev' + i, r.switch_id)">Datenpunkt testen</button><span class="res" [attr.data-ok]="ok('dev' + i)">{{ tests()['dev' + i] }}</span></div>
              <div class="checks">
                <label class="check"><input type="checkbox" [name]="'c' + i" [(ngModel)]="r.confirm_off" /> Rückfrage beim Ausschalten</label>
                <label class="check"><input type="checkbox" [name]="'sc' + i" [(ngModel)]="r.schedulable" /> Zeitpläne erlauben</label>
              </div>
              <div class="grid">
                <label class="wide">Leistung in W (Measurement in der InfluxDB, optional)<input [name]="'p' + i" [(ngModel)]="r.power" /></label>
                <div class="wide meter">
                  <label>Energiezähler (Measurement, optional)<input [name]="'e' + i" [(ngModel)]="r.energy" /></label>
                  <label>Einheit
                    <select [name]="'u' + i" [(ngModel)]="r.energy_unit"><option value="Wh">Wh</option><option value="kWh">kWh</option></select>
                  </label>
                </div>
                <label class="wide">Schaltzustand im ioBroker-Log (Measurement, füllt Lücken im Protokoll, optional)<input [name]="'l' + i" [(ngModel)]="r.state" /></label>
              </div>
              <div class="testrow"><button type="button" class="link" (click)="testSeries('dp' + i, r.power, null, 'value')" [disabled]="!r.power.trim()">Leistung testen</button><span class="res" [attr.data-ok]="ok('dp' + i)">{{ tests()['dp' + i] }}</span></div>
            </div>
          }
          <button type="button" class="link add" (click)="addDevice()">+ Gerät hinzufügen</button>
          <ng-container *ngTemplateOutlet="actions; context: { save: 'saveDevices', secs: ['devices'] }" />
        }
      </section>

      <!-- ------------------------------------------------------ Pumpe, Fütterung, Wasserwechsel -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('pump')" [attr.aria-expanded]="open() === 'pump'"><h2>Pumpe, Fütterung &amp; Wasserwechsel</h2><span class="sub">Datenpunkte</span></button>
        @if (open() === 'pump') {
          <h3>Strömungspumpe</h3>
          <label class="check"><input type="checkbox" name="pe" [(ngModel)]="pumpOn" /> Pumpe verwenden</label>
          @if (pumpOn) {
            <div class="grid">
              <label>Name <input name="pn" [(ngModel)]="pump.name" /></label>
              <label class="wide">Drehzahl-Datenpunkt (0–100)<input name="ps" [(ngModel)]="pump.speed_id" /></label>
              <label>Minimum (%) <input type="number" name="pmin" [(ngModel)]="pump.speed_min" /></label>
              <label>Maximum (%) <input type="number" name="pmax" [(ngModel)]="pump.speed_max" /></label>
              <label class="wide">Leistung (Measurement, optional)<input name="pp" [(ngModel)]="pumpPower" /></label>
              <div class="wide meter">
                <label>Energiezähler (Measurement, optional)<input name="pen" [(ngModel)]="pumpEnergy" /></label>
                <label>Einheit <select name="pu" [(ngModel)]="pumpUnit"><option value="Wh">Wh</option><option value="kWh">kWh</option></select></label>
              </div>
            </div>
            <div class="testrow"><button type="button" class="link" (click)="testState('pump', pump.speed_id)">Datenpunkt testen</button><span class="res" [attr.data-ok]="ok('pump')">{{ tests()['pump'] }}</span></div>
          }

          <h3>Fütterung</h3>
          <label class="check"><input type="checkbox" name="fe" [(ngModel)]="feedOn" /> Fütterungsknopf verwenden</label>
          @if (feedOn) {
            <div class="grid">
              <label class="wide">Trigger (true = starten, false = abbrechen)<input name="ft" [(ngModel)]="feed.trigger_id" /></label>
              <label class="wide">Aktiv-Status<input name="fa" [(ngModel)]="feed.active_id" /></label>
              <label class="wide">Restzeit in Sekunden<input name="fr" [(ngModel)]="feed.remaining_id" /></label>
            </div>
            <div class="testrow"><button type="button" class="link" (click)="testState('feed', feed.active_id)">Aktiv-Status testen</button><span class="res" [attr.data-ok]="ok('feed')">{{ tests()['feed'] }}</span></div>
          }

          <h3>Wasserwechsel-Modus</h3>
          <label class="check"><input type="checkbox" name="we" [(ngModel)]="wcOn" /> Wasserwechsel-Knopf verwenden</label>
          @if (wcOn) {
            <div class="grid">
              <label class="wide">Trigger (true = starten, false = beenden)<input name="wt" [(ngModel)]="wc.trigger_id" /></label>
              <label class="wide">Aktiv-Status<input name="wa" [(ngModel)]="wc.active_id" /></label>
            </div>
            <div class="testrow"><button type="button" class="link" (click)="testState('wc', wc.active_id)">Aktiv-Status testen</button><span class="res" [attr.data-ok]="ok('wc')">{{ tests()['wc'] }}</span></div>
          }
          <ng-container *ngTemplateOutlet="actions; context: { save: 'savePump', secs: ['pump', 'feeding', 'waterchange'] }" />
        }
      </section>

      <!-- ------------------------------------------------------ Zeitpläne -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('sched')" [attr.aria-expanded]="open() === 'sched'"><h2>Zeitpläne</h2><span class="sub">Abgleich und manuelles Schalten</span></button>
        @if (open() === 'sched') {
          <div class="grid">
            <label>Abgleich alle (Sekunden) <input type="number" name="si" [(ngModel)]="sched.interval_s" /></label>
          </div>
          <label class="check"><input type="checkbox" name="so" [(ngModel)]="sched.external_overrides" /> Schalten von außen (Shelly-App, Taster) übersteuert den Zeitplan bis zum nächsten Schaltpunkt</label>
          <ng-container *ngTemplateOutlet="actions; context: { save: 'saveSched', secs: ['scheduler'] }" />
        }
      </section>

      <!-- ------------------------------------------------------ Leitungswasser & Salz -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('tap')" [attr.aria-expanded]="open() === 'tap'"><h2>Leitungswasser &amp; Salz</h2><span class="sub">Grundlage für den Salzrechner</span></button>
        @if (open() === 'tap') {
          <h3>Leitungswasser</h3>
          <div class="grid">
            <label>KH (°dH) <input type="number" step="any" name="tk" [(ngModel)]="tap.kh" /></label>
            <label>GH (°dH) <input type="number" step="any" name="tg" [(ngModel)]="tap.gh" /></label>
            <label>pH <input type="number" step="any" name="tp" [(ngModel)]="tap.ph" /></label>
          </div>
          <h3>Mineralsalz (Herstellerangabe)</h3>
          <div class="grid">
            <label class="wide">Name <input name="sn" [(ngModel)]="salt.name" /></label>
            <label>Gramm <input type="number" step="any" name="sg" [(ngModel)]="salt.grams" /></label>
            <label>in Litern Wasser <input type="number" step="any" name="sl" [(ngModel)]="salt.liters" /></label>
            <label>erhöht KH um (°dH) <input type="number" step="any" name="sk" [(ngModel)]="salt.delta_kh" /></label>
            <label>erhöht GH um (°dH) <input type="number" step="any" name="sh" [(ngModel)]="salt.delta_gh" /></label>
          </div>
          <p class="muted hint">Beispiel: „5 g in 100 l erhöhen die GH um 1,3 °dH“ → Gramm 5, Liter 100, GH 1,3. Fehlt ein Wert (KH oder GH), wird dieser nicht berechnet.</p>
          <ng-container *ngTemplateOutlet="actions; context: { save: 'saveTap', secs: ['tapwater', 'salt'] }" />
        }
      </section>

      <!-- ------------------------------------------------------ Benachrichtigungen -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('notif'); push.refresh()" [attr.aria-expanded]="open() === 'notif'"><h2>Benachrichtigungen</h2><span class="sub">Push auf dieses Gerät</span></button>
        @if (open() === 'notif') {
          <h3>Dieses Gerät</h3>
          @switch (push.state()) {
            @case ('insecure') { <p class="warnbox">Browser-Push funktioniert nur über <b>HTTPS</b> (oder localhost). Aktuell wird die Seite über reines HTTP geladen. Siehe README: „HTTPS einrichten“.</p> }
            @case ('unsupported') { <p class="warnbox">Dieser Browser unterstützt keine Push-Nachrichten. Auf dem iPhone/iPad muss die App zuerst über „Zum Home-Bildschirm“ installiert und von dort geöffnet werden (iOS 16.4 oder neuer).</p> }
            @case ('denied') { <p class="warnbox">Benachrichtigungen sind für diese Seite im Browser blockiert. Das lässt sich in den Website-Einstellungen des Browsers wieder erlauben.</p> }
            @case ('on') {
              <p class="okbox">Aktiv auf diesem Gerät ({{ push.devices() }} {{ push.devices() === 1 ? 'Gerät' : 'Geräte' }} insgesamt).</p>
              <div class="buttons"><button type="button" class="btn" [disabled]="push.busy()" (click)="push.test()">Testnachricht senden</button>
                <button type="button" class="btn ghost" [disabled]="push.busy()" (click)="push.disable()">Auf diesem Gerät ausschalten</button></div>
            }
            @default { <button type="button" class="btn" [disabled]="push.busy()" (click)="push.enable()">Auf diesem Gerät aktivieren</button> }
          }
          @if (push.error()) { <p class="err" role="alert">{{ push.error() }}</p> }
          @if (!push.contactSet()) { <p class="warnbox">Bitte unten deine E-Mail-Adresse als Absender eintragen. Manche Push-Dienste (z. B. Apple) lehnen sonst Nachrichten ab.</p> }

          <h3>Was gemeldet wird</h3>
          <div class="checks col">
            <label class="check"><input type="checkbox" name="nt" [(ngModel)]="notif.temperature" /> Temperatur außerhalb des Bereichs oder veralteter Messwert</label>
            <label class="check"><input type="checkbox" name="nf" [(ngModel)]="notif.failsafe" /> Sicherheitsabschaltung des Heizstabs</label>
            <label class="check"><input type="checkbox" name="nw" [(ngModel)]="notif.water_values" /> Wasserwert außerhalb des Sollbereichs</label>
            <label class="check"><input type="checkbox" name="nr" [(ngModel)]="notif.reminders" /> Tägliche Übersicht fälliger Aufgaben</label>
            <label class="check"><input type="checkbox" name="nm" [(ngModel)]="notif.waterchange_mode" /> Wasserwechsel-Modus länger als 2 Stunden aktiv</label>
            <label class="check"><input type="checkbox" name="nc" [(ngModel)]="notif.connection" /> ioBroker oder InfluxDB länger nicht erreichbar</label>
          </div>
          <div class="grid">
            <label>Tägliche Übersicht um <input type="time" name="ntime" [(ngModel)]="notif.reminder_time" /></label>
            <label>Alarm wiederholen nach (Std.) <input type="number" name="nrep" [(ngModel)]="notif.repeat_hours" /></label>
            <label class="wide">Absender (E-Mail-Adresse) <input name="nmail" placeholder="du@beispiel.de" [(ngModel)]="notif.contact" /></label>
          </div>
          <ng-container *ngTemplateOutlet="actions; context: { save: 'saveNotif', secs: ['notifications'] }" />
        }
      </section>

      <!-- ------------------------------------------------------ System -->
      <section class="card">
        <button type="button" class="head" (click)="toggle('system')" [attr.aria-expanded]="open() === 'system'"><h2>System</h2><span class="sub">Verbindungen, Neustart</span></button>
        @if (open() === 'system') {
          <dl class="info">
            <dt>InfluxDB</dt><dd>{{ d.info.influx_url }} (Org {{ d.info.influx_org }}, Bucket {{ d.info.app_bucket }})</dd>
            <dt>ioBroker</dt><dd>{{ d.info.iobroker_url }}</dd>
            <dt>Anmeldung</dt><dd>{{ d.info.auth_mode === 'pin' ? 'PIN' : 'keine' }}</dd>
            <dt>Zeitzone</dt><dd>{{ d.info.timezone }}</dd>
            <dt>Datenbank</dt><dd>{{ d.info.db_path }}</dd>
            <dt>config.yaml</dt><dd>{{ d.info.config_file }}</dd>
          </dl>
          <p class="muted hint">Verbindungsdaten (URLs, Org, Anmeldung) und Zugangsdaten (Tokens, PIN) stehen bewusst nur in <code>config.yaml</code> und <code>aquarium.env</code> und werden dort geändert.</p>
          @if (!d.info.supervised && !d.info.demo) { <p class="warnbox">Die App läuft nicht unter systemd. Ein Neustart über diese Seite beendet sie nur; dann muss sie von Hand wieder gestartet werden.</p> }
          <button type="button" class="btn ghost restart" (click)="confirmRestart.set(true)">App neu starten</button>
        }
      </section>
    }

    <ng-template #actions let-save="save" let-secs="secs">
      @if (err().length) { <ul class="errs" role="alert">@for (e of err(); track e) { <li>{{ e }}</li> }</ul> }
      @if (msg()) { <p class="okbox" role="status">{{ msg() }}</p> }
      <div class="buttons">
        <button type="button" class="btn" [disabled]="saving()" (click)="run(save)">Speichern</button>
        @if (anyOverridden(secs)) { <button type="button" class="link" (click)="reset(secs)">Auf config.yaml zurücksetzen</button> }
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
    .grid { display: grid; gap: 12px; grid-template-columns: repeat(auto-fill, minmax(min(100%, 190px), 1fr)); align-items: start; margin-top: 6px; }
    .grid .wide { grid-column: 1 / -1; }
    .meter { display: grid; grid-template-columns: minmax(0, 1fr) 130px; gap: 12px; align-items: start; }
    .meter label { min-width: 0; }
    @media (max-width: 520px) { .meter { grid-template-columns: minmax(0, 1fr); } }
    .restart { margin-top: 20px; }
    label { display: grid; gap: 4px; font-size: 0.88rem; color: var(--muted); }
    label.check { display: flex; align-items: center; gap: 10px; color: var(--text); font-size: 0.95rem; margin: 8px 0; }
    input, select { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 46px; color: var(--text); width: 100%; }
    select option { background: var(--deep); color: var(--text); }
    input[type='checkbox'] { width: 22px; height: 22px; min-height: 22px; accent-color: var(--accent); flex: none; }
    .checks { display: flex; gap: 20px; flex-wrap: wrap; } .checks.col { flex-direction: column; gap: 0; }
    .dev { border-top: 1px solid var(--card-edge); padding: 14px 0 6px; margin-top: 14px; }
    .devhead { display: flex; align-items: center; gap: 14px; justify-content: space-between; }
    .testrow { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-top: 4px; }
    .res { font-size: 0.88rem; color: var(--muted); } .res[data-ok='true'] { color: var(--accent); } .res[data-ok='false'] { color: var(--alarm); }
    .hint { font-size: 0.85rem; margin: 10px 0 0; }
    .link { background: none; border: 0; padding: 8px 0; color: var(--accent); min-height: 40px; }
    .link.danger { color: var(--alarm); } .link.add { margin-top: 10px; } .link:disabled { opacity: 0.4; }
    .alert .link { margin-left: 12px; }
    .buttons { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; margin-top: 16px; }
    .btn.ghost { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    .errs { margin: 14px 0 0; padding: 10px 16px 10px 32px; border-radius: 12px; border: 1px solid var(--alarm); color: var(--alarm); font-size: 0.92rem; }
    .err { color: var(--alarm); margin: 8px 0 0; }
    .okbox { margin: 12px 0 0; padding: 10px 14px; border-radius: 12px; border: 1px solid var(--accent); color: var(--accent); }
    .warnbox { margin: 8px 0; padding: 10px 14px; border-radius: 12px; border: 1px solid var(--warn); color: var(--text); font-size: 0.92rem; }
    .info { display: grid; grid-template-columns: max-content 1fr; gap: 6px 16px; margin: 14px 0 0; }
    .info dt { color: var(--muted); } .info dd { margin: 0; overflow-wrap: anywhere; }
    .overlay { position: fixed; inset: 0; z-index: 50; display: grid; place-items: center; background: rgba(2, 10, 14, 0.7); }
    code { font-size: 0.9em; }
  `,
})
export class SettingsPage implements OnInit {
  private api = inject(ApiService);
  push = inject(PushService);
  data = signal<SettingsResponse | null>(null);
  open = signal<string | null>('general');
  loadError = signal('');
  msg = signal('');
  err = signal<string[]>([]);
  saving = signal(false);
  needRestart = signal(false);
  confirmRestart = signal(false);
  restarting = signal(false);
  removing = signal<string | null>(null);
  tests = signal<Record<string, string>>({});

  g: any = {}; t: any = { series: {}, limits: {}, failsafe: {} };
  devices: DevRow[] = [];
  pump: any = {}; pumpOn = false; pumpPower = ''; pumpEnergy = ''; pumpUnit = 'Wh';
  feed: any = {}; feedOn = false; wc: any = {}; wcOn = false;
  sched: any = {}; tap: any = {}; salt: any = {}; notif: any = {};

  ngOnInit() { this.load(); }

  private load() {
    this.api.settings().subscribe({
      next: (d) => { this.data.set(d); this.fill(d); this.loadError.set(''); },
      error: () => this.loadError.set('Die Einstellungen konnten nicht geladen werden.'),
    });
  }

  private fill(d: SettingsResponse) {
    const s = structuredClone(d.sections);
    this.g = { volume: s['tank'].volume_l, price: s['electricity'].price_eur_kwh, waterPrice: s['water'].price_eur_m3, sewagePrice: s['water'].sewage_eur_m3, psElec: s['price_sources'].electricity_id ?? '', psUnit: s['price_sources'].electricity_unit ?? 'EUR', psWater: s['price_sources'].water_id ?? '', psSewage: s['price_sources'].sewage_id ?? '', lat: s['location'].latitude, lon: s['location'].longitude };
    this.t = { series: s['temperature_series'], limits: s['temperature_limits'], failsafe: s['failsafe'] };
    this.devices = Object.entries<any>(s['devices']).map(([key, v]) => ({
      key, isNew: false, name: v.name, switch_id: v.switch_id, confirm_off: v.confirm_off, schedulable: v.schedulable,
      power: v.power?.measurement ?? '', energy: v.energy?.measurement ?? '', energy_unit: v.energy?.unit ?? 'Wh', state: v.state?.measurement ?? '', orig: v,
    }));
    this.pumpOn = !!s['pump']; this.pump = s['pump'] ?? { name: 'Strömungspumpe', speed_id: '', speed_min: 0, speed_max: 100, power: null, energy: null };
    this.pumpPower = this.pump.power?.measurement ?? ''; this.pumpEnergy = this.pump.energy?.measurement ?? ''; this.pumpUnit = this.pump.energy?.unit ?? 'Wh';
    this.feedOn = !!s['feeding']; this.feed = s['feeding'] ?? { trigger_id: '', active_id: '', remaining_id: '' };
    this.wcOn = !!s['waterchange']; this.wc = s['waterchange'] ?? { trigger_id: '', active_id: '' };
    this.sched = s['scheduler']; this.tap = s['tapwater']; this.salt = s['salt']; this.notif = s['notifications'];
    this.notif.contact = String(this.notif.contact ?? '').replace(/^mailto:/, '');
  }

  toggle(id: string) { this.open.set(this.open() === id ? null : id); this.msg.set(''); this.err.set([]); }
  anyOverridden(secs: string[]) { return secs.some((s) => this.data()?.overridden.includes(s)); }
  ok(key: string) { const v = this.tests()[key]; return v ? String(v.startsWith('✓')) : ''; }

  // ---- Testen
  private setTest(key: string, text: string) { this.tests.update((t) => ({ ...t, [key]: text })); }
  testState(key: string, id: string) {
    if (!id.trim()) { this.setTest(key, '✗ Bitte erst einen Datenpunkt eintragen'); return; }
    this.setTest(key, 'Prüfe …');
    this.api.testState(id).subscribe({
      next: (r) => this.setTest(key, r.ok ? `✓ gefunden, aktueller Wert: ${r.value}` : `✗ ${r.error}`),
      error: () => this.setTest(key, '✗ Server nicht erreichbar'),
    });
  }
  testSeries(key: string, measurement: string, bucket: string | null, field: string) {
    if (!measurement.trim()) { this.setTest(key, '✗ Bitte erst ein Measurement eintragen'); return; }
    this.setTest(key, 'Prüfe …');
    this.api.testSeries(measurement, bucket, field).subscribe({
      next: (r) => this.setTest(key, r.ok ? `✓ letzter Wert ${String(r.value).replace('.', ',')} (vor ${r.age_min} Min.)` : `✗ ${r.error}`),
      error: () => this.setTest(key, '✗ Server nicht erreichbar'),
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
      this.err.set(Array.isArray(d) ? d : [typeof d === 'string' ? d : e?.message ?? 'Speichern fehlgeschlagen.']);
    } finally {
      this.saving.set(false);
    }
  }

  async reset(secs: string[]) {
    this.err.set([]); this.msg.set('');
    try {
      for (const s of secs) if (this.data()?.overridden.includes(s)) { const r = await firstValueFrom(this.api.resetSection(s)); if (r.restart_required) this.needRestart.set(true); }
      this.msg.set('Zurückgesetzt auf die Werte der config.yaml.');
      this.load();
    } catch { this.err.set(['Zurücksetzen fehlgeschlagen.']); }
  }

  saveGeneral() {
    return (async () => {
      await this.put('tank', { volume_l: this.g.volume });
      await this.put('electricity', { price_eur_kwh: this.g.price });
      await this.put('water', { price_eur_m3: this.g.waterPrice, sewage_eur_m3: this.g.sewagePrice });
      const id = (v: string) => (v ?? '').trim() || null;
      await this.put('price_sources', { electricity_id: id(this.g.psElec), electricity_unit: this.g.psUnit, water_id: id(this.g.psWater), sewage_id: id(this.g.psSewage) });
      await this.put('location', { latitude: this.g.lat, longitude: this.g.lon });
    })();
  }
  saveTemp() {
    return (async () => {
      await this.put('temperature_series', this.t.series);
      await this.put('temperature_limits', this.t.limits);
      await this.put('failsafe', this.t.failsafe);
    })();
  }
  addDevice() {
    this.devices.push({ key: '', isNew: true, name: '', switch_id: '', confirm_off: false, schedulable: false, power: '', energy: '', energy_unit: 'Wh', state: '', orig: {} });
  }
  removeDevice(i: number) { this.devices.splice(i, 1); this.removing.set(null); }
  saveDevices() {
    const out: Record<string, unknown> = {};
    for (const r of this.devices) {
      if (!SLUG.test(r.key)) throw { error: { detail: [`Schlüssel „${r.key}“ ist ungültig: nur a–z, 0–9 und _, mit einem Buchstaben beginnen.`] } };
      if (out[r.key]) throw { error: { detail: [`Schlüssel „${r.key}“ kommt doppelt vor.`] } };
      out[r.key] = { ...r.orig, name: r.name, switch_id: r.switch_id.trim(), confirm_off: r.confirm_off, schedulable: r.schedulable,
        power: meter(r.orig.power, r.power), energy: meter(r.orig.energy, r.energy, r.energy_unit), state: meter(r.orig.state, r.state) };
    }
    return this.put('devices', out);
  }
  savePump() {
    return (async () => {
      await this.put('pump', this.pumpOn ? { ...this.pump, speed_id: this.pump.speed_id.trim(), power: meter(this.pump.power, this.pumpPower), energy: meter(this.pump.energy, this.pumpEnergy, this.pumpUnit) } : null);
      await this.put('feeding', this.feedOn ? this.feed : null);
      await this.put('waterchange', this.wcOn ? this.wc : null);
    })();
  }
  saveSched() { return this.put('scheduler', this.sched); }
  saveTap() {
    return (async () => { await this.put('tapwater', this.tap); await this.put('salt', this.salt); })();
  }
  saveNotif() { return this.put('notifications', this.notif); }

  // ---- Neustart
  async restartApp() {
    this.confirmRestart.set(false);
    try {
      const r = await firstValueFrom(this.api.restart());
      if (!r.restarting) { this.needRestart.set(false); this.msg.set(r.note ?? ''); return; }
    } catch { return; }
    this.restarting.set(true);
    await new Promise((res) => setTimeout(res, 2500));
    for (let i = 0; i < 45; i++) {
      try { const r = await fetch('/api/health', { cache: 'no-store' }); if (r.ok) { location.reload(); return; } } catch { /* noch nicht wieder da */ }
      await new Promise((res) => setTimeout(res, 1000));
    }
    this.restarting.set(false);
    this.err.set(['Die App ist nach 45 Sekunden nicht wieder erreichbar. Bitte auf dem Server prüfen: systemctl status aquarium']);
  }
}
