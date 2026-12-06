import { Component, effect } from '@angular/core';
import { RouterOutlet } from '@angular/router';
import { lang } from './core/i18n';

@Component({
  selector: 'app-root',
  imports: [RouterOutlet],
  template: '<router-outlet />',
})
export class App {
  constructor() {
    effect(() => { document.documentElement.lang = lang(); });
  }
}
