#!/bin/sh
# Only the isolated Podman API container holds the administrative kubeconfig.
set -eu
refresh() (
    umask 077
    cd "/auth/$1" || exit 1
    kubectl --request-timeout=15s -n argocd get configmap kube-root-ca.crt -o 'jsonpath={.data.ca\.crt}' >ca.crt.new || exit 1
    kubectl --request-timeout=15s -n argocd create token "$2" --duration=24h >token.new || exit 1
    printf 'argocd' >namespace.new || exit 1
    for key in ca.crt namespace token; do
        test -s "$key.new" && chmod 0400 "$key.new" && chown 999:999 "$key.new" && mv -f "$key.new" "$key" || exit 1
    done
)
(
    export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
    while true; do
        if test -s "$KUBECONFIG" && kubectl --request-timeout=5s -n argocd get sa argocd-server argocd-application-controller >/dev/null 2>&1 \
          && refresh server argocd-server && refresh controller argocd-application-controller; then
            sleep 21600
        else
            sleep 5
        fi
    done
) &
exec /bin/k3s server --node-ip="$(hostname -i)" --advertise-address="$(hostname -i)" "$@"
