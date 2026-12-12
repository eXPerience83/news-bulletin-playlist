# News Bulletin Playlist

[English](README.md) · [Español](README.es.md)

**Boletines de noticias actualizados automáticamente en Spotify desde tu propio servidor.**

[![Licencia MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.15-blue)](pyproject.toml)
[![Estado](https://img.shields.io/badge/status-pre--release-orange)](docs/RELEASE_CHANNELS.md)

Mantente al día sin tener que buscar el último boletín de cada emisora. Un único motor ligero mantiene varias playlists de distintos países e idiomas, compartiendo catálogos de fuentes y aplicando políticas editoriales y de reproducción configurables.

> **Software experimental en fase previa a la versión estable.** La línea de desarrollo actual es 0.3.0b1; Edge ya se ha utilizado en operación real, pero la aceptación estable sigue pendiente. Las funcionalidades descritas corresponden al código integrado, no necesariamente a todas las imágenes publicadas. Consulta los [canales de publicación](docs/RELEASE_CHANNELS.md) y el [roadmap vigente](https://github.com/eXPerience83/news-bulletin-playlist/issues/542).

## Escucha las noticias

Puedes escuchar las playlists públicas del proyecto sin instalar la aplicación.

| Playlist | Descripción |
| --- | --- |
| [![Carátula Noticias España](assets/covers/spotify/spain_spanish_news.jpg)](https://open.spotify.com/playlist/5wmefECbXP18I6o4DCur2w) | [**Noticias España**](https://open.spotify.com/playlist/5wmefECbXP18I6o4DCur2w) — boletines nacionales de España |
| [![Carátula Actualidad en profundidad](assets/covers/spotify/international_spanish_long_news.jpg)](https://open.spotify.com/playlist/0HrvxOBqYHSBwNpiZQeLOy) | [**Actualidad en profundidad · ES**](https://open.spotify.com/playlist/0HrvxOBqYHSBwNpiZQeLOy) — noticias y análisis internacionales en español |
| [![Carátula International News](assets/covers/spotify/international_english_news.jpg)](https://open.spotify.com/playlist/0lmtVEWVIgA8C0iobnohBh) | [**International News · EN**](https://open.spotify.com/playlist/0lmtVEWVIgA8C0iobnohBh) — boletines internacionales breves en inglés |
| [![Carátula Wiadomości międzynarodowe](assets/covers/spotify/international_polish_news.jpg)](https://open.spotify.com/playlist/4ctM8CugEdvNVXjrDwNcDX) | [**Wiadomości międzynarodowe · PL**](https://open.spotify.com/playlist/4ctM8CugEdvNVXjrDwNcDX) — noticias internacionales y del mundo en polaco |

Solo se incluyen destinos públicos confirmados. Actualiza ambos índices de idioma cuando cambie un destino público. Las carátulas son recursos incluidos en el proyecto, no una vista en directo de Spotify.

## Funcionalidades

- Un motor para múltiples playlists, con actualización compartida de fuentes y conciliación independiente de cada destino.
- Administración web de fuentes, playlists, plantillas propias, borradores y carátulas.
- Duración, retención, capacidad y selección de fuentes configurables por playlist.
- Orden cronológico predeterminado u opción de colocar primero el último boletín válido de cada fuente, seguido del histórico cronológico.
- Ordenación que tiene en cuenta las zonas horarias y las evidencias de edición, sin inventar precisión de minutos.
- JSON v1 de fuentes, ZIP v3 de playlists individuales, exportación de colecciones y exportación de configuración portable completa.
- Estado del motor, diagnósticos y exportación saneada de auditorías de fuentes en modo de solo lectura.
- Interfaz web adaptable, temas sistema/claro/oscuro clásico/oscuro verde y selección de inglés/español (traducción todavía en curso).
- Contenedor reforzado sin privilegios de root, persistencia local y sin descarga ni almacenamiento de audio.

## Interfaz web

La página de estado de solo lectura está en `/`. La administración protegida está en `/admin/`.

<!-- Añadir capturas reales revisadas de una instalación desechable antes de fusionar este borrador. Sin maquetas ni credenciales de producción. -->

## Primeros pasos

Para compilar localmente con Docker Compose, clona este repositorio y ejecuta desde su raíz:

```bash
docker compose up --build -d
docker compose ps
```

Abre [http://127.0.0.1:8788/](http://127.0.0.1:8788/). Esto inicia el servicio de estado y ejecución local, no un servicio Spotify ya configurado.

Una instalación nueva v11 no contiene fuentes instaladas ni destinos activos. Las fuentes y playlists de ejemplo son opcionales. Para configurar el servicio:

1. Configura la administración protegida y la aplicación Spotify siguiendo la [guía de despliegue](docs/DEPLOY_TRUENAS.md) y la [guía de autenticación LAN](docs/LAN_ADMIN_AUTH.md).
2. Importa expresamente las fuentes de ejemplo que quieras o añade fuentes compatibles.
3. Crea un borrador local o convierte un ejemplo; configura fuentes y políticas.
4. Conecta Spotify y activa expresamente la playlist. Guardar o importar un borrador no crea por sí solo un destino remoto.

Para TrueNAS, utiliza el [YAML de aplicación personalizada](deploy/truenas.yaml) y las [instrucciones de instalación](docs/DEPLOY_TRUENAS.md), no el catálogo Community.

**¿Actualizas una instalación existente?** v11 solo permite avanzar. Las instalaciones anteriores necesitan el puente histórico documentado; no se admite volver a una imagen antigua tras la migración. Consulta [portabilidad](docs/PORTABILITY.md) y el [procedimiento de incidentes de actualización](docs/V11_UPGRADE_INCIDENT_RUNBOOK.md). La configuración portable no sustituye una copia completa de /data, OAuth, historial, diarios ni vínculos con destinos remotos.

## Canales de contenedores

Paquete: [ghcr.io/experience83/news-bulletin-playlist](https://github.com/eXPerience83/news-bulletin-playlist/pkgs/container/news-bulletin-playlist).

| Canal | Finalidad |
| --- | --- |
| dev | Candidato de PR publicado expresamente |
| edge | Versiones de desarrollo integradas y revisadas; experimental |
| stable / latest | Versión estable exacta, solo tras promoción expresa |

Actualmente se publican imágenes para AMD64. Fusionar un PR o cambiar la versión del paquete no publica una imagen. Consulta los [canales](docs/RELEASE_CHANNELS.md) antes de elegir una etiqueta; la tabla describe su política, no garantiza la disponibilidad de una imagen estable.

## Cómo funciona

El motor detecta posibles cambios, actualiza los catálogos que lo necesitan, persiste los datos oficiales de episodios de Spotify, calcula localmente las playlists deseadas y concilia cada destino de forma segura. Los catálogos se reutilizan entre playlists. La API web oficial de Spotify es la autoridad para los datos de episodios y las operaciones sobre playlists; una cobertura de catálogo incompleta no debe autorizar una conciliación destructiva.

Consulta [arquitectura](docs/ARCHITECTURE.md), [selección de fuentes](docs/SOURCE_SELECTION.md) y [zonas horarias y ordenación](docs/TIMEZONES_AND_ORDERING.md).

## Acceso a Spotify e independencia editorial

El proyecto está orientado a la experimentación personal y no comercial con Spotify Development Mode. El acceso, los usuarios autorizados y las cuotas están sujetos a los requisitos de Spotify. La licencia del software no concede acceso a la API ni derechos de uso comercial.

**Importante:** el detector automático experimental observa los Embeds públicos de programas de Spotify mediante una representación interna no documentada. No se ha confirmado que dicho uso esté permitido y podría ser incompatible con sus condiciones. Un volumen reducido de peticiones no establece permiso. La API web oficial proporciona los datos autorizados de episodios y realiza las operaciones sobre playlists. La investigación de una alternativa soportada se sigue en [#297](https://github.com/eXPerience83/news-bulletin-playlist/issues/297).

Consulta las [modalidades de cuota](https://developer.spotify.com/documentation/web-api/concepts/quota-modes), [política de desarrolladores](https://developer.spotify.com/policy) y [condiciones de desarrolladores](https://developer.spotify.com/terms) de Spotify antes de utilizar el software. El proyecto no está afiliado ni respaldado por Spotify ni por ningún proveedor de noticias.

La inclusión y ordenación de noticias son independientes de pagos, patrocinios o donaciones. La inclusión garantizada y las posiciones de pago quedan fuera del diseño.

## Seguridad

Mantén la administración y las credenciales en loopback o una red privada de confianza, o utiliza el modo HTTPS/proxy inverso reforzado documentado. El HTTP en LAN no está cifrado; nunca expongas el puerto 8788 directamente a Internet. No subas contraseñas, tokens, datos privados ni archivos .env reales. OAuth utiliza Authorization Code + PKCE. El contenedor funciona sin root, con sistema de archivos raíz de solo lectura, capacidades retiradas y /data persistente.

## Documentación

| Guía | Finalidad |
| --- | --- |
| [Despliegue TrueNAS](docs/DEPLOY_TRUENAS.md) | Instalación y configuración |
| [Administración LAN](docs/LAN_ADMIN_AUTH.md) | Protección del acceso |
| [Portabilidad](docs/PORTABILITY.md) | Importación, exportación y migración |
| [Catálogo de fuentes](docs/SOURCE_CATALOG.md) | Fuentes de ejemplo y selección |
| [Plantillas de playlist](docs/CUSTOM_PLAYLIST_TEMPLATES.md) | Playlists propias |
| [Carátulas](docs/PLAYLIST_COVERS.md) | Arte y atribución |
| [Diagnósticos](docs/DIAGNOSTICS.md) | Evidencias y resolución de problemas |
| [Arquitectura](docs/ARCHITECTURE.md) | Contratos de motor y persistencia |
| [Canales de publicación](docs/RELEASE_CHANNELS.md) | Política de publicación y versiones |
| [Registro de cambios](CHANGELOG.md) | Cambios de producto y ejecución |

Las guías técnicas están principalmente en inglés.

## Desarrollo y roadmap

Desarrollo y CI utilizan Python 3.15. El paquete declara también Python 3.14 como límite inferior, que la CI actual no prueba de manera independiente.

```bash
python3.15 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
ruff check .
ruff format --check .
mypy src
pytest
```

Consulta [AGENTS.md](AGENTS.md) para las reglas de ingeniería y revisión. El [roadmap maestro #542](https://github.com/eXPerience83/news-bulletin-playlist/issues/542) recoge las prioridades y [#565](https://github.com/eXPerience83/news-bulletin-playlist/issues/565) la aceptación estable. Los hitos históricos no constituyen un segundo roadmap.

## Licencia

[Licencia MIT](LICENSE) — Copyright (c) 2026 Roberto Ribes.

Los nombres, logotipos, audio y metadatos de Spotify y de terceros están sujetos a sus respectivos derechos. La licencia del software no concede derechos sobre esos materiales.
