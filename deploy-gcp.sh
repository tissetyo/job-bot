#!/bin/sh
# Deploy Panel Loker + Penyimak WhatsApp ke GCP Always Free (e2-micro).
# Pemakaian:
#   sh deploy-gcp.sh                # buat VM (jika belum ada) + setup + upload + start 24/7
#   sh deploy-gcp.sh --update-only  # hanya upload ulang kode & restart service di VM
set -e
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/google-cloud-sdk/bin:$HOME/.local/bin:$PATH"
if [ -z "$CLOUDSDK_PYTHON" ] && [ -x "$HOME/.local/share/uv/python/cpython-3.12-macos-aarch64-none/bin/python3.12" ]; then
  export CLOUDSDK_PYTHON="$HOME/.local/share/uv/python/cpython-3.12-macos-aarch64-none/bin/python3.12"
fi

DIR="$(cd "$(dirname "$0")" && pwd)"
VM="${LOKER_GCP_VM:-loker-bot}"
ZONE="${LOKER_GCP_ZONE:-us-west1-b}"
PROJECT="${LOKER_GCP_PROJECT:-$(gcloud config get-value project 2>/dev/null)}"

if [ -z "$PROJECT" ] || [ "$PROJECT" = "(unset)" ]; then
  echo "Project GCP belum diset. Jalankan: gcloud config set project <PROJECT_ID>"
  exit 1
fi

echo "== GCP Project: $PROJECT | VM: $VM | Zone: $ZONE =="

if [ "$1" != "--update-only" ]; then
  echo "== 1/5 Mengaktifkan Compute Engine API =="
  gcloud services enable compute.googleapis.com --project="$PROJECT"

  if gcloud compute instances describe "$VM" --zone="$ZONE" --project="$PROJECT" >/dev/null 2>&1; then
    echo "== 2/5 VM $VM sudah ada, lanjut setup =="
  else
    echo "== 2/5 Membuat VM Always Free (e2-micro, Standard Disk 30GB, Standard Network) =="
    gcloud compute instances create "$VM" \
      --project="$PROJECT" \
      --zone="$ZONE" \
      --machine-type=e2-micro \
      --image-family=ubuntu-2404-lts-amd64 \
      --image-project=ubuntu-os-cloud \
      --boot-disk-size=30GB \
      --boot-disk-type=pd-standard \
      --network-tier=STANDARD
  fi

  echo "== 3/5 Menunggu SSH VM siap & menyiapkan Linux (WIB, Swap 1GB, Python 3, Node.js 22) =="
  i=0
  until gcloud compute ssh "$VM" --zone="$ZONE" --project="$PROJECT" --quiet --command="echo SSH_OK" >/dev/null 2>&1; do
    i=$((i+1))
    if [ $i -gt 12 ]; then
      echo "SSH belum siap setelah 60 detik, mencoba lagi dengan output penuh..."
      break
    fi
    sleep 5
  done
  gcloud compute ssh "$VM" --zone="$ZONE" --project="$PROJECT" --quiet --command='
    set -e
    sudo timedatectl set-timezone Asia/Jakarta
    if [ ! -f /swapfile ]; then
      sudo fallocate -l 1G /swapfile
      sudo chmod 600 /swapfile
      sudo mkswap /swapfile
      sudo swapon /swapfile
      grep -q "/swapfile" /etc/fstab || echo "/swapfile none swap sw 0 0" | sudo tee -a /etc/fstab >/dev/null
    fi
    if ! command -v node >/dev/null 2>&1 || [ "$(node -v | sed "s/v//" | cut -d. -f1)" -lt 20 ]; then
      sudo apt-get update -y
      sudo apt-get install -y python3 curl ca-certificates
      curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
      sudo apt-get install -y nodejs
    fi
    echo "VM siap: python=$(python3 --version) node=$(node -v) waktu=$(date)"
  '
fi

echo "== 4/5 Menghentikan panel lokal & mengupload project =="
sh "$DIR/panel.sh" stop >/dev/null 2>&1 || true

PARENT="$(dirname "$DIR")"
BASE="$(basename "$DIR")"
ARCHIVE="/tmp/loker-deploy-$$.tar.gz"
trap 'rm -f "$ARCHIVE"' EXIT

COPYFILE_DISABLE=1 tar -C "$PARENT" \
  --exclude="$BASE/wabot/node_modules" \
  --exclude="$BASE/panel.pid" \
  --exclude="$BASE/wabot/log/listen.pid" \
  --exclude="$BASE/__pycache__" \
  --exclude="$BASE/.git" \
  -czf "$ARCHIVE" "$BASE"

gcloud compute scp "$ARCHIVE" "$VM:~/loker-deploy.tar.gz" --zone="$ZONE" --project="$PROJECT" --quiet

echo "== 5/5 Ekstrak, pasang dependensi Node, dan jalankan service 24/7 =="
gcloud compute ssh "$VM" --zone="$ZONE" --project="$PROJECT" --quiet --command="
  set -e
  sudo systemctl stop loker-panel 2>/dev/null || true
  tar -xzf ~/loker-deploy.tar.gz -C ~
  rm -f ~/loker-deploy.tar.gz
  if [ \"$BASE\" != \"loker\" ] && [ -d \"\$HOME/$BASE\" ]; then
    rm -rf \"\$HOME/loker\"
    mv \"\$HOME/$BASE\" \"\$HOME/loker\"
  fi
  [ -f \"\$HOME/loker/ai.key\" ] && chmod 600 \"\$HOME/loker/ai.key\"
  mkdir -p \"\$HOME/loker/log\" \"\$HOME/loker/wabot/log\" \"\$HOME/loker/out\"
  cd \"\$HOME/loker/wabot\" && npm install --omit=dev --no-audit --no-fund
  sudo tee /etc/systemd/system/loker-panel.service >/dev/null <<UNIT
[Unit]
Description=Panel Loker & Penyimak WhatsApp
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=\$USER
WorkingDirectory=\$HOME/loker
Environment=TZ=Asia/Jakarta
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/python3 \$HOME/loker/panel.py --no-browser
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
  sudo systemctl daemon-reload
  sudo systemctl enable --now loker-panel
  sleep 2
  sudo systemctl --no-pager status loker-panel | head -15
"

echo ""
echo "SELESAI! Panel Loker sekarang berjalan 24/7 di GCP ($VM / $ZONE)."
echo "Untuk membuka panel dari Mac: klik dua kali buka-panel-gcp.command"
