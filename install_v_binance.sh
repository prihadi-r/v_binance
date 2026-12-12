#!/usr/bin/env bash
# Pasang modul v_binance ke Odoo 18 di mesin ini.
#
#   ./install_v_binance.sh <nama_database> [--upgrade]
#
# Tanpa --upgrade: pasang bila belum ada, perbarui bila sudah ada.
# Dengan --upgrade: hanya perbarui (modul harus sudah terpasang).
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
    local exec_line
    exec_line="$(grep -m1 '^ExecStart=' <<<"${UNIT}" | cut -d= -f2- || true)"
    : "${exec_line:?ExecStart tidak terbaca}"

    # ExecStart bisa berbentuk "odoo-bin -c ..." atau "python odoo-bin -c ...".
    # Ambil semua kata sebelum opsi pertama; itulah perintah Odoo yang utuh.
    read -ra EXEC_WORDS <<<"${exec_line}"
    ODOO_CMD=()
    for word in "${EXEC_WORDS[@]}"; do
        [[ "${word}" == -* ]] && break
        ODOO_CMD+=("${word}")
    done
    ((${#ODOO_CMD[@]})) || { echo "ERROR: ExecStart kosong." >&2; exit 1; }

    RUNUSER="$(grep -m1 '^User=' <<<"${UNIT}" | cut -d= -f2)"
    CONF=""
    if [[ "${exec_line}" =~ --config=([^[:space:]]+) ]]; then
        CONF="${BASH_REMATCH[1]}"
    elif [[ "${exec_line}" =~ (^|[[:space:]])-c[[:space:]]+([^[:space:]]+) ]]; then
        CONF="${BASH_REMATCH[2]}"
    fi
    : "${RUNUSER:=root}"
    : "${CONF:=/etc/odoo18.conf}"
    echo "service  : ${SERVICE}"
    echo "command  : ${ODOO_CMD[*]}"
    echo "user     : ${RUNUSER}"
    echo "config   : ${CONF}"
}

echo "== 1/5 deteksi instalasi Odoo"
detect

echo
echo "== 2/5 baca addons_path dan serie server (butuh sudo, hanya baca)"
ADDONS_PATH="$(sudo grep -E '^[[:space:]]*addons_path' "${CONF}" | head -1 | cut -d= -f2- | tr -d ' ')"
if [[ -z "${ADDONS_PATH}" ]]; then
    echo "ERROR: addons_path tidak ditemukan di ${CONF}." >&2
    exit 1
fi
echo "addons_path: ${ADDONS_PATH}"

SERIE="$(sudo -u "${RUNUSER}" "${ODOO_CMD[@]}" --version 2>/dev/null \
    | sed -n -e 's/.*Odoo Server \([0-9][0-9]*\.[0-9][0-9]*\).*/\1/p' \
             -e 's/^\([0-9][0-9]*\.[0-9][0-9]*\).*/\1/p' | head -1)"
if [[ -z "${SERIE}" ]]; then
    echo "ERROR: tidak bisa membaca serie Odoo dari: ${ODOO_CMD[*]} --version" >&2
    exit 1
fi
echo "serie Odoo: ${SERIE}"

# prioritas: direktori yang bisa ditulis user sekarang, lalu path non-core.
# Jangan memakai -d/-w sebagai user biasa: /opt/odoo18 biasanya hanya bisa
# ditembus lewat sudo, sehingga pengecekan dilakukan setelah target dipilih.
TARGET=""
IFS=',' read -ra PATHS <<<"${ADDONS_PATH}"
for p in "${PATHS[@]}"; do
    [[ -z "${p}" ]] && continue
    if [[ -w "${p}" ]]; then TARGET="${p}"; break; fi
done
if [[ -z "${TARGET}" ]]; then
    for p in "${PATHS[@]}"; do
        [[ -z "${p}" ]] && continue
        [[ "${p}" == *"/usr/lib/"* || "${p}" == */odoo/addons ]] && continue
        TARGET="${p}"; break
    done
fi
: "${TARGET:?tidak ada direktori addons yang cocok}"
if ! sudo test -d "${TARGET}"; then
    echo "direktori ${TARGET} belum ada; dibuat dengan sudo"
    sudo mkdir -p "${TARGET}"
fi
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

# Jangan tinggalkan service mati bila pemasangan gagal di tengah jalan.
SERVICE_STOPPED=0
restore_service() {
    if [[ "${DRY}" -eq 0 && "${SERVICE_STOPPED}" -eq 1 ]]; then
        echo "-> gagal: menyalakan kembali ${SERVICE}" >&2
        sudo systemctl start "${SERVICE}" || true
    fi
}
trap restore_service EXIT

echo
echo "== 3/5 salin modul"

# Validasi versi SUMBER lebih dulu. Kalau manifest sumber tidak bisa dipakai,
# jangan hapus modul lama: service yang sedang jalan masih memakainya.
MANIFEST="${TARGET}/${MODULE}/__manifest__.py"
ORIG_VER=""
NEW_VER=""
if [[ "${DRY}" -eq 0 ]]; then
    SRC_MANIFEST="${SRC}/__manifest__.py"
    ORIG_VER="$(sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "${SRC_MANIFEST}" | head -1)"
    if [[ -z "${ORIG_VER}" ]]; then
        echo "ERROR: kunci \"version\" tidak ditemukan di ${SRC_MANIFEST}." >&2
        exit 1
    fi
    IFS='.' read -ra VER_PARTS <<<"${ORIG_VER}"
    APP_VER="$(IFS=.; echo "${VER_PARTS[*]:2}")"
    if [[ ! "${APP_VER}" =~ ^[0-9]+\.[0-9]+(\.[0-9]+)?$ ]]; then
        echo "ERROR: versi manifest '${ORIG_VER}' tidak bisa dipakai di Odoo ${SERIE}." >&2
        echo "       Pakai format: ${SERIE}.<x.y> atau ${SERIE}.<x.y.z>, mis. ${SERIE}.10.0.0." >&2
        exit 1
    fi
    NEW_VER="${SERIE}.${APP_VER}"
    if [[ "${NEW_VER}" != "${ORIG_VER}" ]]; then
        echo "  versi ${ORIG_VER} -> ${NEW_VER} (serie ${SERIE})"
    else
        echo "  versi ${ORIG_VER} (cocok dengan serie ${SERIE})"
    fi
else
    echo "  [dry-run] validasi versi lalu salin ke ${TARGET}/${MODULE}"
fi

run sudo rm -rf "${TARGET:?}/${MODULE}"
run sudo cp -r "${SRC}" "${TARGET}/${MODULE}"

if [[ "${DRY}" -eq 0 ]]; then
    # /opt/odoo18 hanya bisa ditembus sudo, jadi baca/tulis manifest target
    # juga harus lewat sudo (bukan hanya cp dan chown).
    if [[ "${NEW_VER}" != "${ORIG_VER}" ]]; then
        sudo sed -i -E "s/(\"version\"[[:space:]]*:[[:space:]]*\")[^\"]+(\")/\1${NEW_VER}\2/" "${MANIFEST}"
    fi
    TARGET_VER="$(sudo sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "${MANIFEST}" | head -1)"
    if [[ "${TARGET_VER}" != "${NEW_VER}" ]]; then
        echo "ERROR: versi di ${MANIFEST} masih '${TARGET_VER}', seharusnya '${NEW_VER}'." >&2
        exit 1
    fi
fi

run sudo chown -R "${RUNUSER}:${RUNUSER}" "${TARGET}/${MODULE}"
run sudo find "${TARGET}/${MODULE}" -type d -exec chmod 755 {} \;
run sudo find "${TARGET}/${MODULE}" -type f -exec chmod 644 {} \;
run sudo find "${TARGET}/${MODULE}" -type d -name __pycache__ -prune -exec rm -rf {} +

echo
if [[ "${UPGRADE}" -eq 1 ]]; then
    echo "== 4/5 perbarui modul"
    ACTION_ARGS=(-u "${MODULE}")
    ACTION_DESC="diperbarui"
else
    echo "== 4/5 pasang atau perbarui modul"
    # Odoo hanya memasang modul berstatus uninstalled untuk -i, dan hanya
    # memperbarui yang installed untuk -u. Keduanya sekaligus aman: modul
    # terpasang tidak dipasang ulang, dan modul baru tidak dilewati.
    ACTION_ARGS=(-i "${MODULE}" -u "${MODULE}")
    ACTION_DESC="dipasang/diperbarui"
fi
run sudo systemctl stop "${SERVICE}"
SERVICE_STOPPED=1
run sudo -u "${RUNUSER}" "${ODOO_CMD[@]}" -c "${CONF}" -d "${DB}" "${ACTION_ARGS[@]}" --stop-after-init
run sudo systemctl start "${SERVICE}"
SERVICE_STOPPED=0

echo
echo "== 5/5 selesai"
cat <<EOF

Modul ${MODULE} ${ACTION_DESC} di database ${DB}.

Langkah berikutnya di UI Odoo:
  1. Muat ulang halaman, buka app "Binance".
  2. Konfigurasi ▸ Timeframe — periksa ambang 6H/1D/1W/1M.
  3. Konfigurasi ▸ Backfill — pilih timeframe dan jumlah candle (mis. 30) agar grafik terisi.
  4. Cron berjalan tiap menit dan otomatis memindai candle yang baru close.

Catatan: setiap kali kode model berubah, jalankan skrip ini dengan --upgrade
lalu restart service, karena registry yang berjalan tidak memuat field baru
tanpa restart.
EOF
