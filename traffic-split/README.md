# Распределение трафика 90/10

Команды выполняются из корня репозитория. Приложение использует PostgreSQL из `k8s/` и Envoy Gateway из предыдущего задания.

```sh
colima start
minikube start
docker build --build-arg APP_VERSION=v1 -t taskboard:release-v1 .
docker build --build-arg APP_VERSION=v2 -t taskboard:release-v2 .
docker tag taskboard:release-v2 taskboard:k8s-v2
minikube image load taskboard:release-v1
minikube image load taskboard:release-v2
minikube image load taskboard:k8s-v2

kubectl apply -f k8s/00-secret.yaml -f k8s/01-postgres-pvc.yaml -f k8s/02-postgres.yaml
kubectl rollout status deployment/taskboard-postgres
kubectl apply -f k8s/03-migrate.yaml
kubectl wait --for=condition=complete job/taskboard-migrate --timeout=120s

helm upgrade --install eg oci://docker.io/envoyproxy/gateway-helm \
  --version v1.10.0 -n envoy-gateway-system --create-namespace --wait
kubectl apply -f traffic-split/00-app.yaml
kubectl apply -f traffic-split/01-gateway.yaml
kubectl apply -f traffic-split/02-route.yaml
kubectl rollout status deployment/taskboard-v1
kubectl rollout status deployment/taskboard-v2
kubectl get gateway taskboard-split-gateway
kubectl get httproute taskboard-split-route
```

Для проверки трафика откройте отдельный терминал:

```sh
ENVOY_SERVICE=$(kubectl get svc -n envoy-gateway-system \
  -l gateway.envoyproxy.io/owning-gateway-name=taskboard-split-gateway \
  -o jsonpath='{.items[0].metadata.name}')
kubectl -n envoy-gateway-system port-forward "svc/$ENVOY_SERVICE" 18081:80
```

В первом терминале:

```sh
python3 traffic-split/check.py --count 200
```

Скрипт проверяет HTTP 200 и совпадение версии в JSON и заголовке `X-App-Version`. Каждый ответ записывается в `results.jsonl`, итог — в `results.json`. Проброс порта позволяет измерить маршрут без `minikube tunnel` и внешнего адреса LoadBalancer.
