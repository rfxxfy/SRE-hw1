# Стратегии развёртывания в Minikube

Нужны работающие Minikube, PostgreSQL и приложение из предыдущих заданий. Команды выполняются из корня репозитория.

```sh
docker build --build-arg APP_VERSION=v1 -t taskboard:release-v1 .
docker build --build-arg APP_VERSION=v2 -t taskboard:release-v2 .
minikube image load taskboard:release-v1
minikube image load taskboard:release-v2
kubectl apply -f k8s/04-web.yaml
kubectl apply -f rollouts/00-backends.yaml
kubectl rollout status deployment/taskboard-web
kubectl rollout status deployment/taskboard-green
kubectl rollout status deployment/taskboard-shadow

helm upgrade --install eg oci://docker.io/envoyproxy/gateway-helm \
  --version v1.10.0 -n envoy-gateway-system --create-namespace --wait --timeout 5m
kubectl apply -f rollouts/01-gateway.yaml
kubectl apply -f rollouts/routes/blue.yaml
kubectl get gatewayclass,gateway,httproute
```

В отдельном терминале запустите `minikube tunnel`, чтобы Service типа LoadBalancer получил адрес. Затем откройте локальный порт Envoy proxy:

```sh
ENVOY_SERVICE=$(kubectl get svc -n envoy-gateway-system \
  -l gateway.envoyproxy.io/owning-gateway-name=taskboard-gateway \
  -o jsonpath='{.items[0].metadata.name}')
kubectl -n envoy-gateway-system port-forward "svc/$ENVOY_SERVICE" 18080:80
```

Проверка ответа: `curl -i http://127.0.0.1:18080/api/version`. Заголовок `X-App-Version` и JSON показывают версию и имя Pod. Трассы запросов остаются в stdout Pod. Данные задач хранятся в общем PostgreSQL. Pod `taskboard-shadow` отклоняет изменения с кодом 204, поэтому зеркальные запросы не создают дубликаты.

Демонстрация каждой стратегии и сохранение логов:

```sh
mkdir -p rollouts/logs
python3 rollouts/demo.py rolling 2>&1 | tee rollouts/logs/rolling.log
python3 rollouts/demo.py bluegreen 2>&1 | tee rollouts/logs/bluegreen.log
python3 rollouts/demo.py canary 2>&1 | tee rollouts/logs/canary.log
python3 rollouts/demo.py ab 2>&1 | tee rollouts/logs/ab.log
python3 rollouts/demo.py shadow 2>&1 | tee rollouts/logs/shadow.log
```

Скрипт сохраняет отдельные JSONL-файлы с версией и Pod для каждого запроса. После каждого опыта маршрут возвращается на v1. Пример проверки конфигурации:

```sh
kubectl get httproute taskboard-route -o yaml
kubectl get endpointslice -l kubernetes.io/service-name=taskboard-web
kubectl logs -l app=taskboard-web --prefix=true --since=10m
kubectl logs deployment/taskboard-shadow --since=10m
```

Маршруты в `rollouts/routes/` применяются по одному: все манифесты обновляют один `HTTPRoute` с именем `taskboard-route`.

Видео в `rollouts/videos/` воспроизводят сохранённый терминальный вывод. Для повторной сборки этих видео нужны Pillow и ffmpeg: `python3 -m pip install Pillow`, затем `python3 rollouts/render_videos.py`.
