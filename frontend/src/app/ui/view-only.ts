import { Component, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { t } from '../core/i18n';
import { Session } from '../core/session';

/**
 * Hinweis an Stelle ausgeblendeter Knöpfe (Fütterung, Wasserwechsel, Urlaub, Pumpe …), wenn die Sitzung nichts
 * ändern darf. Ohne ihn verschwinden die Knöpfe kommentarlos – auf einem Tablet, das gerade nur als Gast angemeldet
 * ist, sieht das wie ein Fehler aus. Gäste bekommen den Weg zur Anmeldung, Viewer den Grund. Darf die Sitzung
 * schalten, erscheint nichts.
 */
@Component({
  selector: 'app-view-only',
  imports: [RouterLink],
  template: `
    @if (!session.canEdit()) {
      @if (session.user()) {
        <p class="muted small">{{ tr('auth.nur_ansehen') }}</p>
      } @else {
        <p class="muted small">{{ tr('auth.nur_ansehen_gast') }} <a routerLink="/login">{{ tr('login.anmelden') }}</a></p>
      }
    }
  `,
  styles: `
    :host { display: block; }
    p { margin: 8px 0 0; font-size: 0.85rem; }
    a { color: var(--accent); }
  `,
})
export class ViewOnly {
  protected readonly tr = t;
  session = inject(Session);
}
