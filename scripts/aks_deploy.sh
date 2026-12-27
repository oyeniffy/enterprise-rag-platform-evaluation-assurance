#!/usr/bin/env bash
# Deploys the app to the demo cluster. Run after `terraform apply` in infra/azure/aks,
# with the same ARM_* variables set, and after pushing the image with the tag "demo".
set -euo pipefail
cd "$(dirname "$0")/.."

out() { terraform -chdir=infra/azure/aks output -raw "$1"; }

az aks get-credentials --resource-group "$(out resource_group_name)" \
  --name "$(out cluster_name)" --overwrite-existing --only-show-errors

render() {
  sed -e "s|__CLIENT_ID__|$(out app_client_id)|" \
    -e "s|__IMAGE__|$(out registry_login_server)/rag-api:demo|" \
    -e "s|__ENDPOINT__|$(out openai_endpoint)|" \
    -e "s|__SEARCH__|$(out search_endpoint)|" deploy/aks/app.yaml
}

kubectl create namespace rag --dry-run=client -o yaml | kubectl apply -f -
if ! kubectl -n rag get secret rag-dev-token > /dev/null 2>&1; then
  # A random signing secret, created in the cluster and never written to a file.
  kubectl -n rag create secret generic rag-dev-token \
    --from-literal=secret="$(python -c 'import secrets; print(secrets.token_hex(32))')"
fi
render | kubectl apply -f -
kubectl apply -f deploy/aks/network-policy.yaml
kubectl apply -f deploy/aks/deny-apiserver.yaml
kubectl -n rag rollout status deployment/rag-api --timeout=180s
