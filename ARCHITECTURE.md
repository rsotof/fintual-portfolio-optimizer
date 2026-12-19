# Pregunta 2 — Arquitectura para producción

Objetivo: exponer el optimizador como un producto confiable para clientes (internos, como el equipo de inversiones o la app, y externos vía API), que escale con la demanda, sea auditable y se pueda evolucionar sin romper a quien lo consume.

Propuesta sobre **AWS**, con equivalentes en GCP al final. El principio rector: **servicios administrados y contenedores serverless primero**; Kubernetes solo cuando la escala o la cantidad de servicios lo justifique.

## Diagrama

```mermaid
flowchart LR
    subgraph Clientes
        U[Frontend web<br/>Next.js]
        X[Clientes API<br/>B2B / servicios internos]
    end

    U --> CF[CloudFront + WAF]
    X --> CF
    CF --> GW[API Gateway<br/>API keys · rate limit · cuotas]
    CF --> S3W[(S3<br/>frontend estático)]

    GW --> ALB[ALB]
    ALB --> API[API FastAPI<br/>ECS Fargate · autoscaling]

    API -- "sync: universo chico" --> OPT[[Motor de optimización<br/>mismo código, librería interna]]
    API -- "async: universo grande / batch" --> Q[SQS]
    Q --> W[Workers<br/>ECS Fargate · escala por largo de cola]
    W --> OPT

    API --> R[(ElastiCache Redis<br/>caché por hash archivo+params)]
    API --> S3[(S3<br/>CSVs y resultados)]
    W --> S3
    API --> DB[(RDS Postgres<br/>jobs · auditoría · versiones)]
    W --> DB

    subgraph Plataforma
        CI[GitHub Actions<br/>tests · build · scan] --> ECR[(ECR)]
        ECR --> API
        ECR --> W
        TF[Terraform] -.-> GW
        OBS[OpenTelemetry → CloudWatch / Grafana<br/>Sentry · alertas]
        SM[Secrets Manager]
    end
```

## Componentes

| Capa | Componente | Rol |
|---|---|---|
| Borde | **CloudFront + AWS WAF** | TLS, protección DDoS/bots, caché del frontend. |
| Acceso | **API Gateway** | Autenticación con API keys (o JWT/OAuth2 con Cognito para usuarios), rate limiting y cuotas por cliente, versionado `/v1`. |
| API | **FastAPI en ECS Fargate** detrás de un ALB | Stateless, valida entrada, decide sync vs async, sirve resultados. Autoscaling por CPU y latencia. |
| Cómputo | **Motor de optimización** como paquete Python interno | El mismo código (`optimizer.py`) usado por la API y los workers; se versiona y testea por separado. |
| Asíncrono | **SQS + workers en Fargate** | Para universos grandes (cientos/miles de activos), backtests o lotes. La API responde `202 Accepted` con un `job_id`; el cliente consulta `GET /jobs/{id}` o recibe un webhook. Los workers escalan según el largo de la cola. |
| Datos | **S3** | Guarda CSVs de entrada y resultados (trazabilidad, reproducibilidad). |
| | **RDS Postgres** | Estado de jobs, auditoría (quién pidió qué, con qué parámetros, con qué versión del modelo, qué devolvió). |
| | **ElastiCache Redis** | Caché de resultados por `hash(archivo) + parámetros + versión del modelo`: la misma consulta no se recalcula. |
| Frontend (opcional) | **Next.js** estático en S3/CloudFront | Para el equipo de inversiones o asesores: subir CSV, mover `risk_level` con un slider y ver la frontera eficiente y los pesos. |
| Entrega | **GitHub Actions → ECR → ECS** | Tests + lint + escaneo de imagen (Trivy) → build → deploy a staging → smoke test → deploy a producción con *blue/green* (CodeDeploy) y rollback automático si fallan los health checks. |
| Infraestructura | **Terraform** | Toda la infraestructura como código, ambientes `staging` y `prod` idénticos. |
| Observabilidad | **OpenTelemetry → CloudWatch / Grafana**, **Sentry** | Métricas (latencia p50/p95/p99, tasa de error, tiempo de solver, tasa de 422 infactibles, largo de cola), trazas por request, logs estructurados JSON y alertas. |
| Seguridad | **Secrets Manager**, IAM con mínimo privilegio, VPC privada | Las bases de datos y los workers no tienen IP pública; solo el ALB es accesible desde el gateway. |

## Decisiones técnicas y por qué

**Contenedores serverless (Fargate) en vez de Kubernetes desde el día 1.** Es un servicio stateless con 2 tipos de proceso (API y worker). Fargate da autoscaling, despliegues blue/green y aislamiento sin operar un clúster. EKS se justifica cuando haya muchos servicios, necesidades de scheduling especiales (GPU, spot masivo) o un equipo de plataforma que lo mantenga. La imagen Docker es la misma, así que migrar después no implica reescribir nada.

**Sync para lo chico, async para lo grande.** Con ~15-100 activos la optimización toma milisegundos y un request síncrono es la mejor experiencia. Con miles de activos, backtests o lotes, un request HTTP largo es frágil (timeouts, reintentos duplicados). La cola desacopla la carga, permite reintentos idempotentes y escala workers de forma independiente de la API.

**Cómputo separado del transporte.** El motor es una librería sin dependencias de FastAPI. Se puede testear con casos financieros conocidos, versionar (`model_version` en cada respuesta y en la auditoría) y reutilizar en batch o notebooks de research.

**Auditoría y reproducibilidad como requisito, no como extra.** En un contexto regulado (administradora de fondos), cada recomendación de pesos debe poder reconstruirse: se guarda el archivo de entrada en S3, los parámetros, la versión del código y la salida. Eso también permite comparar versiones del modelo antes de promoverlas.

**Caché por contenido.** Muchos clientes consultan el mismo universo con los mismos parámetros (ej. perfiles de riesgo fijos). Cachear por hash evita recomputar y reduce la latencia a un par de milisegundos.

**API Gateway para gobernanza.** Separa la lógica de negocio de la gestión de clientes: alta/baja de API keys, límites por plan y métricas de uso por cliente, sin tocar el servicio.

**Contrato estable.** Versionado en la URL (`/v1/optimize-portfolio`), esquema OpenAPI generado por FastAPI y publicado como documentación para clientes; los cambios incompatibles van a `/v2`.

## Escalabilidad y confiabilidad

- API y workers en **al menos 2 zonas de disponibilidad**, con autoscaling (mínimo 2 tareas en producción).
- **Límites de entrada** (tamaño de archivo, número de activos y de días) para proteger el servicio; sobre el umbral sync, se deriva a async automáticamente.
- **Timeouts y reintentos** del solver con fallback (Clarabel → SCS); si ambos fallan, error explícito y alerta.
- **SLO propuesto:** 99.9% de disponibilidad mensual, p95 < 500 ms para requests sync de ≤ 200 activos.

## Evolución natural

1. Ingesta directa de precios desde un proveedor de datos (para que el cliente envíe tickers en vez de un CSV).
2. Parámetro `method` (`markowitz`, `cvar`, `black_litterman`, `hrp`) sobre el mismo contrato.
3. Endpoint de frontera eficiente y backtest para el frontend.
4. Feature flags para promover nuevas versiones del modelo de forma gradual (canary).

## Equivalencias en GCP

| AWS | GCP |
|---|---|
| ECS Fargate | Cloud Run |
| SQS | Pub/Sub o Cloud Tasks |
| API Gateway | API Gateway / Apigee |
| RDS Postgres | Cloud SQL |
| ElastiCache | Memorystore |
| S3 | Cloud Storage |
| CloudFront + WAF | Cloud CDN + Cloud Armor |
| CloudWatch | Cloud Monitoring / Logging |
