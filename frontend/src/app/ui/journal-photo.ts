import { Component, effect, inject, input, signal } from '@angular/core';
import { PhotoCache, PhotoSource } from '../core/journal';

/** Foto aus dem Tagebuch oder Bestand (lädt mit Anmeldung, siehe PhotoCache). */
@Component({
  selector: 'app-journal-photo',
  template: `
    @if (src(); as s) { <img [src]="s" [alt]="alt()" [attr.width]="w()" [attr.height]="h()" decoding="async" /> }
    @else if (failed()) { <span class="ph" aria-hidden="true">!</span> }
    @else { <span class="ph" aria-hidden="true"></span> }
  `,
  styles: `
    :host { display: block; overflow: hidden; background: var(--deep); }
    img { display: block; width: 100%; height: 100%; object-fit: var(--fit, cover); }
    .ph { display: grid; place-items: center; width: 100%; height: 100%; color: var(--muted); }
  `,
})
export class JournalPhotoView {
  private cache = inject(PhotoCache);
  photoId = input.required<number>();
  thumb = input(true);
  source = input<PhotoSource>('journal');
  alt = input('');
  w = input<number | null>(null);
  h = input<number | null>(null);
  src = signal<string | null>(null);
  failed = signal(false);

  constructor() {
    effect(() => {
      const id = this.photoId(), thumb = this.thumb(), source = this.source();
      this.src.set(null); this.failed.set(false);
      this.cache.url(id, thumb, source).then((u) => { if (this.photoId() === id) this.src.set(u); }).catch(() => this.failed.set(true));
    });
  }
}
