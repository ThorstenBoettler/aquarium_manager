// Version der Oberfläche, beim Build aus package.json übernommen (nur das Feld "version" landet im Bundle).
import { version } from '../../../package.json';

export const APP_VERSION: string = version;
