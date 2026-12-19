# Razonamiento de la solución

Este documento muestra cómo abordé el problema: cómo lo entendí, qué observé en los datos, qué decisiones tomé, qué alternativas descarté y por qué, y qué limitaciones tiene la solución. El README dice **qué** hace el servicio; este documento explica **por qué** hace eso.

---

## 1. Entender el problema

**Lo que piden en el fondo:** dado el historial de retornos de un universo de activos, decidir **qué fracción del capital poner en cada uno**. El cliente fija dos reglas:

- `risk_level`: cuánto riesgo tolera como máximo.
- `max_weight`: cuánto puede pesar un solo activo, para forzar diversificación.

**Lo que fija el enunciado:** el contrato técnico (POST, `/optimize-portfolio`, multipart con `file`, `risk_level` y `max_weight`) y la forma de la respuesta (`{"optimal_portfolio": {ticker: peso}}`).

**Lo que queda a mi criterio, que es donde está la evaluación:**

1. Qué significa "riesgo". El enunciado da un `risk_level` sin unidad.
2. Qué significa "óptimo".
3. Con qué modelo lo resuelvo.

Para cada uno busqué la respuesta más **defendible** ante un equipo de inversiones, no la más sofisticada.

---

## 2. Mirar los datos antes de modelar

Antes de escribir el optimizador revisé el CSV del desafío:

| Observación | Consecuencia en el diseño |
|---|---|
| 12 ETFs con código Bloomberg (`SPY US Equity`, ...) | Devuelvo los tickers tal cual vienen en el header; no los "limpio". |
| La columna de fechas no tiene nombre (header empieza con `,`) | El parser detecta la fecha como primera columna no numérica, sin depender del nombre. |
| La primera fila (2023-05-15) viene completamente vacía | Es el día base del cálculo de retornos. Se descartan filas totalmente vacías. |
| 501 días útiles (≈ 2 años: mayo 2023 – mayo 2025) | Es poca historia para estimar **medias** con precisión; suficiente para la covarianza. |
| Retornos en decimal (mediana \|r\| ≈ 0,5%) | No hay que transformar, pero agregué detección de porcentajes por robustez. |
| BIL (letras del Tesoro) tiene volatilidad anual de 1,4% | Es casi caja: es el activo que permite bajar el riesgo. |
| SOXX (semiconductores) tiene 37% de volatilidad; el resto de acciones, entre 15 y 30% | Rango amplio de riesgo: la restricción de volatilidad sí va a discriminar. |
| QQQM y SPY tienen correlación 0,95; el oro (IAUM) tiene 0,14 con SPY | Hay activos casi redundantes y otros que diversifican de verdad. |
| El periodo incluye el rally de tecnología 2023-24 y el shock de aranceles de abril 2025 (SPY: −4,9% y −5,9% el 3 y 4 de abril, +10,5% el 9 de abril) | La muestra está sesgada a tecnología y tiene colas gordas. Lo tengo presente al interpretar resultados. |

---

## 3. Decisiones de modelamiento

### 3.1 Métrica de riesgo: volatilidad anualizada

**Elegí:** desviación estándar anualizada de los retornos del portafolio (`× √252`).

**Por qué:**

- `risk_level` es un solo número. La volatilidad se expresa con un solo número intuitivo ("este portafolio se mueve ~12% al año").
- VaR o CVaR necesitan además un nivel de confianza y un horizonte que el enunciado no entrega. Tendría que inventar dos parámetros.
- Es la métrica con la que la industria comunica perfiles de riesgo. Un fondo conservador, uno moderado y uno arriesgado se diferencian, en la práctica, por su volatilidad esperada.
- Es convexa (cuadrática), así que el problema de optimización tiene un óptimo global garantizado.

**Lo que asumo:** `risk_level` está en decimal (0,12 = 12% anual).

**La tensión que veo:** el ejemplo del enunciado usa `risk_level=1.0`. Con mi interpretación eso es 100% de volatilidad anual, así que la restricción no actúa. Lo considero coherente: el ejemplo prueba el contrato, no un perfil realista. Igual es lo primero que preguntaría al equipo, porque la alternativa razonable es que `risk_level` sea un coeficiente de aversión al riesgo (λ en `max μ'w − λ·w'Σw`). Ese cambio sería local a una función.

### 3.2 Criterio de optimalidad: máximo retorno esperado sujeto al riesgo

```
max   μ'w
s.a.  √(w'Σw) ≤ risk_level
      Σ wᵢ = 1
      0 ≤ wᵢ ≤ max_weight
```

**Por qué esta formulación y no otra:**

| Alternativa | Por qué no |
|---|---|
| Mínima varianza | Ignora `risk_level`: siempre daría el mismo portafolio. |
| Máximo Sharpe | Ignora `risk_level`: el Sharpe máximo es un único punto. |
| `max μ'w − λ·w'Σw` | λ no tiene unidad ni interpretación para un cliente; `risk_level` sí. |
| **Máximo retorno con techo de volatilidad** | Usa los dos parámetros tal como se leen: "dame lo mejor que puedas sin pasarte de este riesgo". Es un punto de la frontera eficiente. |

**Restricciones de negocio:**

- **Long-only** (`w ≥ 0`): un producto de inversión para clientes no vende corto.
- **Invertido al 100%** (`Σw = 1`).
- **Tope por activo**: lo pide el enunciado.

### 3.3 Modelo: Markowitz, porque el problema es de estimación y no de optimización

Resolver el problema de arriba es fácil. Lo difícil es que **μ y Σ no se conocen, se estiman**, y el Markowitz "de libro" es un *maximizador de errores* (Michaud, 1989): pone mucho peso justo en los activos cuyo retorno histórico fue alto por suerte.

Por eso no usé los estimadores muestrales directamente:

- **Covarianza Ledoit-Wolf (2004).** Encoge la covarianza muestral hacia una matriz estructurada. Garantiza que sea invertible y bien condicionada. Con 12 activos y 501 días, la intensidad de shrinkage resultó baja (3,7%), lo que es esperable: la covarianza está bien estimada. Con 200 activos y 1 año de datos sería clave.
- **Retornos esperados con James-Stein (Jorion, 1986).** Encoge cada media hacia la media del universo, en proporción a cuánta evidencia hay de que sea distinta. Aquí la intensidad fue 20%. Si los datos no permiten distinguir las medias, el shrinkage llega a 100% y el resultado converge al portafolio de **mínima varianza**, que es lo prudente cuando no hay información de retorno confiable.

**Por qué no los otros métodos que menciona el enunciado:**

| Método | Por qué no como base |
|---|---|
| Black-Litterman | Su valor está en combinar el equilibrio de mercado con *views* del gestor. No hay views ni capitalizaciones de mercado en el input. Es la extensión natural si se agregan. |
| CVaR (Rockafellar-Uryasev) | Captura mejor las colas. Pero exige elegir confianza y horizonte, y con 500 observaciones el 5% de la cola son 25 días: es muy ruidoso. Lo dejaría como opción `risk_metric=cvar`. |
| Risk parity / HRP | No usan retornos esperados ni aceptan un techo de volatilidad: no responden la pregunta tal como está planteada. |

### 3.4 Detalles que importan

- **Desempate lexicográfico.** Si varios portafolios logran el mismo retorno máximo (pasa cuando el shrinkage iguala las medias), el solver devolvería uno arbitrario. Resuelvo un segundo problema: entre los que alcanzan ese retorno, el de menor varianza. Así la respuesta es determinística y prudente. Lo descubrí probando datos sintéticos: sin el desempate aparecían pesos "aleatorios".
- **Pesos polvo.** Elimino pesos menores a 0,01% y reparto el residuo **sin violar el tope**. En una primera versión renormalizaba de forma proporcional y el tope de 15% quedaba en 15,0004%. Un test cubre ese caso.
- **Infactibilidad explícita.** Si `max_weight × n < 1`, o si `risk_level` está bajo la volatilidad mínima alcanzable, respondo **422 con el número que falta** ("la mínima es 9,42%"). Consideré devolver el portafolio de mínima varianza como fallback, pero entregar un portafolio que viola silenciosamente la restricción del cliente es peor que un error claro.
- **Contrato exacto.** La respuesta por defecto tiene **solo** `optimal_portfolio`, para no romper a un cliente estricto. Las métricas van detrás de `?details=true`.
- **Datos sucios.** Separador automático, formato largo, detección de porcentajes, descarte de activos con más de 20% de faltantes y de filas incompletas. Todo lo que se descarta se informa en `details.warnings`.

---

## 4. Diseño de software

```
app/data.py       → lectura y limpieza del CSV          (sin dependencias web)
app/optimizer.py  → estimadores + optimización convexa  (sin dependencias web)
app/main.py       → FastAPI: validación, errores HTTP, logging
```

- **La lógica financiera no conoce FastAPI.** Se puede testear sola, reutilizar en batch o en notebooks de research, y mover a un worker asíncrono sin reescribirla (ver `ARCHITECTURE.md`).
- **FastAPI:** valida los tipos y rangos de los parámetros, genera OpenAPI/Swagger gratis y es asíncrono. El cálculo, que usa CPU, corre en un threadpool para no bloquear el event loop.
- **cvxpy + Clarabel:** formulo el problema de forma declarativa (se lee igual que la matemática), y cvxpy verifica que sea convexo. Clarabel es un solver de punto interior moderno; SCS queda de respaldo.
- **Calidad:** 17 tests (contrato, restricciones, monotonía riesgo-retorno, casos borde, datos sucios), cobertura ≥ 85%, ruff, mypy, pre-commit y CI con build y escaneo de la imagen.

---

## 5. Resultados con el CSV del desafío y lectura crítica

Con `max_weight = 0.15`:

| `risk_level` | Retorno esperado | Volatilidad | Composición |
|---|---|---|---|
| 1.0 | 23,3% | 19,7% | FTEC, QQQM, SOXX, VUG, XLY e IAUM al 15%; SPY 10% |
| 0.15 | 21,0% | 15,0% | Entra BIL; salen SOXX y parte de XLY; entra FLIN |
| 0.10 | 16,1% | 10,0% | BIL, CEMB, IAUM y FLIN al tope; el resto en SPY, QQQM y VUG |
| < 0.0942 | — | — | Infactible: con tope de 15%, la mínima volatilidad posible es 9,42% |

**Lo que confirma que el modelo se comporta bien:**

- A más riesgo permitido, más retorno esperado. La relación es monótona, y un test lo verifica.
- Cuando el límite es estricto, entran los activos que diversifican de verdad: BIL (≈ caja), oro (correlación 0,14 con SPY) y bonos emergentes.
- Cuando el límite es holgado, el tope por activo es lo único que evita la concentración.

**Lo que me preocupa y diría en la entrevista:**

1. **El tope por activo hace más trabajo que el shrinkage.** Sin `max_weight` (o con 1,0) y con `risk_level=0.15`, el resultado es 63% VUG + 37% oro, igual que el Markowitz ingenuo. Con un 20% de shrinkage en las medias, el ranking de activos no cambia. En este universo, la diversificación la impone la restricción, no el estimador.
2. **Inestabilidad temporal.** Optimicé por separado la primera y la segunda mitad de la muestra (`risk_level=0.15`, `max_weight=0.15`):
   - Primera mitad: SPY, FTEC, QQQM, SOXX, VUG y FLIN al tope; casi nada de oro.
   - Segunda mitad: QQQM, FLCH, VUG, IAUM, XLY y BIL al tope; sale SOXX.

   Los pesos cambian mucho porque las medias de un año dicen poco del año siguiente. En producción, sin controles, esto genera rotación de cartera (costos de transacción).
3. **Sesgo de la ventana.** Dos años dominados por el rally de tecnología y del oro. El modelo "aprende" que esos activos rinden más, y no necesariamente seguirán haciéndolo.
4. **La volatilidad trata igual las subidas y las caídas,** y supone que la covarianza es estable. Abril de 2025 muestra que en crisis las correlaciones suben justo cuando más importan.

---

## 6. Qué haría con más tiempo (en orden de impacto)

1. **Aclarar `risk_level` con el equipo** y, si corresponde, soportar aversión al riesgo λ.
2. **Atacar la inestabilidad:** penalización por rotación respecto de la cartera actual (`γ·‖w − w₀‖₁`), Michaud resampling o retornos esperados de equilibrio (Black-Litterman sin views como prior).
3. **Validación fuera de muestra:** un backtest *walk-forward* con rebalanceo mensual que compare contra equal-weight, mínima varianza y 60/40. Un optimizador que no le gana a 1/N fuera de muestra no aporta (DeMiguel et al., 2009).
4. **`risk_metric=cvar`** como alternativa, para clientes sensibles a las colas.
5. **Ventana y ponderación de datos configurables:** pesos exponenciales (EWMA) para la covarianza.
6. **Producción:** lo descrito en `ARCHITECTURE.md` (async para universos grandes, caché, auditoría y versionado del modelo).

---

## 7. Preguntas probables y respuesta corta

**¿Por qué Markowitz si se sabe que funciona mal?**
Funciona mal con estimadores ingenuos y sin restricciones. Con shrinkage, long-only y tope por activo, es el estándar de la industria, es interpretable y es convexo. Y documenté cuándo deja de bastar (sección 5).

**¿Qué pasa si `risk_level` es muy bajo?**
Respondo 422 con la volatilidad mínima alcanzable. No entrego un portafolio que viole la restricción del cliente.

**¿Por qué no CVaR?**
Pide dos parámetros más que el enunciado no da, y con 500 días la cola tiene muy pocas observaciones. Lo agregaría como opción, sin cambiar el contrato.

**¿Cómo sabes que el óptimo es correcto?**
El problema es convexo, así que el óptimo es global. Además los tests verifican las restricciones (suma 1, tope, volatilidad ≤ límite), la monotonía riesgo-retorno y que, con medias iguales, el resultado coincide con la mínima varianza.

**¿Qué cambiarías para 5.000 activos?**
La covarianza Ledoit-Wolf sigue funcionando (y ahí importa más). Pasaría a un modelo de factores para Σ y movería el cálculo a workers asíncronos con caché por hash del input.

**¿El resultado es "bueno"?**
Es óptimo para la muestra, que no es lo mismo que bueno para el futuro. La prueba real es un backtest fuera de muestra contra benchmarks simples. Es lo primero que haría a continuación.
