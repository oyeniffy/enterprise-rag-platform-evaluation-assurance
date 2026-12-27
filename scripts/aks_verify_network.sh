#!/usr/bin/env bash
# Shows that the cluster enforces deploy/aks/network-policy.yaml. Run after aks_deploy.sh.
set -euo pipefail

check='
import socket, sys
failed = 0
for label, host, port, want in (arg.split(",") for arg in sys.argv[1:]):
    try:
        socket.create_connection((host, int(port)), timeout=5).close()
        got = "open"
    except OSError:
        got = "blocked"
    print("PASS" if got == want else "FAIL", " ", label, "->", got)
    failed += got != want
sys.exit(1 if failed else 0)
'

kubectl -n rag exec deployment/rag-api -- python -c "$check" \
  "app to public HTTPS,example.com,443,open" \
  "app to public plain HTTP,example.com,80,blocked" \
  "app to the cluster API,kubernetes.default.svc,443,blocked"

ip="$(kubectl -n rag get pod -l app=rag-api -o jsonpath='{.items[0].status.podIP}')"
image="$(kubectl -n rag get deployment rag-api -o jsonpath='{.spec.template.spec.containers[0].image}')"
kubectl -n default run netcheck --rm -i --quiet --restart=Never --image="$image" \
  --command -- python -c "$check" "another namespace to the app,$ip,8000,blocked"
