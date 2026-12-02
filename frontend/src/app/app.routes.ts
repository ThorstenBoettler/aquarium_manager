import { Routes } from '@angular/router';
import { authGuard } from './core/session';

export const routes: Routes = [
  { path: 'login', loadComponent: () => import('./pages/login').then((m) => m.Login), title: 'Anmelden' },
  {
    path: '',
    canActivate: [authGuard],
    loadComponent: () => import('./pages/shell').then((m) => m.Shell),
    children: [
      { path: '', pathMatch: 'full', loadComponent: () => import('./pages/dashboard').then((m) => m.Dashboard), title: 'Übersicht' },
      { path: 'verlauf', loadComponent: () => import('./pages/history').then((m) => m.HistoryPage), title: 'Temperaturverlauf' },
      { path: 'steuerung', loadComponent: () => import('./pages/control').then((m) => m.Control), title: 'Steuerung' },
      { path: 'zeitplaene', loadComponent: () => import('./pages/schedules').then((m) => m.SchedulesPage), title: 'Zeitpläne' },
      { path: 'strom', loadComponent: () => import('./pages/power').then((m) => m.PowerPage), title: 'Strom' },
      { path: 'protokoll', loadComponent: () => import('./pages/log').then((m) => m.LogPage), title: 'Schaltprotokoll' },
      {
        path: 'wasser',
        loadComponent: () => import('./pages/soon').then((m) => m.Soon),
        title: 'Wasser',
        data: { heading: 'Wasserwerte', text: 'Messwerte, Wasserwechsel und Erinnerungen folgen in Phase 6 und 7.' },
      },
    ],
  },
  { path: '**', redirectTo: '' },
];
