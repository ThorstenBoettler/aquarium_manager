import { tl } from './i18n';

/** Benutzername für Protokolle; gelöschte Konten mit Zusatz „gelöscht“. Leer, wenn kein Benutzer gespeichert ist. */
export function userLabel(user: string | null | undefined, deleted?: boolean): string {
  if (!user) return '';
  return deleted ? tl('auth.name_geloescht', { u: user }) : user;
}
