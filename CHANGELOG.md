# Changelog

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y [SemVer](https://semver.org/lang/es/).

## [1.0.0] - 2026-12-19

### Agregado
- Endpoint `POST /optimize-portfolio` (multipart/form-data) con respuesta `optimal_portfolio`.
- Optimización media-varianza long-only con tope por activo y límite de volatilidad anualizada.
- Covarianza Ledoit-Wolf y retornos esperados con shrinkage James-Stein.
- Desempate lexicográfico por mínima varianza.
- Parámetro opcional `?details=true` con métricas del portafolio.
- Lectura tolerante del CSV: separador automático, formato largo, retornos en %, datos faltantes.
- Errores 422 explicativos para parámetros infactibles.
- Dockerfile, despliegue en Render, CI con lint, tipos, tests, cobertura y escaneo de imagen.
