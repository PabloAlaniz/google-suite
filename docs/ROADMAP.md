# Roadmap - google-suite

**Actualizado:** 2026-10-22  
**Basado en:** [Análisis FODA](./FODA.md)

## 🎯 Versión actual: 0.6.x

Los sprints 1–13 (2026-10) cubrieron la estabilización y la expansión
planificadas para el primer semestre: CI dividida por paquete, gobernanza del
repo, endurecimiento de la API, resiliencia del core, Drive y Sheets
completos, el motor de GSpreadManager incorporado ([ADR 0001](adr/0001-incorporate-gspreadmanager.md)),
async (base + Sheets), Tasks, Contacts, sitio de docs, tests de integración e
imagen Docker más chica. 0.6.0 sumó las APIs de marketing en solo lectura
(Search Console, GA4 y Tag Manager).

---

## ✅ Estabilización (hecho)

- [x] **Tests ejecutables sin setup** - `uv sync` + `uv run pytest`; nombres de módulo únicos verificados
- [x] **Coverage en CI** - combinado entre paquetes, piso del 85%
- [x] **CHANGELOG** - automatizado con release-please (conventional commits)
- [x] **Drive completo** - share, trash/restore, copy, move, export, upload resumable; tests
- [x] **Sheets completo** - format, charts, pivots, add/del worksheet, protecciones, validaciones,
      formato condicional, upsert, modelos tipados, export (motor de GSpreadManager)
- [x] **CLI** - `drive upload`, `sheets read/write/export/import-csv/share`, `tasks`, `contacts`
- [x] **REST API**
  - [x] Request logging con X-Request-ID
  - [x] Errores RFC 9457 (problem+json)
  - [x] API key obligatoria por router (fail closed)
  - [x] Rate limiting de la API (`GSUITE_API_RATE_LIMIT`: 429 con `Retry-After`)
- [x] **Sitio de documentación** - MkDocs + referencia de la API generada de los docstrings
- [x] **Tests de integración** - opt-in contra una cuenta real (`tests/integration`)
- [ ] **Documentación de deploy**
  - [ ] Guía paso a paso de Cloud Run (hoy hay una sección en `api/README.md`)
  - [ ] Docker compose
  - [ ] Troubleshooting

---

## 📍 Expansión

### Nuevos módulos

- [x] **Google Tasks** (`gsuite_tasks`, REST `/tasks`, CLI `gsuite tasks`)
  - [x] CRUD de tareas (subtareas, mover, completar/reabrir, filtros por vencimiento)
  - [x] Listas de tareas
  - [ ] Sync con Calendar

- [x] **Google Contacts** (`gsuite_contacts` sobre People API, REST `/contacts`, CLI `gsuite contacts`)
  - [x] Listar, buscar, crear, actualizar (con etag) y borrar
  - [x] Sync incremental (`Contacts.sync`), lectura en lote (`get_many`)
  - [x] Grupos de contactos (SDK, REST `/contacts/groups`, CLI `gsuite contacts groups`, MCP)
  - [ ] Directorio de la organización (Workspace)

- [x] **APIs de marketing, solo lectura** (0.6.0: `gsuite_searchconsole`, `gsuite_analytics`,
      `gsuite_tagmanager`; REST `/searchconsole`, `/analytics`, `/tagmanager`; tools MCP)
  - [x] Search Console: sitios, search analytics, inspección de URL, sitemaps
  - [x] GA4: account summaries, properties, `runReport`, `runRealtimeReport`
  - [x] Tag Manager v2: cuentas, containers, workspaces, tags, triggers, variables, versiones
  - [x] Comandos de CLI (`gsuite searchconsole|analytics|tagmanager`) y referencia en el skill
  - [x] Tests de propiedades, fuzzing y tests de integración (opt-in, solo lectura)
  - [x] `SearchConsole.query_all` (pagina más allá de las 25000 filas; CLI `--all`)
  - [x] Modelos tipados (dataclasses con `raw`, en lugar de `dict`)

- [x] **Google Slides** (`gsuite_slides`, REST `/slides`, CLI `gsuite slides`, tools MCP)
  - [x] Crear y leer presentaciones (slides, texto, notas del orador, layouts)
  - [x] Batch atómico: slides, texto con estilo, formas, imágenes, tablas, gráficos de Sheets, fondos
  - [x] Templates: copiar y reemplazar texto e imágenes (`copy_from_template`)
  - [x] Notas del orador, thumbnails y export (PDF, PPTX, ODP)
  - [ ] `AsyncSlides`
  - [ ] Imágenes desde archivos locales (hoy solo URLs públicas)

- [ ] **Google Meet**
  - [ ] Crear y listar reuniones
  - [ ] Links de grabaciones

### Performance

- [x] **Async support** ([docs/ASYNC.md](./ASYNC.md))
  - [x] Base en `gsuite_core.aio` (httpx, reintentos y errores compartidos con sync)
  - [x] `AsyncSheets`
  - [x] `AsyncGmail`
  - [x] `AsyncCalendar`
  - [x] `AsyncDrive`

- [ ] **Notificaciones push** ([docs/PUSH.md](./PUSH.md))
  - [x] `Gmail.watch` / `stop_watch` (Pub/Sub), sync y async
  - [x] `Calendar.watch` / `stop_channel`, sync y async
  - [x] `Drive.get_start_page_token` / `changes` / `watch_changes` / `stop_channel`, sync y async
  - [ ] Receptor verificado e idempotente en la REST API (`/webhooks/*`), sobre
        [omniwebhook](https://github.com/PabloAlaniz/omniwebhook) (esquemas `google-channel` y
        `google-pubsub`, a partir de su 0.5.0)
  - [ ] Renovación de watches y estado por cuenta

- [ ] **Caching**
  - [x] Caché de lecturas de Sheets (`Sheets(auth, cache=True)`)
  - [ ] Caché de metadata de archivos de Drive

---

## 📍 Madurez

### Enterprise

- [ ] **Admin SDK** - usuarios, grupos, settings del dominio
- [x] **Multi-cuenta** - varias cuentas con nombre en un mismo token store
      (`GoogleAuth(user_id=...)`, `GSUITE_ACCOUNT`, `gsuite --account`, `gsuite auth list`,
      header `X-GSuite-Account` con allowlist `GSUITE_API_ACCOUNTS`); impersonation de
      service accounts (`from_service_account(..., subject=...)`)
  - [x] Tokens en el keyring del sistema operativo (`GSUITE_TOKEN_STORAGE=keyring`)
  - [x] Login aditivo (`gsuite auth login --add`)
  - [ ] Parámetro `account` en las tools del servidor MCP
  - [ ] Una API key por cuenta en la REST API

### v1.0

- [ ] API freeze
- [ ] Guía de migración desde 0.x
- [ ] Soporte de largo plazo

---

## 📝 Notas

- **Owner**: Pablo Alaniz
- **Repo**: https://github.com/PabloAlaniz/google-suite
- **Docs**: https://pabloalaniz.github.io/google-suite/
- **PyPI**: https://pypi.org/project/gsuite-sdk/
- **License**: MIT
