#!/usr/bin/env bash
# Komplette Installation bzw. Update in einem Schritt: Frontend bauen, Backend installieren, Dienst (neu) starten.
#   cd ~/aquarium_manager && git pull && sudo bash deploy/deploy.sh
#
# Das Frontend wird als der Benutzer gebaut, dem der Projektordner gehört (nach git clone/pull also der
# Aufrufer von sudo), damit im Ordner keine Dateien von root entstehen. Fehlt ein passendes Node.js, lädt das
# Skript es nach /opt/aquarium/node (nur für den Build). Danach übernimmt deploy/install.sh (Pakete, Dienst, Secret Key, Sicherung der Datenbank).
#
# Optionen:
#   --build        Frontend immer neu bauen
#   --skip-build   Frontend nicht bauen (vorhandenen Build verwenden, z. B. aus dem Release-Zip)
set -euo pipefail

BUILD=auto
for arg in "$@"; do
  case "$arg" in
    --build) BUILD=always ;;
    --skip-build) BUILD=never ;;
    -h|--help) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unbekannte Option: $arg (siehe --help)"; exit 1 ;;
  esac
done

[ "$(id -u)" -eq 0 ] || { echo "Bitte mit sudo bzw. als root ausführen: sudo bash deploy/deploy.sh"; exit 1; }
SRC="$(cd "$(dirname "$0")/.." && pwd)"
FE="$SRC/frontend"
NODE_DIR=/opt/aquarium/node
command -v python3 >/dev/null || { apt-get update -qq; apt-get install -y -qq python3 >/dev/null; }
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$SRC/backend/app/__init__.py")"
echo "==> Aquarien Manager $VERSION aus $SRC"

# ------------------------------------------------------------------ Frontend
# Wer baut? Der Eigentümer des Projektordners (liegt er bei root, baut root).
BUILD_USER="$(stat -c %U "$SRC")"
BUILD_HOME="$(getent passwd "$BUILD_USER" | cut -d: -f6)"
[ -n "$BUILD_HOME" ] || { echo "Benutzer $BUILD_USER nicht gefunden."; exit 1; }

# git im Projektordner (gehört er nicht root, braucht git dafür safe.directory)
git_src() { git -c safe.directory="$SRC" -C "$SRC" "$@"; }
git_ok() { command -v git >/dev/null && git_src rev-parse --is-inside-work-tree >/dev/null 2>&1; }

build_outdated() {
  [ -f "$FE/dist/aquarium/browser/index.html" ] || return 0
  [ -n "$(find "$FE/src" "$FE/public" "$FE/package.json" "$FE/package-lock.json" -type f \
          -newer "$FE/dist/aquarium/browser/index.html" 2>/dev/null | head -n 1)" ]
}

if [ "$BUILD" = auto ]; then
  if [ ! -f "$FE/package.json" ]; then
    BUILD=never   # Paket ohne Frontend-Quellen
  elif build_outdated; then
    BUILD=always
  else
    echo "==> Frontend-Build ist aktuell, kein Neubau nötig (erzwingen mit --build)."
    BUILD=never
  fi
fi

# Prüft eine Node-Version gegen engines.node der Angular CLI (Formen wie "^22.22.3 || ^24.15.0 || >=26.0.0").
NODE_RANGE="$(python3 - "$FE/package-lock.json" <<'PY' 2>/dev/null || true
import json, sys
pkgs = json.load(open(sys.argv[1], encoding="utf-8")).get("packages", {})
print(pkgs.get("node_modules/@angular/cli", {}).get("engines", {}).get("node", ""))
PY
)"
NODE_RANGE="${NODE_RANGE:->=22.12.0}"

node_ok() {  # $1 = node-Binary
  local v; v="$("$1" -v 2>/dev/null)" || return 1
  python3 - "${v#v}" "$NODE_RANGE" <<'PY'
import re, sys
ver = tuple(int(x) for x in re.findall(r"\d+", sys.argv[1])[:3])
def ok(part):
    part = part.strip()
    op = re.match(r"(\^|>=)?", part).group(1) or "="
    want = tuple(int(x) for x in re.findall(r"\d+", part)[:3])
    want += (0,) * (3 - len(want))
    if op == "^":
        return ver[0] == want[0] and ver >= want
    if op == ">=":
        return ver >= want
    return ver == want
sys.exit(0 if any(ok(p) for p in sys.argv[2].split("||")) else 1)
PY
}

install_node() {
  local arch major url sums file
  case "$(uname -m)" in
    x86_64) arch=x64 ;; aarch64|arm64) arch=arm64 ;;
    *) echo "Kein Node.js-Download für $(uname -m) – bitte Node.js ($NODE_RANGE) selbst installieren."; exit 1 ;;
  esac
  major="$(grep -oE '[0-9]+' <<<"$NODE_RANGE" | head -n 1)"
  url="https://nodejs.org/dist/latest-v${major}.x"
  echo "==> Lade Node.js $major (nur für den Frontend-Build) nach $NODE_DIR ..."
  apt-get install -y -qq curl xz-utils ca-certificates >/dev/null
  sums="$(curl -fsSL "$url/SHASUMS256.txt")"
  file="$(grep -oE "node-v[0-9.]+-linux-${arch}\.tar\.xz" <<<"$sums" | head -n 1)"
  [ -n "$file" ] || { echo "Node.js-Paket für linux-$arch nicht gefunden."; exit 1; }
  local tmp; tmp="$(mktemp -d)"
  curl -fsSL -o "$tmp/$file" "$url/$file"
  (cd "$tmp" && grep " $file\$" <<<"$sums" | sha256sum -c --quiet -) || { echo "Prüfsumme falsch, Abbruch."; exit 1; }
  rm -rf "$NODE_DIR"; mkdir -p "$NODE_DIR"
  tar -xJf "$tmp/$file" -C "$NODE_DIR" --strip-components=1 --no-same-owner
  rm -rf "$tmp"
  echo "    $("$NODE_DIR/bin/node" -v) installiert."
}

if [ "$BUILD" = always ]; then
  # Node.js wählen: zuerst das System-Node, dann das von diesem Skript geladene, sonst laden
  NODE_BIN=""
  for candidate in "$(command -v node || true)" "$NODE_DIR/bin/node"; do
    if [ -n "$candidate" ] && [ -x "$candidate" ] && node_ok "$candidate"; then NODE_BIN="$candidate"; break; fi
  done
  if [ -z "$NODE_BIN" ]; then
    [ -n "$(command -v node || true)" ] && echo "==> Vorhandenes Node.js $(node -v) passt nicht (benötigt: $NODE_RANGE)."
    apt-get update -qq
    install_node
    NODE_BIN="$NODE_DIR/bin/node"
    node_ok "$NODE_BIN" || { echo "Geladenes Node.js passt nicht zu $NODE_RANGE, Abbruch."; exit 1; }
  fi

  # Build-Ausgaben, die noch root gehören (z. B. von einem früheren Build mit sudo), dem Build-Benutzer geben
  for d in "$FE/node_modules" "$FE/dist" "$FE/.angular"; do
    if [ -e "$d" ] && [ -n "$(find "$d" ! -user "$BUILD_USER" -print -quit)" ]; then
      echo "==> Gebe $d an $BUILD_USER zurück."
      chown -R "$BUILD_USER:" "$d"
    fi
  done

  # Der Build darf versionierte Dateien nicht verändern, sonst scheitert das nächste „git pull“
  # (in 2.21.0 passiert: frontend/package.json war nach dem Build geändert). Saubere Dateien merken ...
  CLEAN=()
  if git_ok; then
    for f in frontend/package.json frontend/package-lock.json; do
      git_src diff --quiet -- "$f" 2>/dev/null && CLEAN+=("$f")
    done
  fi

  echo "==> Baue Frontend als $BUILD_USER mit Node.js $("$NODE_BIN" -v) ..."
  runuser -u "$BUILD_USER" -- env HOME="$BUILD_HOME" USER="$BUILD_USER" LOGNAME="$BUILD_USER" \
    PATH="$(dirname "$NODE_BIN"):/usr/local/bin:/usr/bin:/bin" NG_CLI_ANALYTICS=false \
    COREPACK_ENABLE_AUTO_PIN=0 NPM_CONFIG_UPDATE_NOTIFIER=false \
    bash "$SRC/scripts/build_frontend.sh"

  # ... und vom Build geänderte wieder auf den Stand aus Git setzen (die Änderung wird zur Fehlersuche angezeigt)
  RESTORED=0
  for f in "${CLEAN[@]}"; do
    if ! git_src diff --quiet -- "$f" 2>/dev/null; then
      echo "==> Der Build hat $f verändert, setze die Datei auf den Stand aus Git zurück:"
      git_src --no-pager diff --stat -- "$f" || true
      git_src --no-pager diff -U0 -- "$f" | head -n 20 || true
      runuser -u "$BUILD_USER" -- git -c safe.directory="$SRC" -C "$SRC" checkout -- "$f" 2>/dev/null \
        || git_src checkout -- "$f"
      RESTORED=1
    fi
  done
  # Zurückgesetzte Datei ist jetzt jünger als der Build: Build-Zeitstempel nachziehen, sonst gälte er als veraltet
  if [ "$RESTORED" = 1 ]; then touch "$FE/dist/aquarium/browser/index.html"; fi
fi

# ------------------------------------------------------------------- Backend
WAS_INSTALLED=0
[ -f /etc/aquarium/config.yaml ] && WAS_INSTALLED=1
echo "==> Installiere Backend ..."
bash "$SRC/deploy/install.sh"

# --------------------------------------------------------------------- Dienst
# install.sh startet einen laufenden Dienst schon neu. Bei einem Update mit gestopptem Dienst hier starten;
# bei der Erstinstallation erst, wenn config.yaml und aquarium.env ausgefüllt sind (siehe Hinweise oben).
if [ "$WAS_INSTALLED" = 1 ] && ! systemctl is-active --quiet aquarium; then
  systemctl start aquarium && echo "Dienst gestartet."
fi

if systemctl is-active --quiet aquarium; then
  echo -n "==> Warte auf die App "
  for _ in $(seq 1 30); do
    if python3 -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8081/api/health", timeout=2)' 2>/dev/null; then
      echo; echo "==> Fertig: Aquarien Manager $VERSION läuft unter http://$(hostname -I 2>/dev/null | awk '{print $1}'):8081"
      exit 0
    fi
    echo -n "."; sleep 2
  done
  echo; echo "Die App antwortet noch nicht. Log ansehen: journalctl -u aquarium -n 50"; exit 1
fi
echo "==> Fertig. Der Dienst läuft noch nicht – nach dem Ausfüllen der Konfiguration: systemctl restart aquarium"
