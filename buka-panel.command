#!/bin/sh
# Klik dua kali di Finder: nyalakan panel lalu buka browser (satu tab saja).
cd "$(dirname "$0")" || exit 1
sh panel.sh open || { echo "Gagal menyalakan panel. Tekan Enter untuk keluar."; read _; exit 1; }
echo "Panel jalan di browser. Untuk mematikan: tombol Tutup panel di pojok kanan atas, atau sh panel.sh stop"
sleep 2
