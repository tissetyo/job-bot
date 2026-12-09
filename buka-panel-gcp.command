#!/bin/sh
# Klik dua kali di Finder: buka terowongan SSH aman ke Panel Loker di GCP lalu buka browser.
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/google-cloud-sdk/bin:$HOME/.local/bin:$PATH"
if [ -z "$CLOUDSDK_PYTHON" ] && [ -x "$HOME/.local/share/uv/python/cpython-3.12-macos-aarch64-none/bin/python3.12" ]; then
  export CLOUDSDK_PYTHON="$HOME/.local/share/uv/python/cpython-3.12-macos-aarch64-none/bin/python3.12"
fi
VM="${LOKER_GCP_VM:-loker-bot}"
ZONE="${LOKER_GCP_ZONE:-us-west1-b}"
PROJECT="${LOKER_GCP_PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
PORT=8765

echo "Menghubungkan ke Panel Loker di GCP ($PROJECT / $VM / $ZONE)..."
echo "Biarkan jendela ini terbuka selama kamu memakai panel. Tutup jendela = putus tampilan saja (bot di GCP tetap jalan 24/7)."
(sleep 3 && open "http://127.0.0.1:$PORT") &
exec gcloud compute ssh "$VM" --zone="$ZONE" --project="$PROJECT" -- -L "$PORT:127.0.0.1:$PORT" -N
