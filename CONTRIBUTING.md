# Guía de contribución

## Entorno

```bash
python -m venv .venv && source .venv/bin/activate
make install     # dependencias de desarrollo + hooks de git (pre-commit y commit-msg)
make check       # lint + tipos + tests: lo mismo que corre la CI
```

## Flujo de trabajo (GitHub Flow)

1. `main` siempre está desplegable y protegida: no se hace push directo (el hook `no-commit-to-branch` lo impide en local).
2. Cada cambio va en una rama corta desde `main`:

   | Prefijo | Uso | Ejemplo |
   |---|---|---|
   | `feat/` | Funcionalidad nueva | `feat/cvar-risk-metric` |
   | `fix/` | Corrección de un bug | `fix/nan-in-first-row` |
   | `docs/` | Solo documentación | `docs/architecture-diagram` |
   | `refactor/` | Cambio interno sin cambiar comportamiento | `refactor/split-estimators` |
   | `chore/` | Dependencias, CI, configuración | `chore/bump-cvxpy` |

3. Se abre un Pull Request con la plantilla completa. La CI (lint, tipos, tests con cobertura ≥ 85%, build y escaneo de la imagen Docker) tiene que pasar.
4. Al menos una aprobación de revisión antes de hacer merge.
5. Merge con **squash**: un PR = un commit en `main`, con mensaje en formato convencional.
6. Render despliega automáticamente cada commit en `main`.

## Mensajes de commit (Conventional Commits)

```
<tipo>(<alcance opcional>): <descripción en imperativo, minúscula, sin punto>

<cuerpo opcional: qué y por qué, no cómo>

<footer opcional: BREAKING CHANGE: ..., Closes #12>
```

Tipos: `feat`, `fix`, `docs`, `test`, `refactor`, `perf`, `chore`, `ci`, `build`.

Ejemplos:

```
feat(optimizer): add James-Stein shrinkage for expected returns
fix(data): drop rows where every ticker is NaN
docs: explain risk_level as annualized volatility
ci: add trivy scan for the docker image
```

El hook `commit-msg` rechaza mensajes que no sigan el formato.

## Versionado

[SemVer](https://semver.org/lang/es/) con tags `vMAJOR.MINOR.PATCH`, registrado en `CHANGELOG.md`:

- **MAJOR**: cambia el contrato de la API (request o response).
- **MINOR**: funcionalidad nueva compatible (ej. nuevo parámetro opcional).
- **PATCH**: correcciones.

Un cambio que modifica **el resultado numérico** de la optimización (otro estimador, otra tolerancia) se trata como al menos MINOR y se documenta en el PR, porque afecta a quien consume los pesos.

## Estándares de código

- Formato y lint con **ruff**; tipos con **mypy** (configuración en `pyproject.toml`).
- Toda lógica nueva lleva tests; los bugs se corrigen primero con un test que los reproduce.
- La lógica financiera (`app/optimizer.py`, `app/data.py`) no depende de FastAPI: se puede testear y reutilizar sola.
- No se suben secretos, archivos `.env` ni datos de clientes (`detect-private-key` y `.gitignore` ayudan, pero la responsabilidad es de quien hace el commit).
