#!/usr/bin/env bash
# Run on the Mac: copy the YouTube keys to the Oracle server and set it up there.
#   bash server/to-server.sh            (uses the IP in .oci/server-ip.txt)
set -euo pipefail
cd "$(dirname "$0")/.."
IP=${1:-$(cat .oci/server-ip.txt)}
S="ubuntu@$IP"; K=shorts-server.key
chmod 600 "$K"
SSH="ssh -i $K -o StrictHostKeyChecking=accept-new"
ENV=""; for f in shorts.env "$HOME/.shorts.env"; do [ -f "$f" ] && { ENV="$f"; break; }; done
[ -n "$ENV" ] || { echo "No shorts.env found - run: bash server/first-run.sh"; exit 1; }
$SSH "$S" 'R=https://github.com/OliverVernoum/shorts-autopilot-2.git; D=shorts-autopilot-2; if [ -d $D ]; then git -C $D pull -q $R main; else git clone -q $R $D; fi && bash $D/server/setup.sh < /dev/null'
scp -i "$K" "$ENV" "$S:.shorts.env"
$SSH "$S" 'chmod 600 ~/.shorts.env'
echo
echo "Server set up. Send Claude the deploy key printed above (the line starting ssh-ed25519 ... shorts-server)."
