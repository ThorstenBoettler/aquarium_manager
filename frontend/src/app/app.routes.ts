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
      { path: 'einstellungen', loadComponent: () => import('./pages/settings').then((m) => m.SettingsPage), title: 'Einstellungen' },
      {
        path: 'strom',
        loadComponent: () => import('./pages/power-shell').then((m) => m.PowerShell),
        children: [
          { path: '', loadComponent: () => import('./pages/power').then((m) => m.PowerPage), title: 'Verbrauch' },
          { path: 'kosten', loadComponent: () => import('./pages/costs').then((m) => m.CostsPage), title: 'Gesamtkosten' },
        ],
      },
      { path: 'protokoll', loadComponent: () => import('./pages/log').then((m) => m.LogPage), title: 'Schaltprotokoll' },
      {
        path: 'wasser',
        loadComponent: () => import('./pages/water').then((m) => m.WaterPage),
        children: [
          { path: '', loadComponent: () => import('./pages/water-values').then((m) => m.WaterValues), title: 'Wasserwerte' },
          { path: 'wechsel', loadComponent: () => import('./pages/water-changes').then((m) => m.WaterChangesPage), title: 'Wasserwechsel' },
          { path: 'parameter', loadComponent: () => import('./pages/water-params').then((m) => m.WaterParams), title: 'Parameter' },
        ],
      },
    ],
  },
  { path: '**', redirectTo: '' },
];
