import { Component, DestroyRef, OnInit, computed, inject, signal } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { ApiService, JournalMarker, StockAnimal, StockAnimalDraft, StockDetail, StockEvent, StockEventDraft, StockTank, fmtEur } from '../core/api';
import { parseNum } from '../core/format';
import { dtf, t, tl } from '../core/i18n';
import { PhotoCache, categoryColor, categoryLabel, markerSeries, markerTooltip, markersNear } from '../core/journal';
import { Session } from '../core/session';
import {
  ANIMAL_KINDS, CHANGE_KINDS, DOWN_KINDS, KIND_COLORS, KIND_ICONS, dayInput, dayMs, errText, eventDelta, eventLabel, hasProfile, kindCount, kindLabel,
} from '../core/stock';
import { userLabel } from '../core/user-label';
import { EChart, chartColors } from '../ui/echart';
import { JournalPhotoView } from '../ui/journal-photo';
import { StockGroupForm } from '../ui/stock-group-form';
import { StockProfileCard } from '../ui/stock-profile';

type ChangeKind = StockEventDraft['kind'];
interface ChangeForm { kind: ChangeKind; day: string; amount: string; animal: string; note: string; journal: boolean }
interface AnimalForm {
  id?: number; name: string; introduced: string; sex: StockAnimal['sex']; origin: string; price: string; notes: string;
  added: boolean; journal: boolean; photo: number | null;
}

const dayFmt = { format: (d: number) => dtf({ day: '2-digit', month: '2-digit', year: 'numeric' }).format(d) };
const shortFmt = { format: (d: number) => dtf({ day: '2-digit', month: '2-digit', year: '2-digit' }).format(d) };

/** Detailseite einer Art: Stammdaten, Verlauf der Anzahl, Veränderungen, Einzeltiere und Tagebucheinträge. */
@Component({
  selector: 'app-stock-detail',
  imports: [FormsModule, NgTemplateOutlet, RouterLink, EChart, JournalPhotoView, StockGroupForm, StockProfileCard],
  template: `
    <p class="back"><a routerLink="/tagebuch/bestand" [queryParams]="g()?.archived ? { typ: 'archive' } : {}">← {{ tr('st.back') }}</a></p>
    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }

    @if (g(); as g) {
      @if (editing()) {
        <app-stock-group-form [group]="g" (saved)="editing.set(false); set($event)" (cancelled)="editing.set(false)" (deleted)="deleted()" />
      } @else {
        <section class="card head" [style.--kc]="color()">
          <div class="img" [class.clickable]="!!g.photo" (click)="g.photo && bigPhoto.set(g.photo)">
            @if (g.photo) { <app-journal-photo [photoId]="g.photo" source="stock" [thumb]="false" [alt]="g.name" /> }
            @else { <svg class="ph" viewBox="0 0 24 24" aria-hidden="true"><path [attr.d]="icon()" /></svg> }
          </div>
          <div class="info">
            <span class="kind">{{ kindLabel(g.kind) }}</span>
            <h2>{{ g.name }}</h2>
            @if (g.scientific) { <i class="muted">{{ g.scientific }}</i> }
            <p class="big"><b>{{ g.count }}</b> {{ countWord() }}
              @if (g.archived) { <span class="badge">{{ tr('st.in_archive') }}</span> }
            </p>
            <dl>
              <dt>{{ tr('st.introduced') }}</dt><dd>{{ day(g.introduced) }}</dd>
              @if (g.animals_active) {
                <dt>{{ tr('st.animals') }}</dt>
                <dd>{{ tr('st.n_animals', { n: g.animals_active }) }}@if (g.males || g.females) { · ♂ {{ g.males }} · ♀ {{ g.females }} }</dd>
              }
              @if (g.price !== null) { <dt>{{ tr('st.unit_price_short') }}</dt><dd>{{ eur(g.price) }}</dd> }
              @if (g.value !== null) {
                <dt>{{ tr('st.value') }}</dt>
                <dd>{{ eur(g.value) }}@if (g.unpriced) { <span class="muted"> · {{ tr('st.unpriced_animals', { n: g.unpriced }) }}</span> }</dd>
              }
              @if (g.tag) {
                <dt>{{ tr('st.tag') }}</dt><dd>@if (session.on('journal')) { <a routerLink="/tagebuch" [queryParams]="{ tag: g.tag }">#{{ g.tag }}</a> } @else { #{{ g.tag }} }</dd>
              }
            </dl>
            @if (g.notes) { <p class="notes">{{ g.notes }}</p> }
            @if (session.canEdit()) {
              <div class="actions">
                @if (!change()) { <button class="btn" type="button" (click)="openChange()">{{ tr('st.add_change') }}</button> }
                <button class="btn ghost" type="button" (click)="editing.set(true)">{{ tr('schedules.bearbeiten') }}</button>
              </div>
            }
          </div>
        </section>
      }

      @if (!editing() && brief()) { <app-stock-profile [group]="g" [tank]="tank()" /> }

      @if (change(); as c) {
        <form class="card editor" (ngSubmit)="saveChange()">
          <h2>{{ tr('st.add_change') }}</h2>
          <div class="seg" role="radiogroup" [attr.aria-label]="tr('st.change_kind')">
            @for (k of changeKinds; track k) {
              <button type="button" role="radio" [attr.aria-checked]="c.kind === k" [class.on]="c.kind === k" (click)="c.kind = k">{{ evLabel(k) }}</button>
            }
          </div>
          <div class="row3">
            <label>{{ tr('st.date') }} <input type="date" name="day" [(ngModel)]="c.day" [max]="today" required /></label>
            @if (isDown(c.kind) && activeAnimals().length) {
              <label>{{ tr('st.which_animal') }}
                <select name="animal" [(ngModel)]="c.animal">
                  <option value="">{{ tr('st.no_animal') }}</option>
                  @for (a of activeAnimals(); track a.id) { <option [value]="a.id">{{ a.name }}</option> }
                </select>
              </label>
            }
            @if (!c.animal || !isDown(c.kind)) {
              <label>{{ c.kind === 'count' ? tr('st.new_count') : tr('st.amount') }} <input name="amount" inputmode="numeric" [(ngModel)]="c.amount" required /></label>
            }
          </div>
          <p class="muted preview">{{ preview(c) }}</p>
          <label>{{ tr('jr.text') }} <textarea name="note" rows="2" [(ngModel)]="c.note" maxlength="10000"></textarea></label>
          @if (session.on('journal')) { <label class="check"><input type="checkbox" name="journal" [(ngModel)]="c.journal" /> {{ tr('st.make_journal') }}</label> }
          @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
          <div class="buttons">
            <button class="btn" type="submit" [disabled]="saving()">{{ tr('schedules.speichern') }}</button>
            <button class="btn ghost" type="button" (click)="change.set(null)">{{ tr('control.abbrechen') }}</button>
          </div>
        </form>
      }

      <section class="card chart-card">
        <h2>{{ tr('st.history') }}</h2>
        <div class="chart"><app-echart [option]="chart()" (markClick)="openEntry($event)" /></div>
      </section>

      @if (animalKinds.includes(g.kind)) {
        <section class="card">
          <div class="sec-head">
            <h2>{{ tr('st.animals') }}</h2>
            @if (session.canEdit() && !animalForm()) { <button class="btn ghost small" type="button" (click)="newAnimal()">{{ tr('st.add_animal') }}</button> }
          </div>
          <p class="muted hint">{{ tr('st.animals_hint', { n: g.count - g.animals_active }) }}</p>
          @if (animalForm(); as a) { @if (!a.id) { <ng-container [ngTemplateOutlet]="animalEditor" /> } }
          <div class="animals">
            @for (a of activeAnimals(); track a.id) {
              @if (animalForm()?.id === a.id) { <ng-container [ngTemplateOutlet]="animalEditor" /> }
              @else { <ng-container [ngTemplateOutlet]="animalCard" [ngTemplateOutletContext]="{ $implicit: a }" /> }
            }
          </div>
          @if (goneAnimals().length) {
            <h3 class="sub">{{ tr('st.archive') }}</h3>
            <div class="animals">
              @for (a of goneAnimals(); track a.id) {
                @if (animalForm()?.id === a.id) { <ng-container [ngTemplateOutlet]="animalEditor" /> }
                @else { <ng-container [ngTemplateOutlet]="animalCard" [ngTemplateOutletContext]="{ $implicit: a }" /> }
              }
            </div>
          }
        </section>
      }

      <section class="card">
        <h2>{{ tr('st.changes') }}</h2>
        <ul class="events">
          @for (e of g.events; track e.id) {
            <li [class.down]="isDown(e.kind)">
              <time class="muted">{{ day(e.t) }}</time>
              <span class="ev">{{ evLabel(e.kind) }}</span>
              <b class="delta">{{ delta(e) }}</b>
              <span class="after muted">→ {{ e.count }}</span>
              <span class="rest">
                @if (e.animal) { <b>{{ e.animal }}</b> }
                @if (e.note) { <span class="note">{{ e.note }}</span> }
              </span>
              <span class="right">
                @if (e.journal_id && session.on('journal')) { <a [routerLink]="['/tagebuch']" [queryParams]="{ eintrag: e.journal_id }" [title]="tr('st.open_entry')">{{ tr('jr.title') }}</a> }
                @if (e.user) { <span class="muted by">{{ userLabel(e.user, e.user_deleted) }}</span> }
                @if (session.canEdit() && e.kind !== 'start') {
                  @if (confirmUndo() === e.id) {
                    <button type="button" class="link danger" (click)="undo(e)">{{ tr('st.undo_confirm') }}</button>
                  } @else {
                    <button type="button" class="link" (click)="confirmUndo.set(e.id)" [title]="tr('st.undo_hint')">{{ tr('st.undo') }}</button>
                  }
                }
              </span>
            </li>
          }
        </ul>
        @if (undoError()) { <p class="err" role="alert">{{ undoError() }}</p> }
      </section>

      @if (session.on('journal')) {
      <section class="card">
        <div class="sec-head">
          <h2>{{ tr('st.journal') }}</h2>
          @if (g.tag) { <a routerLink="/tagebuch" [queryParams]="{ tag: g.tag }">{{ tr('st.journal_all', { tag: g.tag }) }}</a> }
        </div>
        @if (!g.tag) { <p class="muted">{{ tr('st.journal_no_tag') }}</p> }
        <ul class="journal">
          @for (j of g.journal; track j.id) {
            <li [style.--cat]="catColor(j.category)">
              <a [routerLink]="['/tagebuch']" [queryParams]="{ eintrag: j.id }">
                <time class="muted">{{ day(j.t) }}</time>
                <span class="cat">{{ catLabel(j.category) }}</span>
                <span class="jt">{{ j.title }}</span>
                @if (j.photos.length) { <span class="muted cam" [attr.aria-label]="tr('st.photos_n', { n: j.photos.length })">📷 {{ j.photos.length }}</span> }
              </a>
            </li>
          } @empty {
            @if (g.tag) { <li class="muted none">{{ tr('st.journal_empty', { tag: g.tag }) }}</li> }
          }
        </ul>
      </section>
      }
    } @else if (!error()) {
      <p class="muted">{{ tr('st.loading') }}</p>
    }

    @if (bigPhoto(); as p) {
      <div class="lightbox" role="dialog" aria-modal="true" (click)="bigPhoto.set(null)">
        <app-journal-photo class="lb" [photoId]="p" source="stock" [thumb]="false" />
        <button type="button" class="lb-close" (click)="bigPhoto.set(null)" [attr.aria-label]="tr('water_values.schliessen')">✕</button>
      </div>
    }

    <ng-template #animalCard let-a>
      <article class="animal" [class.gone]="a.gone">
        <div class="aimg" [class.clickable]="!!a.photo" (click)="a.photo && bigPhoto.set(a.photo)">
          @if (a.photo) { <app-journal-photo [photoId]="a.photo" source="stock" [alt]="a.name" /> }
          @else { <svg class="ph" viewBox="0 0 24 24" aria-hidden="true"><path [attr.d]="icon()" /></svg> }
        </div>
        <div class="ainfo">
          <h3>{{ a.name }} <span class="sex" [attr.title]="sexLabel(a.sex)">{{ sexSym(a.sex) }}</span></h3>
          <p class="muted">
            @if (a.introduced) { {{ tr('st.since', { d: day(a.introduced) }) }} }
            @if (a.origin) { · {{ originLabel(a.origin) }} }
            @if (a.price !== null) { · {{ eur(a.price) }} }
          </p>
          @if (a.gone) { <p class="gone-t">{{ a.gone_kind === 'loss' ? tr('st.died_on', { d: day(a.gone) }) : tr('st.given_on', { d: day(a.gone) }) }}</p> }
          @if (a.notes) { <p class="notes">{{ a.notes }}</p> }
          @if (session.canEdit()) { <button type="button" class="link" (click)="editAnimal(a)">{{ tr('schedules.bearbeiten') }}</button> }
        </div>
      </article>
    </ng-template>

    <ng-template #animalEditor>
      @if (animalForm(); as a) {
        <form class="editor inner" (ngSubmit)="saveAnimal()">
          <h3>{{ a.id ? tr('st.edit_animal') : tr('st.add_animal') }}</h3>
          <div class="row3">
            <label>{{ tr('st.animal_name') }} <input name="aname" [(ngModel)]="a.name" maxlength="80" required [placeholder]="tr('st.animal_name_hint')" /></label>
            <label>{{ tr('st.sex') }}
              <select name="sex" [(ngModel)]="a.sex">
                <option value="unknown">{{ sexLabel('unknown') }}</option>
                <option value="male">♂ {{ sexLabel('male') }}</option>
                <option value="female">♀ {{ sexLabel('female') }}</option>
              </select>
            </label>
            <label>{{ tr('st.introduced') }} <input name="aintro" type="date" [(ngModel)]="a.introduced" [max]="today" /></label>
          </div>
          <div class="row3">
            <label>{{ tr('st.origin') }}
              <select name="origin" [(ngModel)]="a.origin">
                <option value="">–</option>
                @for (o of origins; track o) { <option [value]="o">{{ originLabel(o) }}</option> }
              </select>
            </label>
            <label>{{ tr('st.price') }} <input name="price" inputmode="decimal" [(ngModel)]="a.price" placeholder="0,00" /></label>
          </div>
          <label>{{ tr('st.notes') }} <textarea name="anotes" rows="2" [(ngModel)]="a.notes" maxlength="10000"></textarea></label>
          <div class="photo-row">
            <div class="pv">
              @if (animalPending(); as p) { <img [src]="p.url" alt="" /> }
              @else if (a.photo) { <app-journal-photo [photoId]="a.photo" source="stock" /> }
              @else { <span class="none muted">{{ tr('st.no_photo') }}</span> }
            </div>
            <label class="btn ghost small pick"><input type="file" accept="image/*" (change)="pickAnimal($event)" />{{ a.photo || animalPending() ? tr('st.photo_change') : tr('st.photo_add') }}</label>
            @if (animalPending() || a.photo) { <button type="button" class="link danger" (click)="dropAnimalPhoto(a)">{{ tr('jr.remove_photo') }}</button> }
          </div>
          @if (!a.id) {
            <label class="check"><input type="checkbox" name="added" [(ngModel)]="a.added" /> {{ tr('st.animal_added') }}</label>
            @if (a.added && session.on('journal')) { <label class="check"><input type="checkbox" name="ajournal" [(ngModel)]="a.journal" /> {{ tr('st.make_journal') }}</label> }
          }
          @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
          <div class="buttons">
            <button class="btn" type="submit" [disabled]="saving()">{{ tr('schedules.speichern') }}</button>
            <button class="btn ghost" type="button" (click)="closeAnimal()">{{ tr('control.abbrechen') }}</button>
            @if (a.id) {
              @if (confirmDelete()) {
                <button class="link danger" type="button" (click)="deleteAnimal(a.id)">{{ tr('schedules.wirklich_loeschen') }}</button>
              } @else {
                <button class="link danger" type="button" (click)="confirmDelete.set(true)">{{ tr('schedules.loeschen') }}</button>
              }
            }
          </div>
          @if (a.id && confirmDelete()) { <p class="muted small">{{ tr('st.animal_delete_hint') }}</p> }
        </form>
      }
    </ng-template>
  `,
  styles: `
    .back { margin: 0 0 12px; }
    .back a, .sec-head a, dd a { color: var(--accent); }
    .alert { padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); max-width: 980px; }
    .card { max-width: 980px; margin-bottom: 16px; }
    .card h2 { margin: 0 0 10px; font-size: 1.1rem; }
    .head { display: grid; grid-template-columns: minmax(0, 360px) 1fr; gap: 20px; border-top: 4px solid var(--kc); }
    @media (max-width: 700px) { .head { grid-template-columns: 1fr; } }
    .img { aspect-ratio: 4 / 3; border-radius: 12px; overflow: hidden; background: var(--deep); display: grid; place-items: center; }
    .img app-journal-photo { width: 100%; height: 100%; }
    .clickable { cursor: zoom-in; }
    .ph { width: 42%; height: 42%; fill: none; stroke: var(--kc); stroke-width: 1.3; stroke-linecap: round; stroke-linejoin: round; }
    .info { display: grid; gap: 6px; align-content: start; min-width: 0; }
    .kind { justify-self: start; font-size: 0.78rem; font-weight: 700; color: var(--kc); border: 1px solid var(--kc); border-radius: 999px; padding: 1px 10px; }
    .info h2 { font-size: 1.6rem; margin: 0; overflow-wrap: anywhere; }
    .big { margin: 6px 0; font-size: 1.05rem; display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
    .big b { font-family: var(--font-display); font-size: 2.4rem; line-height: 1; }
    .badge { font-size: 0.8rem; border: 1px solid var(--warn); color: var(--warn); border-radius: 999px; padding: 1px 10px; }
    dl { display: grid; grid-template-columns: auto 1fr; gap: 4px 14px; margin: 0; font-size: 0.95rem; }
    dt { color: var(--muted); }
    dd { margin: 0; }
    .notes { margin: 4px 0 0; white-space: pre-line; overflow-wrap: anywhere; }
    .actions { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 8px; }
    .editor { display: grid; gap: 12px; }
    .editor.inner { border: 1px solid var(--card-edge); border-radius: 14px; padding: 14px; margin-bottom: 12px; }
    .editor h3 { margin: 0; font-size: 1rem; }
    input, select, textarea { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 44px;
      color: var(--text); width: 100%; font: inherit; }
    select option { background: var(--deep); }
    textarea { resize: vertical; }
    label { display: grid; gap: 4px; font-size: 0.9rem; color: var(--muted); }
    .row3 { display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); }
    .check { display: flex; align-items: center; gap: 10px; color: var(--text); }
    .check input { width: 20px; height: 20px; min-height: 0; accent-color: var(--accent); }
    .seg { display: flex; flex-wrap: wrap; gap: 6px; }
    .seg button { background: transparent; border: 1px solid var(--card-edge); border-radius: 999px; padding: 6px 14px; min-height: 40px; color: var(--muted); }
    .seg button.on { background: var(--accent); border-color: var(--accent); color: var(--accent-ink); font-weight: 700; }
    .preview { margin: -4px 0 0; font-size: 0.9rem; }
    .err { margin: 0; color: var(--alarm); }
    .small { margin: 0; font-size: 0.85rem; }
    .buttons { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    .btn.ghost { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    .btn.small { min-height: 40px; padding: 6px 14px; font-size: 0.9rem; }
    .link { background: none; border: 0; padding: 6px 0; color: var(--accent); min-height: 36px; }
    .link.danger { color: var(--alarm); }
    .chart { height: 240px; }
    .sec-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 6px; }
    .sec-head h2 { margin: 0; }
    .hint { margin: 0 0 12px; font-size: 0.9rem; }
    .sub { font-size: 0.95rem; color: var(--muted); margin: 16px 0 8px; }
    .animals { display: grid; gap: 10px; }
    .animal { display: grid; grid-template-columns: 96px 1fr; gap: 12px; align-items: start; }
    .animal.gone { opacity: 0.7; }
    .aimg { aspect-ratio: 1; border-radius: 10px; overflow: hidden; background: var(--deep); display: grid; place-items: center; --kc: var(--muted); }
    .aimg app-journal-photo { width: 100%; height: 100%; }
    .ainfo { min-width: 0; display: grid; gap: 2px; justify-items: start; }
    .ainfo h3 { margin: 0; font-size: 1rem; }
    .ainfo p { margin: 0; font-size: 0.9rem; }
    .sex { color: var(--accent); margin-left: 4px; }
    .gone-t { color: var(--warn); }
    .photo-row { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
    .pv { width: 96px; aspect-ratio: 1; border-radius: 10px; overflow: hidden; background: var(--deep); display: grid; place-items: center; }
    .pv img, .pv app-journal-photo { width: 100%; height: 100%; object-fit: cover; display: block; }
    .none { font-size: 0.78rem; text-align: center; padding: 4px; }
    .pick { position: relative; display: inline-flex; align-items: center; cursor: pointer; color: var(--text); }
    .pick input { position: absolute; width: 1px; height: 1px; opacity: 0; pointer-events: none; }
    .events, .journal { list-style: none; margin: 0; padding: 0; display: grid; }
    .events li { display: grid; grid-template-columns: 6.5em 7.5em 3.5em 3.5em 1fr auto; gap: 4px 10px; align-items: baseline; padding: 8px 0;
      border-bottom: 1px solid var(--card-edge); font-size: 0.93rem; }
    .events li:last-child, .journal li:last-child { border-bottom: 0; }
    .delta { color: var(--ok, #35d0c0); text-align: right; }
    .down .delta { color: var(--alarm); }
    .rest { min-width: 0; display: flex; gap: 8px; flex-wrap: wrap; }
    .note { overflow-wrap: anywhere; white-space: pre-line; }
    .right { display: flex; gap: 12px; align-items: baseline; justify-content: end; flex-wrap: wrap; }
    .right a { color: var(--accent); }
    .by { font-size: 0.85rem; }
    @media (max-width: 640px) {
      .events li { grid-template-columns: auto auto auto 1fr; }
      .events .rest, .events .right { grid-column: 1 / -1; justify-content: start; }
    }
    .journal li { border-bottom: 1px solid var(--card-edge); }
    .journal a { display: flex; gap: 10px; align-items: baseline; padding: 10px 0; color: var(--text); text-decoration: none; flex-wrap: wrap; }
    .journal a:hover .jt { color: var(--accent); }
    .cat { font-size: 0.75rem; font-weight: 700; color: var(--cat); border: 1px solid var(--cat); border-radius: 999px; padding: 0 8px; white-space: nowrap; }
    .jt { flex: 1 1 200px; overflow-wrap: anywhere; }
    .cam { font-size: 0.85rem; }
    .none { padding: 8px 0; }
    .lightbox { position: fixed; inset: 0; z-index: 50; background: rgba(0, 0, 0, 0.92); display: grid; place-items: center; padding: 12px; }
    .lightbox .lb { --fit: contain; background: transparent; width: 100%; height: 100%; }
    .lb-close { position: fixed; top: calc(12px + env(safe-area-inset-top)); right: 12px; background: rgba(255, 255, 255, 0.12); border: 0; color: #fff;
      width: 44px; height: 44px; border-radius: 50%; font-size: 1.3rem; padding: 0; }
  `,
})
export class StockDetailPage implements OnInit {
  protected readonly tr = t;
  protected readonly kindLabel = kindLabel;
  protected readonly evLabel = eventLabel;
  protected readonly userLabel = userLabel;
  protected readonly catLabel = categoryLabel;
  protected readonly catColor = categoryColor;
  protected readonly changeKinds = CHANGE_KINDS;
  protected readonly animalKinds = ANIMAL_KINDS;
  protected readonly origins = ['dealer', 'bred', 'trade'];
  protected readonly today = dayInput(Date.now());
  private api = inject(ApiService);
  private photos = inject(PhotoCache);
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  session = inject(Session);

  g = signal<StockDetail | null>(null);
  error = signal('');
  editing = signal(false);
  change = signal<ChangeForm | null>(null);
  animalForm = signal<AnimalForm | null>(null);
  animalPending = signal<{ file: File; url: string } | null>(null);
  removeAnimalPhoto = signal(false);
  saving = signal(false);
  formError = signal('');
  undoError = signal('');
  confirmUndo = signal<number | null>(null);
  confirmDelete = signal(false);
  bigPhoto = signal<number | null>(null);

  activeAnimals = computed(() => (this.g()?.animals ?? []).filter((a) => !a.gone));
  goneAnimals = computed(() => (this.g()?.animals ?? []).filter((a) => a.gone));
  color = computed(() => KIND_COLORS[this.g()?.kind ?? 'other']);
  icon = computed(() => KIND_ICONS[this.g()?.kind ?? 'other']);
  /** Aktuelle Beckentemperatur und letzter pH-Wert für den Abgleich mit dem Steckbrief */
  tank = signal<StockTank | null>(null);
  brief = computed(() => { const g = this.g(); return !!g && hasProfile(g); });
  /** „Fische“ usw. passend zur Anzahl, ohne Zahl (die steht groß davor) */
  countWord = computed(() => { const g = this.g(); return g ? kindCount(g.kind, g.count).replace(/^[\d.,\s ]+/, '') : ''; });

  chart = computed(() => {
    const g = this.g();
    if (!g) return {};
    const c = chartColors();
    const pts: [number, number][] = g.history.map((h) => [h.t, h.count]);
    const end = g.archived ?? Date.now();
    if (pts.length) pts.push([Math.max(end, pts.at(-1)![0]), pts.at(-1)![1]]);
    const markers: JournalMarker[] = g.journal.filter((j) => j.t >= (pts[0]?.[0] ?? 0)).map((j) => ({ id: j.id, t: j.t, title: j.title, category: j.category }));
    const span = Math.max(1, end - (pts[0]?.[0] ?? end));
    return {
      animation: false,
      grid: { left: 40, right: 14, top: 14, bottom: 28 },
      tooltip: {
        trigger: 'axis', backgroundColor: c.deep, borderColor: c.edge, textStyle: { color: c.text },
        formatter: (p: any) => {
          const x = p[0].value[0];
          return `${dayFmt.format(x)}<br/><b>${p[0].value[1]}</b>${markerTooltip(markersNear(markers, x, span / 60))}`;
        },
      },
      xAxis: { type: 'time', axisLine: { lineStyle: { color: c.edge } }, axisTick: { show: false },
        axisLabel: { color: c.muted, hideOverlap: true, formatter: (v: number) => shortFmt.format(v) }, splitLine: { show: false } },
      yAxis: { type: 'value', min: 0, minInterval: 1, axisLabel: { color: c.muted }, splitLine: { lineStyle: { color: c.edge, type: 'dashed' } } },
      series: [
        { type: 'line', step: 'end', data: pts, showSymbol: false, lineStyle: { width: 2.5, color: KIND_COLORS[g.kind] },
          areaStyle: { color: KIND_COLORS[g.kind], opacity: 0.12 } },
        ...markerSeries(markers, true),
      ],
    };
  });

  constructor() {
    inject(DestroyRef).onDestroy(() => this.clearAnimalPending());
  }

  ngOnInit() {
    this.route.paramMap.subscribe((p) => this.load(Number(p.get('id'))));
    this.api.stockTank().subscribe({ next: (t) => this.tank.set(t), error: () => this.tank.set(null) });
  }

  load(id: number) {
    this.api.stockGroup(id).subscribe({
      next: (g) => { this.set(g); this.error.set(''); },
      error: (e) => { this.g.set(null); this.error.set(e.status === 404 ? tl('st.not_found') : tl('st.load_failed')); },
    });
  }

  set(g: StockDetail) { this.g.set(g); this.confirmUndo.set(null); }

  deleted() { this.router.navigate(['/tagebuch/bestand']); }

  day = (ms: number) => dayFmt.format(ms);
  isDown = (k: string) => DOWN_KINDS.includes(k as ChangeKind);
  delta = (e: StockEvent) => eventDelta(e.kind, e.amount);
  sexLabel = (s: string) => tl('st.sex_' + s);
  sexSym = (s: string) => (s === 'male' ? '♂' : s === 'female' ? '♀' : '');
  originLabel = (o: string) => tl('st.origin_' + o);
  eur = (n: number) => fmtEur(n);

  openEntry(id: number) { this.router.navigate(['/tagebuch'], { queryParams: { eintrag: id } }); }

  // ---------------------------------------------------------------- Veränderungen
  openChange() {
    this.formError.set('');
    this.change.set({ kind: 'add', day: this.today, amount: '1', animal: '', note: '', journal: true });
  }

  /** Vorschau „12 → 15“ */
  preview(c: ChangeForm): string {
    const g = this.g();
    if (!g) return '';
    const n = c.animal && this.isDown(c.kind) ? 1 : Number(c.amount.trim());
    if (!Number.isInteger(n) || n < 0) return '';
    const after = c.kind === 'count' ? n : this.isDown(c.kind) ? g.count - n : g.count + n;
    return tl('st.preview', { a: g.count, b: after });
  }

  async saveChange() {
    const g = this.g(), c = this.change();
    if (!g || !c) return;
    const t = dayMs(c.day);
    if (t === null) { this.formError.set(tl('st.need_date')); return; }
    const animal = c.animal && this.isDown(c.kind) ? Number(c.animal) : null;
    const amount = animal ? 1 : Number(c.amount.trim());
    if (!Number.isInteger(amount) || amount < (c.kind === 'count' ? 0 : 1)) { this.formError.set(tl('st.bad_amount')); return; }
    this.saving.set(true); this.formError.set('');
    try {
      this.set(await firstValueFrom(this.api.stockEvent(g.id, { kind: c.kind, t, amount, animal_id: animal, note: c.note, journal: c.journal })));
      this.change.set(null);
    } catch (e) {
      this.formError.set(errText(e, tl('schedules.speichern_fehlgeschlagen')));
    } finally {
      this.saving.set(false);
    }
  }

  undo(e: StockEvent) {
    const g = this.g();
    if (!g) return;
    this.undoError.set('');
    this.api.deleteStockEvent(g.id, e.id).subscribe({
      next: (d) => this.set(d),
      error: (err) => { this.confirmUndo.set(null); this.undoError.set(errText(err, tl('schedules.loeschen_fehlgeschlagen'))); },
    });
  }

  // ---------------------------------------------------------------- Einzeltiere
  newAnimal() {
    this.resetAnimal();
    const g = this.g();
    const full = !!g && g.animals_active >= g.count;
    this.animalForm.set({ name: '', introduced: '', sex: 'unknown', origin: '', price: '', notes: '', added: full, journal: true, photo: null });
  }

  editAnimal(a: StockAnimal) {
    this.resetAnimal();
    this.animalForm.set({ id: a.id, name: a.name, introduced: dayInput(a.introduced), sex: a.sex, origin: a.origin ?? '',
      price: a.price === null ? '' : String(a.price).replace('.', ','), notes: a.notes, added: false, journal: false, photo: a.photo });
  }

  closeAnimal() { this.resetAnimal(); this.animalForm.set(null); }

  private resetAnimal() { this.formError.set(''); this.confirmDelete.set(false); this.removeAnimalPhoto.set(false); this.clearAnimalPending(); }

  private clearAnimalPending() {
    const p = this.animalPending();
    if (p) URL.revokeObjectURL(p.url);
    this.animalPending.set(null);
  }

  pickAnimal(ev: Event) {
    const input = ev.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    this.clearAnimalPending();
    this.animalPending.set({ file, url: URL.createObjectURL(file) });
    this.removeAnimalPhoto.set(false);
  }

  dropAnimalPhoto(a: AnimalForm) {
    if (this.animalPending()) { this.clearAnimalPending(); return; }
    this.animalForm.set({ ...a, photo: null });
    this.removeAnimalPhoto.set(true);
  }

  async saveAnimal() {
    const g = this.g(), a = this.animalForm();
    if (!g || !a) return;
    const name = a.name.trim();
    if (!name) { this.formError.set(tl('st.need_name')); return; }
    const price = a.price.trim() ? parseNum(a.price) : null;
    if (a.price.trim() && (price === null || price < 0)) { this.formError.set(tl('st.bad_price')); return; }
    const body: StockAnimalDraft = { name, introduced: dayMs(a.introduced), sex: a.sex, origin: a.origin, price, notes: a.notes };
    if (!a.id) { body.added = a.added; body.journal = a.journal; }
    this.saving.set(true); this.formError.set('');
    try {
      let d = await firstValueFrom(a.id ? this.api.updateAnimal(g.id, a.id, body) : this.api.createAnimal(g.id, body));
      const id = a.id ?? Math.max(...d.animals.map((x) => x.id));
      const p = this.animalPending();
      const old = d.animals.find((x) => x.id === id)?.photo ?? null;
      if (p) d = await firstValueFrom(this.api.stockPhoto(g.id, id, p.file));
      else if (this.removeAnimalPhoto() && old) d = await firstValueFrom(this.api.stockPhoto(g.id, id, null));
      if (old && (p || this.removeAnimalPhoto())) this.photos.forget(old, 'stock');
      this.set(d);
      this.closeAnimal();
    } catch (e) {
      this.formError.set(errText(e, tl('schedules.speichern_fehlgeschlagen')));
    } finally {
      this.saving.set(false);
    }
  }

  deleteAnimal(id: number) {
    const g = this.g();
    if (!g) return;
    this.api.deleteAnimal(g.id, id).subscribe({
      next: (d) => { this.set(d); this.closeAnimal(); },
      error: (e) => this.formError.set(errText(e, tl('schedules.loeschen_fehlgeschlagen'))),
    });
  }
}
