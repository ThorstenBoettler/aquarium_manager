import { Routes } from '@angular/router';
import { accountGuard, authGuard, featureGuard } from './core/session';

export const routes: Routes = [
  { path: 'login', loadComponent: () => import('./pages/login').then((m) => m.Login), title: 'title.login' },
  { path: 'passwort', canActivate: [accountGuard], loadComponent: () => import('./pages/password').then((m) => m.PasswordPage), title: 'title.password' },
  {
    path: '',
    canActivate: [authGuard],
    loadComponent: () => import('./pages/shell').then((m) => m.Shell),
    children: [
      { path: '', pathMatch: 'full', loadComponent: () => import('./pages/dashboard').then((m) => m.Dashboard), title: 'title.overview' },
      { path: 'verlauf', loadComponent: () => import('./pages/history').then((m) => m.HistoryPage), title: 'title.history' },
      { path: 'steuerung', loadComponent: () => import('./pages/control').then((m) => m.Control), title: 'title.control' },
      { path: 'szenen', canActivate: [featureGuard('scenes')], loadComponent: () => import('./pages/scenes').then((m) => m.ScenesPage), title: 'title.scenes' },
      { path: 'zeitplaene', loadComponent: () => import('./pages/schedules').then((m) => m.SchedulesPage), title: 'title.schedules' },
      { path: 'vorrat', canActivate: [featureGuard('supplies')], loadComponent: () => import('./pages/supplies').then((m) => m.SuppliesPage), title: 'title.supplies' },
      {
        path: 'tagebuch',
        loadComponent: () => import('./pages/journal-shell').then((m) => m.JournalShell),
        children: [
          { path: '', canActivate: [featureGuard('journal', { feature: 'stock', url: '/tagebuch/bestand' })], loadComponent: () => import('./pages/journal').then((m) => m.JournalPage), title: 'title.journal' },
          { path: 'bestand', canActivate: [featureGuard('stock')], loadComponent: () => import('./pages/stock').then((m) => m.StockPage), title: 'title.stock' },
          { path: 'bestand/:id', canActivate: [featureGuard('stock')], loadComponent: () => import('./pages/stock-detail').then((m) => m.StockDetailPage), title: 'title.stock' },
        ],
      },
      { path: 'wartung', canActivate: [featureGuard('maintenance')], loadComponent: () => import('./pages/maintenance').then((m) => m.MaintenancePage), title: 'title.maintenance' },
      { path: 'einstellungen', loadComponent: () => import('./pages/settings').then((m) => m.SettingsPage), title: 'title.settings' },
      {
        path: 'strom',
        loadComponent: () => import('./pages/power-shell').then((m) => m.PowerShell),
        children: [
          { path: '', loadComponent: () => import('./pages/power').then((m) => m.PowerPage), title: 'title.power' },
          { path: 'kosten', loadComponent: () => import('./pages/costs').then((m) => m.CostsPage), title: 'title.costs' },
        ],
      },
      { path: 'urlaub/:id', canActivate: [featureGuard('vacation')], loadComponent: () => import('./pages/vacation-summary').then((m) => m.VacationSummaryPage), title: 'title.vacation' },
      { path: 'protokoll', loadComponent: () => import('./pages/log').then((m) => m.LogPage), title: 'title.log' },
      {
        path: 'wasser',
        loadComponent: () => import('./pages/water').then((m) => m.WaterPage),
        children: [
          { path: '', loadComponent: () => import('./pages/water-values').then((m) => m.WaterValues), title: 'title.water_values' },
          { path: 'wechsel', loadComponent: () => import('./pages/water-changes').then((m) => m.WaterChangesPage), title: 'title.water_changes' },
          { path: 'parameter', loadComponent: () => import('./pages/water-params').then((m) => m.WaterParams), title: 'title.params' },
        ],
      },
    ],
  },
  { path: '**', redirectTo: '' },
];
