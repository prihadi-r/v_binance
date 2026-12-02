#!/usr/bin/env bash
# Pasang modul v_binance ke Odoo 18 di mesin ini.
#
#   ./install_v_binance.sh <nama_database> [--upgrade]
#
# Skrip ini butuh sudo untuk membaca /etc/odoo18.conf dan menulis ke addons_path.
# Semua langkah dicetak sebelum dijalankan (mode --dry-run untuk melihat saja).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="${HERE}/v_binance"
MODULE="v_binance"
DRY=0
UPGRADE=0
DB=""

for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY=1 ;;
        --upgrade) UPGRADE=1 ;;
        -h|--help) sed -n '2,6p' "$0"; exit 0 ;;
        *) DB="$arg" ;;
    esac
done

if [[ ! -f "${SRC}/__manifest__.py" ]]; then
    echo "ERROR: ${SRC}/__manifest__.py tidak ditemukan." >&2
    exit 1
fi
if [[ -z "${DB}" ]]; then
    echo "ERROR: nama database wajib. Contoh: $0 odoo18" >&2
    exit 1
fi

# --- 1. deteksi service, user, binary, config --------------------------------
detect() {
    for svc in odoo18 odoo odoo-server-18.0; do
        if systemctl list-unit-files "${svc}.service" >/dev/null 2>&1 \
           && systemctl cat "${svc}.service" >/dev/null 2>&1; then
            SERVICE="${svc}"
            break
        fi
    done
    : "${SERVICE:?service Odoo tidak ditemukan}"
    UNIT="$(systemctl cat "${SERVICE}" 2>/dev/null || true)"
    BIN="$(grep -m1 '^ExecStart=' <<<"${UNIT}" | sed -e 's/^ExecStart=//' -e 's/ .*//')"
    RUNUSER="$(grep -m1 '^User=' <<<"${UNIT}" | cut -d= -f2)"
    CONF="$(grep -oE '\-c[[:space:]]+[^[:space:]]+' <<<"${UNIT}" | awk '{print $2}' | head -1)"
    : "${BIN:?ExecStart tidak terbaca}"
    : "${RUNUSER:=root}"
    : "${CONF:=/etc/odoo18.conf}"
    echo "service  : ${SERVICE}"
    echo "binary   : ${BIN}"
    echo "user     : ${RUNUSER}"
    echo "config   : ${CONF}"
}

echo "== 1/5 deteksi instalasi Odoo"
detect

echo
echo "== 2/5 baca addons_path (butuh sudo, hanya baca)"
ADDONS_PATH="$(sudo grep -E '^[[:space:]]*addons_path' "${CONF}" | head -1 | cut -d= -f2- | tr -d ' ')"
if [[ -z "${ADDONS_PATH}" ]]; then
    echo "ERROR: addons_path tidak ditemukan di ${CONF}." >&2
    exit 1
fi
echo "addons_path: ${ADDONS_PATH}"

# prioritas: direktori yang bisa ditulis user sekarang, lalu yang bukan core
TARGET=""
IFS=',' read -ra PATHS <<<"${ADDONS_PATH}"
for p in "${PATHS[@]}"; do
    [[ -d "${p}" ]] || continue
    if [[ -w "${p}" ]]; then TARGET="${p}"; break; fi
done
if [[ -z "${TARGET}" ]]; then
    for p in "${PATHS[@]}"; do
        [[ -d "${p}" ]] || continue
        [[ "${p}" == *"/usr/lib/"* || "${p}" == *"/odoo/addons" ]] && continue
        TARGET="${p}"; break
    done
fi
: "${TARGET:?tidak ada direktori addons yang cocok}"
echo "tujuan   : ${TARGET}/${MODULE}"
echo "sumber   : ${SRC}"

run() {
    if [[ "${DRY}" -eq 1 ]]; then
        echo "  [dry-run] $*"
    else
        echo "  + $*"
        "$@"
    fi
}

echo
echo "== 3/5 salin modul"
run sudo rm -rf "${TARGET:?}/${MODULE}"
run sudo cp -r "${SRC}" "${TARGET}/${MODULE}"
run sudo chown -R "${RUNUSER}:${RUNUSER}" "${TARGET}/${MODULE}"
run sudo find "${TARGET}/${MODULE}" -type d -exec chmod 755 {} \;
run sudo find "${TARGET}/${MODULE}" -type f -exec chmod 644 {} \;
run sudo rm -rf "${TARGET}/${MODULE}/__pycache__"

echo
if [[ "${UPGRADE}" -eq 1 ]]; then
    echo "== 4/5 upgrade modul"
else
    echo "== 4/5 pasang modul"
fi
ACTION="-i"
[[ "${UPGRADE}" -eq 1 ]] && ACTION="-u"
run sudo systemctl stop "${SERVICE}"
run sudo -u "${RUNUSER}" "${BIN}" -c "${CONF}" -d "${DB}" "${ACTION}" "${MODULE}" --stop-after-init
run sudo systemctl start "${SERVICE}"

echo
echo "== 5/5 selesai"
cat <<EOF

Modul ${MODULE} ${ACTION} ${DB}.

Langkah berikutnya di UI Odoo:
  1. Muat ulang halaman, buka app "Binance".
  2. Konfigurasi ▸ Timeframe — periksa ambang 6H/1D/1W/1M.
  3. Klik "Backfill" pada salah satu timeframe (mis. 30 candle) agar grafik terisi.
  4. Cron berjalan tiap menit dan otomatis memindai candle yang baru close.

Catatan: setiap kali kode model berubah, jalankan skrip ini dengan --upgrade
lalu restart service, karena registry yang berjalan tidak memuat field baru
tanpa restart.
EOF
