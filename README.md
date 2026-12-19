# Portfolio Optimizer API

Servicio REST en Python que recibe retornos diarios de un universo de activos y devuelve el portafolio óptimo según un nivel máximo de riesgo y un peso máximo por activo.

- **Endpoint:** `POST /optimize-portfolio` (`multipart/form-data`)
- **Docs interactivas (Swagger):** `GET /docs`
- **Health check:** `GET /health`
- **URL pública:** `https://fintual-portfolio-optimizer-ayar.onrender.com`

---

## Uso

```bash
curl -X POST https://fintual-portfolio-optimizer-ayar.onrender.com/optimize-portfolio \
  -H "Content-Type: multipart/form-data" \
  -F "file=@sample_data/returns.csv" \
  -F "risk_level=1.0" \
  -F "max_weight=0.15"
```

```json
{
  "optimal_portfolio": {
    "SPY US Equity": 0.1, "FTEC US Equity": 0.15, "KOMP US Equity": 0.0,
    "QQQM US Equity": 0.15, "SOXX US Equity": 0.15, "FLCH US Equity": 0.0,
    "VUG US Equity": 0.15, "IAUM US Equity": 0.15, "FLIN US Equity": 0.0,
    "XLY US Equity": 0.15, "BIL US Equity": 0.0, "CEMB US Equity": 0.0
  }
}
```

### Parámetros

| Parámetro    | Tipo  | Significado |
|--------------|-------|-------------|
| `file`       | CSV   | Retornos diarios. Primera columna = fecha, una columna por ticker (el header es el ticker). |
| `risk_level` | float | **Volatilidad anualizada máxima** del portafolio, en decimal (`0.12` = 12% anual). |
| `max_weight` | float | Peso máximo por activo, entre 0 y 1. |
| `details`    | query, opcional | `?details=true` agrega métricas (retorno esperado, volatilidad, Sharpe, volatilidad mínima factible, intensidad de shrinkage, advertencias). La respuesta sin este flag es exactamente el formato pedido. |

### Resultados con el CSV del desafío (12 ETFs, mayo 2023 – mayo 2025, `max_weight=0.15`)

| `risk_level` | Retorno esperado anual | Volatilidad anual | Portafolio |
|---|---|---|---|
| 1.0 | 23.3% | 19.7% | Tecnología y crecimiento (FTEC, QQQM, SOXX, VUG, XLY) + oro (IAUM) al tope, SPY 10%. Con 100% de volatilidad permitida la restricción no actúa: es el máximo retorno que permite `max_weight`. |
| 0.15 | 21.0% | 15.0% | Baja SOXX y XLY, entra BIL (T-bills) y se mantienen SPY, QQQM, VUG, oro e India (FLIN). |
| 0.10 | 16.1% | 10.0% | BIL, bonos emergentes (CEMB), oro e India al tope; el resto en SPY, QQQM y VUG. |
| < 0.0942 | — | — | 422: con tope de 15% por activo, la menor volatilidad alcanzable es 9.42%. |

La primera fila del archivo (2023-05-15) viene vacía y se descarta automáticamente; los tickers se devuelven tal cual vienen en el header (`"SPY US Equity"`, etc.).

### Respuestas de error (HTTP 422)

| Caso | Mensaje |
|------|---------|
| `max_weight × n_activos < 1` | No es posible invertir el 100%; indica el mínimo `max_weight` necesario. |
| `risk_level` menor que la volatilidad mínima alcanzable | Indica la volatilidad mínima factible para ese universo y `max_weight`. |
| CSV vacío, ilegible o con menos de 30 días completos | Mensaje descriptivo. |
| `risk_level ≤ 0` o `max_weight` fuera de (0, 1] | Error de validación de FastAPI. |

### Tolerancia del CSV

- Detecta el separador automáticamente (`,` o `;`).
- Acepta también formato largo (`date,ticker,return`) y lo pivotea.
- Si la mediana de |retorno| diario supera 5%, asume que vienen en porcentaje y los divide por 100.
- Descarta activos con más de 20% de datos faltantes o retorno constante, y luego filas incompletas. Lo informa en `details.warnings`.

---

## Método de optimización y por qué

> Versión corta. El razonamiento completo, con el análisis de los datos y las limitaciones, está en [docs/RAZONAMIENTO.md](docs/RAZONAMIENTO.md).

**Markowitz media-varianza, long-only, con estimadores robustos:**

```
max   μ'w
s.a.  √(w'Σw) ≤ risk_level      (volatilidad anualizada)
      Σ wᵢ = 1
      0 ≤ wᵢ ≤ max_weight
```

Luego, como desempate, entre los portafolios que alcanzan ese retorno máximo se elige el de **menor varianza** (optimización lexicográfica).

### Por qué este enfoque

1. **La métrica de riesgo es la volatilidad.** Es la que entiende un cliente, la que usan los fondos para definir su perfil de riesgo y la que con 1 parámetro (`risk_level`) mapea a un número intuitivo ("este portafolio se mueve ~12% al año"). Con VaR o CVaR el `risk_level` dependería además de un nivel de confianza y un horizonte que el enunciado no entrega.
2. **El criterio es "máximo retorno esperado dado un presupuesto de riesgo".** Es exactamente lo que expresa la firma del endpoint: el usuario fija cuánto riesgo tolera y el servicio busca el mejor retorno dentro de ese límite. Es un punto de la frontera eficiente, no una aversión al riesgo abstracta (λ) que el cliente no sabría calibrar.
3. **Es un problema convexo (QCQP)**, así que el óptimo encontrado es el global, se resuelve en milisegundos con solvers de punto interior (Clarabel, con SCS de respaldo) y es determinístico y auditable.
4. **Ataca la debilidad conocida de Markowitz: el error de estimación.** El Markowitz "de libro" con medias y covarianzas muestrales es un "maximizador de errores" (Michaud, 1989): sobrepondera activos cuyo retorno histórico fue alto por azar. Por eso:
   - **Covarianza Ledoit-Wolf** (2004): encoge la covarianza muestral hacia una matriz estructurada; siempre es invertible y bien condicionada, incluso con muchos activos y pocos días.
   - **Retornos esperados con shrinkage James-Stein** (Jorion, 1986): encoge cada media hacia la media del universo según cuánta evidencia hay de que realmente sea distinta. Con retornos diarios el ruido es enorme: si los datos no distinguen las medias, el shrinkage llega a 1 y el resultado converge al **portafolio de mínima varianza**, que es lo prudente cuando no hay información confiable de retorno.
5. **Restricciones de negocio explícitas:** long-only (un producto de inversión para clientes retail no vende corto) y tope por activo para forzar diversificación.

### Alternativas consideradas

| Método | Por qué no (como base) |
|---|---|
| Markowitz con estimadores muestrales | Muy sensible al ruido de las medias, portafolios concentrados e inestables. |
| Black-Litterman | Su ventaja es combinar equilibrio de mercado con *views* del gestor; el enunciado no entrega views ni capitalizaciones de mercado. Es la extensión natural si se agregan. |
| CVaR (Rockafellar-Uryasev) | Captura colas mejor, pero exige elegir nivel de confianza y horizonte, y es más sensible a la muestra. Se podría agregar como `risk_metric=cvar` sin cambiar la API. |
| Risk parity / HRP | No usan retornos esperados ni aceptan directamente un límite de volatilidad. |

### Supuestos

- 252 días hábiles al año para anualizar.
- Tasa libre de riesgo 0 para el Sharpe reportado en `details`.
- Los retornos son simples y diarios; el pasado se usa como estimador del futuro (con shrinkage).

---

## Correr localmente

```bash
python -m venv .venv && source .venv/bin/activate
make install       # dependencias de desarrollo + hooks de git
make run           # http://localhost:8000/docs
make check         # lint (ruff) + tipos (mypy) + 17 tests con cobertura
```

Con Docker:

```bash
docker build -t portfolio-optimizer .
docker run -p 8000:8000 portfolio-optimizer
```

`sample_data/returns.csv` es el archivo de ejemplo entregado en el desafío.

## Deploy (URL pública)

**Render (gratis, ~5 min):** subir el repo a GitHub → en Render, *New → Blueprint* → seleccionar el repo. `render.yaml` crea el servicio Docker con health check en `/health`. El plan gratuito se duerme tras inactividad: la primera llamada puede tardar ~30-50 s.

**Google Cloud Run (alternativa):**

```bash
gcloud run deploy portfolio-optimizer --source . --region southamerica-west1 \
  --allow-unauthenticated --memory 1Gi
```

## Estructura

```
app/
  main.py              # FastAPI: endpoint, validación, manejo de errores
  data.py              # lectura y limpieza del CSV
  optimizer.py         # estimadores (Ledoit-Wolf, James-Stein) y optimización (cvxpy)
tests/                 # tests de API y del optimizador
sample_data/           # CSV del desafío
docs/RAZONAMIENTO.md   # cómo abordé el problema, decisiones, limitaciones
ARCHITECTURE.md        # Pregunta 2: arquitectura para producción
CONTRIBUTING.md        # flujo de ramas, commits, PRs y versionado
CHANGELOG.md
.github/               # CI, Dependabot, plantillas de PR e issues
```

## Documentación

- **[docs/RAZONAMIENTO.md](docs/RAZONAMIENTO.md)**: el porqué de cada decisión, el análisis de resultados y las limitaciones.
- **[ARCHITECTURE.md](ARCHITECTURE.md)**: la respuesta a la Pregunta 2.
- **[CONTRIBUTING.md](CONTRIBUTING.md)**: cómo se trabaja en el repo.
