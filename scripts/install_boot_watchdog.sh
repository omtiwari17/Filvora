#!/data/data/com.termux/files/usr/bin/sh
# Filvora & Vishwaguru Unified 24/7 Boot Watchdog Installer
# Usage: bash scripts/install_boot_watchdog.sh [TTYD_USER] [TTYD_PASS] [TUNNEL_NAME]

TTYD_USER="${1}"
TTYD_PASS="${2}"
TUNNEL_NAME="${3:-phone-server}"

if [ -z "$TTYD_USER" ]; then
    printf "Enter Web Terminal (ttyd) username: "
    read -r TTYD_USER
fi
if [ -z "$TTYD_PASS" ]; then
    printf "Enter Web Terminal (ttyd) password: "
    read -r TTYD_PASS
fi

if [ -z "$TTYD_USER" ] || [ -z "$TTYD_PASS" ]; then
    echo "Error: ttyd username and password are required."
    echo "Usage: bash scripts/install_boot_watchdog.sh <USER> <PASS> [TUNNEL_NAME]"
    exit 1
fi

echo "==> 1. Backing up existing boot scripts to ~/.termux/boot_backup..."
mkdir -p "$HOME/.termux/boot" "$HOME/.termux/boot_backup"
for f in "$HOME/.termux/boot/"*.sh; do
    [ -e "$f" ] && mv "$f" "$HOME/.termux/boot_backup/"
done

echo "==> 2. Stopping old watchdog processes..."
pkill -f "[s]tart-filvora\.sh" 2>/dev/null
pkill -f "[s]tart-services\.sh" 2>/dev/null
rm -f "$HOME/services-watchdog.pid"
sleep 1

echo "==> 3. Writing unified watchdog to ~/.termux/boot/start-services.sh..."
cat << EOF > "$HOME/.termux/boot/start-services.sh"
#!/data/data/com.termux/files/usr/bin/sh
TTYD_USER="$TTYD_USER"
TTYD_PASS="$TTYD_PASS"
TUNNEL_NAME="$TUNNEL_NAME"
EOF

cat << 'EOF' >> "$HOME/.termux/boot/start-services.sh"

# Ensure full Termux environment when launched from Termux:Boot (no .bashrc loaded)
export HOME="${HOME:-/data/data/com.termux/files/home}"
export PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
export TMPDIR="${TMPDIR:-$PREFIX/tmp}"
export PATH="$PREFIX/bin:$HOME/.local/bin:$PATH"

echo "[$(date)] Boot/Watchdog script invoked (PID: $$)" >> "$HOME/services.log"

# Prevent duplicate watchdog instances from running concurrently
PID_FILE="$HOME/services-watchdog.pid"
if [ -f "$PID_FILE" ]; then
    OLD_PID=$(cat "$PID_FILE" 2>/dev/null)
    if [ -n "$OLD_PID" ] && [ "$OLD_PID" != "$$" ] && kill -0 "$OLD_PID" 2>/dev/null; then
        echo "[$(date)] Watchdog already running (PID: $OLD_PID). Exiting duplicate." >> "$HOME/services.log"
        exit 0
    fi
fi
echo "$$" > "$PID_FILE"

termux-wake-lock >/dev/null 2>&1 || true

# Wait up to 15s on cold boot for Wi-Fi (wlan0) to attach
WAIT_COUNT=0
while ! ip addr show wlan0 2>/dev/null | grep -q "inet " && [ "$WAIT_COUNT" -lt 15 ]; do
    sleep 1
    WAIT_COUNT=$((WAIT_COUNT + 1))
done

echo "[$(date)] Unified Fleet Watchdog Started" >> "$HOME/services.log"

while true; do
    # 1. OpenSSH (Port 8022)
    if ! pgrep -x "sshd" > /dev/null; then
        sshd 2>/dev/null
    fi

    # 2. Filvora (Port 8000) - Production Gunicorn with --noreload fallback
    if ! pgrep -f "gunicorn.*8000" > /dev/null && ! pgrep -f "runserver.*8000" > /dev/null; then
        echo "[$(date)] Filvora (8000) down. Restarting..." >> "$HOME/filvora.log"
        pkill -9 -f "gunicorn.*8000" 2>/dev/null
        pkill -9 -f "runserver.*8000" 2>/dev/null
        sleep 1
        if [ -d "$HOME/Filvora" ]; then
            cd "$HOME/Filvora"
            if command -v gunicorn > /dev/null 2>&1; then
                nohup gunicorn config.wsgi:application \
                    --bind 0.0.0.0:8000 \
                    --workers 2 \
                    --threads 4 \
                    --max-requests 1000 \
                    --max-requests-jitter 100 \
                    --timeout 30 \
                    --log-file "$HOME/filvora.log" >> "$HOME/filvora.log" 2>&1 < /dev/null &
            else
                nohup python manage.py runserver 0.0.0.0:8000 --noreload >> "$HOME/filvora.log" 2>&1 < /dev/null &
            fi
        fi
        sleep 2
    fi

    # 3. Vishwaguru Billing (Port 8080)
    if ! pgrep -f "runserver.*8080" > /dev/null; then
        echo "[$(date)] Vishwaguru (8080) down. Restarting..." >> "$HOME/billing.log"
        pkill -9 -f "runserver.*8080" 2>/dev/null
        sleep 1
        BILLING_DIR="$HOME/vishwaguru-billing"
        [ ! -d "$BILLING_DIR" ] && [ -d "$HOME/Vishwaguru-Billing" ] && BILLING_DIR="$HOME/Vishwaguru-Billing"
        [ ! -d "$BILLING_DIR" ] && [ -d "$HOME/billing" ] && BILLING_DIR="$HOME/billing"
        if [ -d "$BILLING_DIR" ]; then
            cd "$BILLING_DIR" && nohup python manage.py runserver 0.0.0.0:8080 --noreload >> "$HOME/billing.log" 2>&1 < /dev/null &
        fi
        sleep 2
    fi

    # 4. Converza (Port 5000)
    if ! pgrep -f "waitress.*5000" > /dev/null; then
        echo "[$(date)] Converza (5000) down. Restarting..." >> "$HOME/converza.log"
        pkill -9 -f "waitress.*5000" 2>/dev/null
        sleep 1
        if [ -d "$HOME/converza" ]; then
            cd "$HOME/converza" && nohup waitress-serve --host=0.0.0.0 --port=5000 --threads=4 app:app >> "$HOME/converza.log" 2>&1 < /dev/null &
        fi
        sleep 2
    fi

    # 5. Web Terminal ttyd (Port 7681)
    if ! pgrep -x "ttyd" > /dev/null && ! pgrep -f "ttyd.*7681" > /dev/null; then
        echo "[$(date)] Web Terminal (7681) down. Restarting..." >> "$HOME/services.log"
        nohup ttyd -p 7681 -c "$TTYD_USER:$TTYD_PASS" -W login > /dev/null 2>&1 < /dev/null &
        sleep 1
    fi

    # 5. Cloudflare Permanent Tunnel
    if ! pgrep -f "cloudflared tunnel run" > /dev/null; then
        echo "[$(date)] Cloudflare Tunnel ($TUNNEL_NAME) down. Restarting..." >> "$HOME/services.log"
        nohup cloudflared tunnel run "$TUNNEL_NAME" >> "$HOME/terminal.log" 2>&1 < /dev/null &
        sleep 2
    fi

    # 7. Rotate logs if larger than 2MB
    for log in "$HOME/filvora.log" "$HOME/billing.log" "$HOME/converza.log" "$HOME/terminal.log" "$HOME/services.log"; do
        if [ -f "$log" ] && [ "$(wc -c < "$log")" -gt 2097152 ]; then
            tail -n 500 "$log" > "${log}.tmp" && mv "${log}.tmp" "$log"
        fi
    done

    sleep 30
done
EOF

chmod +x "$HOME/.termux/boot/start-services.sh"

echo "==> 4. Ensuring Termux-open auto-start fallback in ~/.bashrc..."
touch "$HOME/.bashrc"
if ! grep -q "Filvora Fleet Watchdog Auto-Fallback" "$HOME/.bashrc"; then
    cat << 'EOF' >> "$HOME/.bashrc"

# Filvora Fleet Watchdog Auto-Fallback
if [ -x "$HOME/.termux/boot/start-services.sh" ] && ! pgrep -f "start-services.sh" > /dev/null 2>&1; then
    nohup "$HOME/.termux/boot/start-services.sh" > /dev/null 2>&1 < /dev/null &
fi
EOF
fi

echo "==> 5. Starting unified watchdog in background..."
nohup "$HOME/.termux/boot/start-services.sh" > /dev/null 2>&1 < /dev/null &
sleep 3
echo "✅ Unified Watchdog installed and running!"
