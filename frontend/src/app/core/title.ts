import { Injectable, effect, inject } from '@angular/core';
import { Title } from '@angular/platform-browser';
import { RouterStateSnapshot, TitleStrategy } from '@angular/router';
import { lang, t } from './i18n';

/** Seitentitel aus Übersetzungsschlüsseln; folgt der Sprache. */
@Injectable({ providedIn: 'root' })
export class AppTitleStrategy extends TitleStrategy {
  private readonly doc = inject(Title);
  private key: string | undefined;

  constructor() {
    super();
    effect(() => { lang(); this.apply(); });
  }

  override updateTitle(snapshot: RouterStateSnapshot): void {
    this.key = this.buildTitle(snapshot);
    this.apply();
  }

  private apply(): void {
    this.doc.setTitle(this.key ? `${t(this.key)} · Aquarium` : 'Aquarium');
  }
}
