#!/usr/bin/env bash
# One fictional ticket through the cloud service (Part L). Run it yourself:
#
#   infra/smoke_ticket.sh https://<api fqdn>
#
# Deliberately no /health call first: for the cold-start measurement both apps must be at zero, and
# the ticket's time_total is the figure (it includes waking api, waking embed and the Haiku calls).
# The password goes to curl on stdin (-K -), never in its arguments.
set -euo pipefail

url="${1:?usage: $0 https://<api fqdn>}"
url="${url%/}"
read -rsp "REVIEW_PASSWORD: " password; echo

# Fictional customer (example.invalid never resolves); no order number.
body='{"customer_name": "Alex Example", "customer_email": "alex@example.invalid",
       "message": "Hi, the lamp I ordered last week arrived with a cracked shade. How do I return it?"}'

printf 'user = "review:%s"\n' "$password" | curl -sS -K - \
  --max-time 300 -H "Content-Type: application/json" --data "$body" \
  -o /dev/stderr -w '\nHTTP %{http_code}, time_total %{time_total} s\n' \
  "$url/tickets"
