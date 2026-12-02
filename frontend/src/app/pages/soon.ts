import { Component, input } from '@angular/core';

@Component({
  selector: 'app-soon',
  template: `
    <h1>{{ heading() }}</h1>
    <p class="card muted">{{ text() }}</p>
  `,
  styles: `
    h1 { font-size: 1.9rem; margin-bottom: 18px; }
    p { max-width: 52ch; }
  `,
})
export class Soon {
  heading = input('');
  text = input('');
}
