#!/usr/bin/env bash
# One-shot Fly.io deploy for Spotline.
#
# Run from this folder, after `fly auth signup` (or `fly auth login`) has been done once
# in a browser. Everything below is idempotent: re-running it redeploys the same app.
#
#   sh deploy-fly.sh                     # uses LLM_PROVIDER=none (templates only, $0 model cost)
#   LLM_PROVIDER=gemini GEMINI_API_KEY=... sh deploy-fly.sh
#   LLM_PROVIDER=anthropic ANTHROPIC_API_KEY=... sh deploy-fly.sh
#
# Secrets are read from the environment of this shell; nothing is echoed or written to disk.
set -eu

APP="${APP:-spotline}"
REGION="${REGION:-nrt}"
PATH="${FLYCTL_INSTALL:-$HOME/.fly}/bin:$PATH"

say() { printf '\n== %s\n' "$1"; }

say "1/6 who am I"
flyctl auth whoami

say "2/6 app (created if missing)"
if ! flyctl apps list | awk 'NR>1 {print $1}' | grep -qx "$APP"; then
  flyctl apps create "$APP"
else
  echo "$APP already exists"
fi

say "3/6 volume for SQLite holds (created if missing)"
if ! flyctl volumes list -a "$APP" | grep -q spotline_data; then
  flyctl volumes create spotline_data --region "$REGION" --size 1 -a "$APP" --yes
else
  echo "volume spotline_data already exists"
fi

say "4/6 secrets"
ADMIN_TOKEN="${ADMIN_TOKEN:-$(openssl rand -hex 16)}"
CALLER_HASH_PEPPER="${CALLER_HASH_PEPPER:-$(openssl rand -hex 16)}"
set -- \
  "PUBLIC_BASE_URL=https://$APP.fly.dev" \
  "ADMIN_TOKEN=$ADMIN_TOKEN" \
  "CALLER_HASH_PEPPER=$CALLER_HASH_PEPPER" \
  "LLM_PROVIDER=${LLM_PROVIDER:-none}" \
  "SIGNATURE_MODE=warn" \
  "DEMO_MODE=0"
[ -n "${TWILIO_AUTH_TOKEN:-}" ] && set -- "$@" "TWILIO_AUTH_TOKEN=$TWILIO_AUTH_TOKEN"
[ -n "${TWILIO_ACCOUNT_SID:-}" ] && set -- "$@" "TWILIO_ACCOUNT_SID=$TWILIO_ACCOUNT_SID"
[ -n "${TWILIO_NUMBER:-}" ] && set -- "$@" "TWILIO_NUMBER=$TWILIO_NUMBER" "DISPLAY_NUMBER=$TWILIO_NUMBER"
[ -n "${GEMINI_API_KEY:-}" ] && set -- "$@" "GEMINI_API_KEY=$GEMINI_API_KEY"
[ -n "${ANTHROPIC_API_KEY:-}" ] && set -- "$@" "ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY"
[ -n "${OPENAI_API_KEY:-}" ] && set -- "$@" "OPENAI_API_KEY=$OPENAI_API_KEY"
[ -n "${OPERATOR_NUMBER:-}" ] && set -- "$@" "OPERATOR_NUMBER=$OPERATOR_NUMBER"
flyctl secrets set -a "$APP" "$@"
echo "ADMIN_TOKEN (for /trigger tests) was set to: $ADMIN_TOKEN"

say "5/6 deploy"
flyctl deploy -a "$APP" --ha=false

say "6/6 health"
sleep 3
curl -s "https://$APP.fly.dev/healthz" | python3 -m json.tool || {
  echo "health check failed — run: flyctl logs -a $APP" >&2
  exit 1
}

cat <<EOF

Done. Next:
  * Twilio Console -> Phone Numbers -> Buy a number (Voice, United States, \$1.15/mo)
    A call comes in -> Webhook, HTTP POST -> https://$APP.fly.dev/voice
  * .env.example has the full secret list; PUBLIC_BASE_URL must stay byte-identical.
  * After the first real call works: flyctl secrets set SIGNATURE_MODE=enforce -a $APP
EOF
