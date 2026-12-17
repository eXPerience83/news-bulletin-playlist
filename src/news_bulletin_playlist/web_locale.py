"""Request-local interface translations; English remains the source and fallback."""

from __future__ import annotations

import html
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

LANGUAGE_LABELS = {"en": "English", "es": "Español"}
_CURRENT_LANGUAGE: ContextVar[str] = ContextVar("news_playlist_language", default="en")

_SPANISH = {
    "Theme": "Tema",
    "System": "Sistema",
    "Light": "Claro",
    "Dark classic": "Oscuro clásico",
    "Dark green": "Oscuro verde",
    "selected": "seleccionado",
    "Language": "Idioma",
    "Playlists": "Listas de reproducción",
    "Sources": "Emisoras",
    "Diagnostics": "Diagnósticos",
    "Settings": "Ajustes",
    "Spotify playlist exceeds 100 items: {count} reported at {time}. {state}.": (
        "La lista de Spotify supera los 100 elementos: {count} indicados a las {time}. {state}."
    ),
    "Cleanup pending": "Limpieza pendiente",
    "Cleanup attempted": "Limpieza intentada",
    "Cleanup blocked": "Limpieza bloqueada",
    "Playlist overflow status unavailable": "Estado de desbordamiento de la lista no disponible",
    "Manage installation-wide settings.": "Gestiona los ajustes generales de la instalación.",
    "Retention: {days} days · max {events} events": (
        "Retención: {days} días · máximo {events} eventos"
    ),
    "Clear diagnostic history": "Borrar historial de diagnósticos",
    "Cancel": "Cancelar",
    "Confirm the diagnostic history reset.": "Confirma el borrado del historial de diagnósticos.",
    (
        "This permanently removes all stored diagnostic events, regardless of current filters. "
        "Playlist and source data, settings, Spotify authorization and Docker logs are unchanged."
    ): (
        "Se eliminan definitivamente todos los eventos almacenados, independientemente de los "
        "filtros. Las listas, emisoras, ajustes, autorización de Spotify y logs de Docker "
        "no se modifican."
    ),
    "Download a sanitized ZIP first if you need to keep the history.": (
        "Descarga antes un ZIP sin datos sensibles si necesitas conservar el historial."
    ),
    "Diagnostic history cleared.": "Historial de diagnósticos borrado.",
    "Diagnostic history could not be cleared.": "No se pudo borrar el historial de diagnósticos.",
    "History cleared, but the audit event could not be recorded.": (
        "Historial borrado, pero no se pudo registrar el evento de auditoría."
    ),
    "Invalid diagnostic history confirmation": "Confirmación de borrado no válida",
    "Pause auto-refresh": "Pausar actualización automática",
    "Resume auto-refresh": "Reanudar actualización automática",
    "Last refreshed (browser time)": "Última actualización (hora del navegador)",
    "Refresh failed. Showing the last available events.": (
        "No se pudo actualizar. Se muestran los últimos eventos disponibles."
    ),
    "Session unavailable. Reload diagnostics to continue.": (
        "Sesión no disponible. Recarga los diagnósticos para continuar."
    ),
    "Reload diagnostics": "Recargar diagnósticos",
    "Container logs remain separate in TrueNAS View Logs.": (
        "Los registros del contenedor se consultan por separado en TrueNAS View Logs."
    ),
    "Administration": "Administración",
    "Logout": "Cerrar sesión",
    "Status": "Estado",
    "Return to read-only status": "Volver al estado de solo lectura",
    "Authenticated operator area": "Área de administración autenticada",
    "News Bulletin Playlists administration": "Administración de News Bulletin Playlists",
    "News Bulletin Playlists status": "Estado de News Bulletin Playlists",
    (
        "Spanish translation is in progress. Some administration controls and messages remain in "
        "English."
    ): (
        "La traducción al español está en curso. Algunos controles y mensajes de administración "
        "siguen en inglés."
    ),
    (
        "Manage which playlists are published, which sources feed each one and the current "
        "duration policy."
    ): (
        "Gestiona qué listas se publican, qué emisoras alimentan cada una y la política "
        "de duración vigente."
    ),
    ("Inspect the broadcasters and Spotify-first news sources available to playlist policies."): (
        "Consulta las emisoras y fuentes de noticias de Spotify disponibles para las políticas "
        "de las listas."
    ),
    (
        "Inspect sanitized operational events, Spotify request aggregates and exportable "
        "diagnostic evidence."
    ): (
        "Consulta los eventos operativos sin datos sensibles, las estadísticas de peticiones "
        "a Spotify y las evidencias de diagnóstico exportables."
    ),
    "LAN development mode.": "Modo de desarrollo en red local.",
    (
        "Credentials and authenticated session traffic use local HTTP without TLS in this "
        "deployment. Keep port 8788 only on a trusted private network and never expose it to the "
        "Internet."
    ): (
        "En esta instalación, las credenciales y el tráfico de sesiones autenticadas usan HTTP "
        "local sin TLS. Mantén el puerto 8788 únicamente en una red privada de confianza y "
        "nunca lo expongas a Internet."
    ),
    "Connect Spotify": "Conectar Spotify",
    "Reconnect Spotify": "Volver a conectar Spotify",
    "Startup inspection hold: Spotify writes are suspended": (
        "Inspección de inicio: las escrituras en Spotify están suspendidas"
    ),
    (
        "The original playlists and source policies can be inspected here. "
        "The scheduler is not running, Admin write forms and OAuth callback are blocked, "
        "and healthz only reports service health, not production readiness. "
        "Release requires an exact v11 SHA-256 confirmation using the CLI "
        "and a normal process restart. No Spotify write was authorized by migration."
    ): (
        "Aquí puedes inspeccionar las listas originales y las políticas de las emisoras. "
        "El planificador está detenido, los formularios de escritura de Administración y la "
        "ruta de retorno de OAuth están bloqueados, y healthz solo indica la salud del servicio, "
        "no que esté listo para producción. La liberación requiere confirmar el SHA-256 exacto de "
        "v11 mediante CLI y reiniciar el proceso normalmente. La migración no ha autorizado "
        "ninguna escritura en Spotify."
    ),
    "Custom playlist drafts require repair": "Hay borradores de listas que necesitan reparación",
    (
        "One or more saved local drafts are invalid. Their original data is "
        "preserved; affected playlist destinations are suspended without "
        "modifying Spotify. Other validated playlists remain available. "
        "Back up /data/managed-state-v11.json and its associated data before "
        "repairing this state."
    ): (
        "Uno o más borradores locales guardados no son válidos. Se conservan sus datos "
        "originales; los destinos de las listas afectadas quedan suspendidos sin modificar "
        "Spotify. Las demás listas validadas siguen disponibles. Haz una copia de seguridad "
        "de /data/managed-state-v11.json y sus datos asociados antes de reparar este estado."
    ),
    "Published": "Publicadas",
    "Active playlists": "Listas activas",
    "Local drafts": "Borradores locales",
    "My playlists": "Mis listas",
    "Not installed": "No instaladas",
    "Playlist examples": "Ejemplos de listas",
    "Templates": "Plantillas",
    "Available playlists": "Listas disponibles",
    "Import playlist ZIP": "Importar ZIP de lista",
    "Export playlists and configuration": "Exportar listas y configuración",
    "No cycle data": "Sin datos del ciclo",
    "Failed — see Diagnostics": "Error — consulta Diagnósticos",
    "Active": "Activa",
    "Paused": "En pausa",
    "unknown": "desconocido",
    "Last cycle: applied {applied} · desired {desired}": (
        "Último ciclo: aplicados {applied} · deseados {desired}"
    ),
    "Suspended — invalid template": "Suspendida — plantilla no válida",
    "Open unchanged Spotify playlist": "Abrir la lista de Spotify sin modificar",
    "{sources} assigned sources · {hours} h retention · max {max} episodes": (
        "{sources} emisoras asignadas · {hours} h de retención · máx. {max} episodios"
    ),
    "Playback order": "Orden de reproducción",
    "Latest eligible bulletin per source first": "Último boletín válido de cada emisora primero",
    "Newest edition first": "Edición más reciente primero",
    "Default — newest edition first": "Predeterminado — edición más reciente primero",
    "Open in Spotify": "Abrir en Spotify",
    "Edit playlist settings": "Editar configuración de la lista",
    "Spotify management": "Gestión de Spotify",
    "Save playlist": "Guardar lista",
    "Apply Spotify metadata & cover": "Aplicar metadatos y portada en Spotify",
    "Stop managing (keep Spotify playlist)": "Dejar de gestionar (conservar la lista en Spotify)",
    "Name": "Nombre",
    "Description": "Descripción",
    "Minimum duration · minutes": "Duración mínima · minutos",
    "Maximum duration · minutes": "Duración máxima · minutos",
    "Inactive assignments": "Asignaciones inactivas",
    "Save playback order": "Guardar orden de reproducción",
    (
        "Reconciliation and administrative changes are blocked until the saved "
        "template is repaired. The Spotify destination remains untouched."
    ): (
        "La reconciliación y los cambios de administración están bloqueados hasta reparar "
        "la plantilla guardada. El destino de Spotify permanece intacto."
    ),
    "Spotify metadata/cover sync is independent from bulletin policy changes.": (
        "La sincronización de metadatos y portada de Spotify es independiente de los "
        "cambios en la política de boletines."
    ),
    "Playback order: {label}. Changes locked during startup inspection.": (
        "Orden de reproducción: {label}. Cambios bloqueados durante la inspección de inicio."
    ),
    "Saved template": "Plantilla guardada",
    "Connect Spotify before activation.": "Conecta Spotify antes de activar la lista.",
    "Create Spotify playlist": "Crear lista en Spotify",
    "Cover · choose a bundled design (or upload your own after saving the draft)": (
        "Portada · elige un diseño incluido o sube el tuyo después de guardar el borrador"
    ),
    "Retention · hours": "Retención · horas",
    "Maximum episodes": "Máximo de episodios",
    "Languages · comma-separated tags (optional)": (
        "Idiomas · etiquetas separadas por comas (opcional)"
    ),
    "Countries · comma-separated ISO codes (optional)": (
        "Países · códigos ISO separados por comas (opcional)"
    ),
    "Hide draft from future activation choices": (
        "Ocultar borrador de futuras opciones de activación"
    ),
    "Local draft only. No Spotify destination is created, changed or removed.": (
        "Solo borrador local. No se crea, modifica ni elimina ningún destino de Spotify."
    ),
    "Create new playlist draft": "Crear borrador de lista",
    "Save local draft": "Guardar borrador local",
    "Hidden": "Oculto",
    "Draft": "Borrador",
    "Local ID": "ID local",
    "Edit draft settings": "Editar configuración del borrador",
    "Draft management and publishing": "Gestión y publicación del borrador",
    "Delete local draft": "Eliminar borrador local",
    "Save draft changes": "Guardar cambios del borrador",
    "This draft already has a managed Spotify destination.": (
        "Este borrador ya tiene un destino gestionado en Spotify."
    ),
    "Unhide and save this draft before publishing.": (
        "Muestra y guarda este borrador antes de publicarlo."
    ),
    "Resolve pending Spotify creation first.": "Resuelve primero la creación pendiente en Spotify.",
    "Enable or unassign inactive sources before publishing.": (
        "Activa o desasigna las emisoras inactivas antes de publicar."
    ),
    "Connect Spotify before publishing this draft.": (
        "Conecta Spotify antes de publicar este borrador."
    ),
    "Create Spotify playlist from draft": "Crear lista en Spotify a partir del borrador",
    "Link existing Spotify playlist (paused)": "Vincular lista existente de Spotify (en pausa)",
    "Cannot delete while a managed playlist or pending creation uses this draft.": (
        "No se puede eliminar mientras una lista gestionada o una creación pendiente use este "
        "borrador."
    ),
    (
        "I confirm that this creates a NEW Spotify playlist. It will NOT recover or overwrite "
        "the original Spotify destination."
    ): (
        "Confirmo que esto crea una NUEVA lista en Spotify. NO recuperará ni sobrescribirá el "
        "destino original de Spotify."
    ),
    (
        "Creates a public Spotify playlist with initial project attribution; attempts to upload "
        "the selected cover once. Later image changes require the separate Apply Spotify "
        "metadata & cover action."
    ): (
        "Crea una lista pública en Spotify con la atribución inicial del proyecto e intenta "
        "subir la portada seleccionada una vez. Los cambios de imagen posteriores requieren la "
        "acción independiente Aplicar metadatos y portada en Spotify."
    ),
    "Existing Spotify playlist ID (22 characters; enter manually)": (
        "ID de la lista existente en Spotify (22 caracteres; introducir manualmente)"
    ),
    (
        "I have checked this existing Spotify playlist ID. Verify ownership and matching "
        "playlist name, then link it locally PAUSED. Do not create a new playlist or change "
        "anything in Spotify."
    ): (
        "He comprobado el ID de esta lista existente en Spotify. Verifica la titularidad y que "
        "coincida el nombre de la lista; después vincúlala localmente EN PAUSA. No crees una "
        "lista nueva ni modifiques nada en Spotify."
    ),
    (
        "If selecting a non-inherited order, accept the forward-only overlay schema v11 change. "
        "Older images require a compatible backup to roll back."
    ): (
        "Si eliges un orden no heredado, acepta el cambio de esquema de configuración v11, que "
        "solo permite avanzar. Para volver a imágenes anteriores se necesita una copia de "
        "seguridad compatible."
    ),
    "Applies only to this managed playlist at its next authoritative reconciliation.": (
        "Se aplica solo a esta lista gestionada en su próxima reconciliación autoritativa."
    ),
    "Applies to future activation of this draft, not its existing managed playlist.": (
        "Se aplica a la futura activación de este borrador, no a su lista gestionada existente."
    ),
    (
        "One latest eligible unique bulletin per source, then newest remaining editions. The "
        "episode cap still applies; incomplete catalogues cannot safely reorder existing items. "
        "Disable shuffle and custom sorting in Spotify to hear this order."
    ): (
        "Primero, un boletín único válido más reciente por emisora; después, las ediciones "
        "restantes más recientes. Se mantiene el límite de episodios; los catálogos incompletos "
        "no permiten reordenar con seguridad los elementos existentes. Desactiva la reproducción "
        "aleatoria y la ordenación personalizada en Spotify para escuchar este orden."
    ),
    (
        "Historical precision in seconds is preserved for each bound whose displayed minutes are "
        "unchanged. Changing minutes sets an exact whole-minute bound."
    ): (
        "Se conserva la precisión histórica en segundos de cada límite cuyos minutos mostrados "
        "no cambien. Si cambias los minutos, se establece un límite exacto en minutos enteros."
    ),
    (
        "Disabled sources contribute no episodes. They return automatically when re-enabled. "
        "Keep checked to retain the assignment; uncheck to permanently unassign."
    ): (
        "Las emisoras desactivadas no aportan episodios. Vuelven automáticamente al reactivarse. "
        "Mantén la casilla marcada para conservar la asignación; desmárcala para eliminarla "
        "permanentemente."
    ),
    (
        "This playlist has no enabled sources and remains paused; its Spotify destination is "
        "preserved. Enable an assigned source or select another enabled source before activating "
        "it."
    ): (
        "Esta lista no tiene emisoras activadas y permanece en pausa; se conserva su destino de "
        "Spotify. Activa una emisora asignada o selecciona otra emisora activa antes de activar "
        "la lista."
    ),
    "Episodes outside this inclusive range are omitted from this playlist only.": (
        "Los episodios fuera de este intervalo inclusivo se omiten únicamente de esta lista."
    ),
    "Selected cover (local only; apply to Spotify separately)": (
        "Portada seleccionada (solo local; aplicar a Spotify por separado)"
    ),
    (
        "Cover selection and uploads are locked during startup inspection. "
        "The existing Spotify cover is unchanged."
    ): (
        "La selección y subida de portadas están bloqueadas durante la inspección de inicio. "
        "La portada existente en Spotify no cambia."
    ),
    (
        "This upload only changes the selected local cover. Apply Spotify metadata "
        "& cover separately to update the published playlist."
    ): (
        "Esta subida solo cambia la portada local seleccionada. Usa la acción independiente "
        "Aplicar metadatos y portada en Spotify para actualizar la lista publicada."
    ),
    "This saves the custom image locally; it does not contact Spotify.": (
        "Guarda la imagen personalizada localmente; no contacta con Spotify."
    ),
    "My cover image · JPEG or PNG (max 2 MiB)": "Mi portada · JPEG o PNG (máx. 2 MiB)",
    "Upload and select custom cover": "Subir y seleccionar portada personalizada",
    (
        "The server allows {local_limit} Unicode characters in local descriptions. "
        "To apply Spotify metadata with project attribution, use at most {spotify_limit} "
        "characters. Longer descriptions stay saved locally; shorten them before syncing "
        "metadata. Cover upload is independent."
    ): (
        "El servidor admite {local_limit} caracteres Unicode en las descripciones locales. "
        "Para aplicar metadatos de Spotify con atribución al proyecto, usa como máximo "
        "{spotify_limit} caracteres. Las descripciones más largas se guardan localmente; "
        "acórtalas antes de sincronizar los metadatos. La subida de portada es independiente."
    ),
    "News Bulletin Playlist attribution enabled": "Atribución a News Bulletin Playlist activada",
    (
        "The official app includes project attribution when Spotify metadata is explicitly "
        "applied. Saving this form does not update Spotify; a failed metadata sync does not "
        "mean it was applied."
    ): (
        "La aplicación oficial incluye la atribución al proyecto cuando se aplican los "
        "metadatos de Spotify explícitamente. Guardar este formulario no actualiza Spotify; "
        "un fallo de sincronización de metadatos no confirma que se hayan aplicado."
    ),
    "Download source preset (JSON)": "Descargar preajuste de emisora (JSON)",
    "Import sources": "Importar emisoras",
    "Import required source presets first, then return here:": (
        "Importa primero los preajustes de emisoras necesarios y vuelve aquí:"
    ),
    "Enable these installed sources before creating the draft:": (
        "Activa estas emisoras instaladas antes de crear el borrador:"
    ),
    "Already saved as a local draft. Edit it under My playlists.": (
        "Ya está guardado como borrador local. Edítalo en Mis listas."
    ),
    "Create local draft from example": "Crear borrador local a partir del ejemplo",
    "Bundled example": "Ejemplo incluido",
    "Duration: {minimum}–{maximum} seconds; retention: {hours} hours; max episodes: {count}.": (
        "Duración: {minimum}–{maximum} segundos; retención: {hours} horas; máx. episodios: {count}."
    ),
    "News Bulletin · Custom (default)": "News Bulletin · Personalizada (predeterminada)",
    "My uploaded image": "Mi imagen subida",
    "Export all ZIP v3": "Exportar todo en ZIP v3",
    "Export configuration": "Exportar configuración",
    (
        "Configuration ZIP includes all owner templates, sources, playlists, drafts and "
        "their artwork. It excludes Spotify destination links and operational history."
    ): (
        "El ZIP de configuración incluye todas las plantillas, emisoras, listas y borradores "
        "del propietario, con sus portadas. Excluye los vínculos a destinos de Spotify y el "
        "historial operativo."
    ),
    (
        "The collection contains managed playlists and drafts, not a complete installation "
        "backup. Unreferenced owner templates and sources are not included."
    ): (
        "La colección contiene listas gestionadas y borradores, no una copia de seguridad "
        "completa de la instalación. No incluye plantillas ni emisoras del propietario sin "
        "referencias."
    ),
    "Prepare portable export identity": "Preparar identidad para exportación portable",
    "Export complete ZIP v3": "Exportar ZIP v3 completo",
    "Local draft import; no Spotify calls. Publishing later is a separate opt-in.": (
        "Importación de borrador local, sin llamadas a Spotify. Publicar después requiere "
        "una acción independiente y voluntaria."
    ),
    "Startup inspection hold is active. Playlist imports and Spotify writes are locked.": (
        "La inspección de inicio está activa. Las importaciones de listas y las escrituras "
        "en Spotify están bloqueadas."
    ),
    (
        "Includes playback order and supports both linked and standalone drafts. "
        "Maximum 2 MiB; preview is read-only."
    ): (
        "Incluye el orden de reproducción y admite borradores vinculados e independientes. "
        "Máximo 2 MiB; la vista previa es de solo lectura."
    ),
    (
        "ZIP v1/v2 exports require the previous compatible release for offline conversion. "
        "Source JSON v1 and complete configuration ZIP are separate formats."
    ): (
        "Las exportaciones ZIP v1/v2 requieren la versión compatible anterior para convertirlas "
        "sin conexión. El JSON v1 de emisoras y el ZIP de configuración completa son formatos "
        "distintos."
    ),
    "Import complete playlist ZIP v3": "Importar ZIP v3 completo de lista",
    "ZIP v3 package": "Paquete ZIP v3",
    "Preview ZIP v3": "Vista previa de ZIP v3",
    (
        "Adopt managed-state v9. Older images cannot read this state; rollback may require "
        "restoring a compatible complete backup."
    ): (
        "Adopta managed-state v9. Las imágenes anteriores no pueden leer este estado; volver "
        "atrás puede requerir restaurar una copia de seguridad completa compatible."
    ),
    "Prepare a persistent UUIDv4 for {kind}": "Preparar un UUIDv4 persistente para {kind}",
    (
        "This writes local configuration only. It does not change Spotify. A portable ZIP is not "
        "a production backup."
    ): (
        "Esto solo escribe la configuración local. No modifica Spotify. Un ZIP portable no es "
        "una copia de seguridad de producción."
    ),
    "Confirm identity preparation": "Confirmar preparación de identidad",
    "Prepare identity": "Preparar identidad",
    "Portable playlist identity": "Identidad portable de la lista",
    "Identity preparation is separate from downloading configuration.": (
        "La preparación de identidad es independiente de la descarga de configuración."
    ),
    (
        "This import explicitly adopts managed-state v{schema} (including v9 UUID identities). "
        "Older images, including v9, cannot read v{schema}. Rollback may require restoring a "
        "compatible complete backup. A portable ZIP is not a production backup."
    ): (
        "Esta importación adopta explícitamente managed-state v{schema} (incluidas las "
        "identidades UUID de v9). Las imágenes anteriores, incluida v9, no pueden leer "
        "v{schema}. Volver atrás puede requerir restaurar una copia de seguridad completa "
        "compatible. Un ZIP portable no es una copia de seguridad de producción."
    ),
    "I accept the v{schema} compatibility and backup requirement.": (
        "Acepto el requisito de compatibilidad y copia de seguridad de v{schema}."
    ),
    "Confirm import as a local draft only": "Confirmar importación solo como borrador local",
    "Apply import": "Aplicar importación",
    (
        "JPEG verified byte for byte; a durable content-addressed copy will be prepared before "
        "the state commit. Imported drafts retain exact seconds, exceptions and provenance. "
        "Publishing later requires explicit confirmation to create a NEW Spotify playlist. The "
        "original Spotify destination is never restored automatically."
    ): (
        "JPEG verificado byte a byte; antes de guardar el estado se preparará una copia duradera "
        "identificada por su contenido. Los borradores importados conservan segundos exactos, "
        "excepciones y procedencia. Publicar después requiere confirmación explícita para crear "
        "una NUEVA lista en Spotify. El destino original de Spotify nunca se restaura "
        "automáticamente."
    ),
    "Cancel import": "Cancelar importación",
    "Review playlist import": "Revisar importación de lista",
    "Preview is read-only. Existing configuration is never overwritten.": (
        "La vista previa es de solo lectura. Nunca se sobrescribe la configuración existente."
    ),
    (
        "This import promotes the local managed overlay to schema v{schema}. Older images cannot "
        "read it and ZIP does not restore full production state. Confirm this forward-only "
        "compatibility change before importing."
    ): (
        "Esta importación eleva el esquema de configuración local a v{schema}. Las imágenes "
        "anteriores no pueden leerlo y el ZIP no restaura el estado completo de producción. "
        "Confirma este cambio de compatibilidad unidireccional antes de importar."
    ),
    "I accept the local schema v{schema} compatibility change.": (
        "Acepto el cambio de compatibilidad del esquema local v{schema}."
    ),
    (
        "I confirm installation of these local owner sources, full template and editable draft. "
        "No Spotify destination will be created or linked."
    ): (
        "Confirmo la instalación de estas emisoras locales del propietario, la plantilla "
        "completa y el borrador editable. No se creará ni vinculará ningún destino de Spotify."
    ),
    "Apply offline ZIP v{version} import": "Aplicar importación ZIP v{version} sin conexión",
    (
        "The current playlist settings become an editable local draft. The full separate owner "
        "template, including unassigned sources and dormant duration exceptions, will be "
        "retained. No Spotify destination ID, OAuth or episodes are imported."
    ): (
        "La configuración actual de la lista se convierte en un borrador local editable. Se "
        "conserva la plantilla completa e independiente del propietario, incluidas las emisoras "
        "no asignadas y las excepciones de duración inactivas. No se importan IDs de destino de "
        "Spotify, OAuth ni episodios."
    ),
    "Read-only comparison; apply is a separate local-only confirmation.": (
        "Comparación de solo lectura; aplicar requiere una confirmación independiente y solo local."
    ),
    "Import cancelled": "Importación cancelada",
    "No configuration was installed.": "No se ha instalado ninguna configuración.",
    "Created local draft {id} and {count} sources.": (
        "Se ha creado el borrador local {id} y {count} emisoras."
    ),
    "Reused {id}. No configuration or artwork was written.": (
        "Se ha reutilizado {id}. No se ha escrito configuración ni portada."
    ),
    (
        "Save reported a durability error; readback confirms the complete state is "
        "present. No retry was attempted. Check storage health."
    ): (
        "El guardado notificó un error de persistencia; la lectura posterior confirma "
        "que el estado completo está presente. No se ha reintentado. Comprueba el "
        "estado del almacenamiento."
    ),
    "Edit local draft": "Editar borrador local",
    "Playlist import complete": "Importación de lista completada",
    "Back to playlists": "Volver a las listas",
    "Playlist import result": "Resultado de importación de lista",
    "Local drafts only; Spotify is unchanged until explicitly published.": (
        "Solo borradores locales; Spotify no cambia hasta que se publiquen explícitamente."
    ),
    "ZIP v{version} import cancelled": "Importación ZIP v{version} cancelada",
    "ZIP v{version} offline import complete": "Importación ZIP v{version} sin conexión completada",
    (
        "A durability error occurred after publication; readback confirms the complete "
        "owner inventory and current draft. No blind retry was performed. Inspect storage "
        "health."
    ): (
        "Se produjo un error de persistencia tras guardar; la lectura posterior confirma "
        "el inventario completo del propietario y el borrador actual. No se ha reintentado "
        "a ciegas. Comprueba el estado del almacenamiento."
    ),
    (
        "Spotify was not contacted, created, linked or enabled. "
        "Review the local draft before any separate activation."
    ): (
        "No se ha contactado con Spotify ni se ha creado, vinculado o activado ningún destino. "
        "Revisa el borrador local antes de activarlo por separado."
    ),
    "Owner template": "Plantilla del propietario",
    "Current draft": "Borrador actual",
    "{count} new sources.": "{count} emisoras nuevas.",
    "ZIP v3 import result": "Resultado de importación ZIP v3",
    "Owner configuration was imported offline; Spotify is unchanged.": (
        "La configuración del propietario se ha importado sin conexión; Spotify no ha cambiado."
    ),
    "Ordered source IDs · one per line": "IDs de emisoras en orden · uno por línea",
    "Countries · comma separated": "Países · separados por comas",
    "Languages · comma separated": "Idiomas · separados por comas",
    "Retention hours": "Horas de retención",
    "Minimum seconds": "Mínimo de segundos",
    "Maximum seconds": "Máximo de segundos",
    "Duration exceptions · strict JSON": "Excepciones de duración · JSON estricto",
    "Hide draft": "Ocultar borrador",
    (
        "Exact seconds and exception selectors are preserved. Removing a referenced source "
        "requires explicitly editing its exceptions. Use the existing cover upload to replace "
        "artwork. Imported origin observations and attribution remain recorded below."
    ): (
        "Se conservan los segundos exactos y los selectores de excepciones. Eliminar una "
        "emisora referenciada requiere editar explícitamente sus excepciones. Usa la subida "
        "de portadas existente para sustituir la imagen. Las observaciones de origen y la "
        "atribución importadas siguen registradas a continuación."
    ),
    "Original provenance (inert, never activation instructions)": (
        "Procedencia original (informativa, nunca instrucciones de activación)"
    ),
    "Save imported draft": "Guardar borrador importado",
    (
        "Source decisions below show the effective local configuration when Keep local is "
        "selected. UUID comparison is calculated using those local IDs and configurations."
    ): (
        "Las decisiones sobre emisoras muestran la configuración local efectiva al seleccionar "
        "Conservar configuración local. La comparación de UUID se calcula con esos IDs y "
        "configuraciones locales."
    ),
    "Complete imported playlist configuration and attribution": (
        "Configuración completa y atribución de la lista importada"
    ),
    "Imported source": "Emisora importada",
    "Show": "Programa",
    "Comparison": "Comparación",
    (
        "{count} source(s) will be installed. Other identical owner sources may be reused. "
        "Differing capabilities or unowned overlaps block the whole import."
    ): (
        "Se instalarán {count} emisoras. Se podrán reutilizar otras emisoras idénticas del "
        "propietario. Las capacidades distintas o las coincidencias con emisoras ajenas bloquean "
        "toda la importación."
    ),
    "{sources} default sources and {exceptions} complete duration exceptions.": (
        "{sources} emisoras predeterminadas y {exceptions} excepciones de duración completas."
    ),
    "Preview": "Vista previa",
    "Incoming ID": "ID entrante",
    "Spotify show": "Programa de Spotify",
    "Decision": "Decisión",
    "Differences": "Diferencias",
    "Current selected source IDs": "IDs de emisoras seleccionadas actualmente",
    "Exact incoming playlist configuration": "Configuración exacta de la lista entrante",
    "Complete owner template, including dormant selectors and DST fold": (
        "Plantilla completa del propietario, con selectores inactivos y DST fold"
    ),
    "Original template artwork attribution": "Atribución original de la portada de la plantilla",
    "Review complete ZIP v3 import": "Revisar importación ZIP v3 completa",
    "Imported definition": "Definición importada",
    "Conflict decision": "Decisión ante el conflicto",
    "Keep local configuration": "Conservar configuración local",
    "incoming": "entrante",
    "local": "local",
    "Not available": "No disponible",
    "Unsupported or conflicting source definitions require operator review": (
        "Las definiciones de emisoras no compatibles o en conflicto requieren revisión del "
        "operador."
    ),
    (
        "ZIP v3 source reuse requires exact existing owner capability records and no pending "
        "provisioning"
    ): (
        "La reutilización de emisoras en ZIP v3 exige registros de capacidades del propietario "
        "idénticos y que no haya aprovisionamiento pendiente."
    ),
    "Portable identity already exists; do not overwrite a restored playlist": (
        "La identidad portable ya existe; no se debe sobrescribir una lista restaurada."
    ),
    "Ready for confirmed offline owner-template and current-draft installation": (
        "Todo listo para confirmar la instalación sin conexión de la plantilla del propietario y "
        "el borrador actual."
    ),
    "Unsupported capabilities block the entire package": (
        "Las capacidades no compatibles bloquean todo el paquete."
    ),
    "UUID is reserved by a quarantined draft; repair it before importing": (
        "El UUID está reservado por un borrador en cuarentena; repáralo antes de importar."
    ),
    "UUID belongs to a managed playlist; no duplicate draft can be installed": (
        "El UUID pertenece a una lista gestionada; no se puede instalar un borrador duplicado."
    ),
    "Standalone ZIP v3 UUID belongs to a linked owner-template draft": (
        "El UUID del ZIP v3 independiente pertenece a un borrador vinculado a una plantilla del "
        "propietario."
    ),
    "UUID exists with different effective configuration or artwork": (
        "El UUID ya existe con una configuración efectiva o portada diferente."
    ),
    "Existing UUID and effective configuration are identical; no writes": (
        "El UUID existente y la configuración efectiva son idénticos; no se realizará ninguna "
        "escritura."
    ),
    "Create an editable local draft; a NEW Spotify destination needs explicit activation": (
        "Crear un borrador local editable; un NUEVO destino de Spotify requiere activación "
        "explícita."
    ),
    "No managed playlists yet.": "Todavía no hay listas gestionadas.",
    "Resolve the pending playlist creation before activating another template.": (
        "Resuelve la creación de lista pendiente antes de activar otra plantilla."
    ),
    "No additional playlist templates are available.": (
        "No hay más plantillas de listas disponibles."
    ),
    "No custom playlist drafts yet.": "Todavía no hay borradores de listas personalizadas.",
    "Spotify authorization: {state}": "Autorización de Spotify: {state}",
    (
        "Each playlist keeps its own source selection and duration range. A source shared by "
        "several playlists is still fetched only once per engine cycle."
    ): (
        "Cada lista conserva su propia selección de emisoras y su intervalo de duración. Si "
        "varias listas comparten una emisora, se consulta una sola vez por ciclo del motor."
    ),
    (
        "Save and edit your own playlist templates here. Draft changes stay under /data and do "
        "not call Spotify. Publishing a draft will be a separate action."
    ): (
        "Guarda y edita aquí tus propias plantillas de listas. Los cambios de borradores se "
        "conservan en /data y no realizan llamadas a Spotify. Publicar un borrador es una acción "
        "independiente."
    ),
    (
        "Choose an example to create a local draft only. Sources must first be imported "
        "separately from their JSON presets. No Spotify destination is created."
    ): (
        "Elige un ejemplo para crear únicamente un borrador local. Antes debes importar las "
        "emisoras por separado desde sus preajustes JSON. No se crea ningún destino de Spotify."
    ),
    "Browse optional examples ({count})": "Ver ejemplos opcionales ({count})",
    "Review saved defaults before creating a Spotify playlist.": (
        "Revisa los valores guardados antes de crear una lista en Spotify."
    ),
    "Browse available templates ({count})": "Ver plantillas disponibles ({count})",
    "Installation-owned templates": "Plantillas propias de la instalación",
    (
        "Edit saved defaults locally. IDs, assigned source order, inactive duration exceptions "
        "and artwork references stay intact."
    ): (
        "Edita los valores guardados localmente. Se conservan los ID, el orden de las emisoras "
        "asignadas, las excepciones de duración inactivas y las referencias de portadas."
    ),
    "Export owner inventory": "Exportar inventario propio",
    (
        "Includes all saved owner templates, sources and template artwork, including unused "
        "records. Does not include playlists or operational history."
    ): (
        "Incluye todas las plantillas propias, emisoras y portadas guardadas, incluso los "
        "registros sin utilizar. No incluye listas de reproducción ni historial operativo."
    ),
    "Manage saved owner templates": "Gestionar plantillas propias guardadas",
    "Delete this unused installation-owned template": "Eliminar esta plantilla propia sin utilizar",
    "Delete owner template": "Eliminar plantilla propia",
    "Deletion is blocked while referenced or quarantined.": (
        "La eliminación está bloqueada mientras existan referencias o esté en cuarentena."
    ),
    "Edit owner template": "Editar plantilla propia",
    "sources": "emisoras",
    "retained exceptions": "excepciones conservadas",
    "Minimum duration (seconds)": "Duración mínima (segundos)",
    "Maximum duration (seconds)": "Duración máxima (segundos)",
    "Save owner template": "Guardar plantilla propia",
    (
        "Repair is disabled while a published destination or pending provisioning references "
        "unresolved custom state. Preserve the backup and restore or repair the file with "
        "operator review."
    ): (
        "La reparación está deshabilitada mientras un destino publicado o una creación pendiente "
        "haga referencia a un estado personalizado sin resolver. Conserva la copia de seguridad "
        "y restaura o repara el archivo con revisión del operador."
    ),
    "unidentified record #{number}": "registro sin identificar n.º {number}",
    "Record": "Registro",
    "I have verified a local backup of /data/managed-state-v11.json and its associated data": (
        "He verificado una copia de seguridad local de /data/managed-state-v11.json y sus datos "
        "asociados"
    ),
    "Discard this local damaged draft (does not touch Spotify)": (
        "Descartar este borrador local dañado (no modifica Spotify)"
    ),
    "Playlist creation needs recovery": "La creación de la lista requiere recuperación",
    (
        "A Spotify playlist creation may have succeeded before this installation saved its "
        "destination. Do not create another playlist until this is resolved."
    ): (
        "Es posible que se haya creado una lista en Spotify antes de que esta instalación "
        "guardara su destino. No crees otra lista hasta resolverlo."
    ),
    "Existing Spotify playlist ID": "ID de la lista existente en Spotify",
    "The playlist must exist and be owned by the authorized Spotify user.": (
        "La lista debe existir y pertenecer al usuario autorizado de Spotify."
    ),
    "Adopt existing playlist": "Adoptar lista existente",
    (
        "Clear only after verifying that no usable Spotify playlist needs adoption. This does "
        "not change Spotify."
    ): (
        "Borra el registro solo después de comprobar que no hay ninguna lista utilizable de "
        "Spotify pendiente de adopción. Esto no modifica Spotify."
    ),
    "Clear uncertain activation": "Borrar activación incierta",
    "Creates a Spotify playlist and uploads the bundled cover when permitted.": (
        "Crea una lista en Spotify y sube la portada incluida cuando está permitido."
    ),
    "Import portable source definitions without contacting Spotify.": (
        "Importa definiciones portables de emisoras sin contactar con Spotify."
    ),
    "Select an exported sources JSON v1 file (up to 256 KiB and 100 sources).": (
        "Selecciona un archivo JSON v1 de emisoras exportadas (hasta 256 KiB y 100 emisoras)."
    ),
    "Preview does not install anything. Existing sources are never overwritten.": (
        "La vista previa no instala nada. Nunca se sobrescriben las emisoras existentes."
    ),
    "Source JSON file": "Archivo JSON de emisoras",
    "Preview import": "Previsualizar importación",
    "Back to sources": "Volver a emisoras",
    "{count} source(s) to create. Nothing has been installed.": (
        "Emisoras por crear: {count}. No se ha instalado nada."
    ),
    (
        "Spotify show ID determines identity. Imported names, logical IDs and provenance never "
        "authorize overwriting local configuration."
    ): (
        "El ID del programa de Spotify determina la identidad. Los nombres, ID lógicos y datos "
        "de procedencia importados nunca autorizan sobrescribir la configuración local."
    ),
    (
        "Creating these sources adopts schema v8. Older images cannot read v8; rollback may "
        "require restoring a compatible pre-v8 backup. A portable JSON export is not a complete "
        "production backup."
    ): (
        "La creación de estas emisoras adopta el esquema v8. Las imágenes antiguas no pueden "
        "leer v8; volver a una versión anterior puede requerir restaurar una copia de seguridad "
        "compatible anterior a v8. Una exportación JSON portable no es una copia de seguridad "
        "completa de producción."
    ),
    "I understand the schema v8 compatibility and backup requirement.": (
        "Entiendo los requisitos de compatibilidad y copia de seguridad del esquema v8."
    ),
    (
        "Apply is blocked: this document contains {count} unsupported source(s). No sources from "
        "this batch can be installed. Use a compatible document or cancel the import."
    ): (
        "La aplicación está bloqueada. Emisoras no compatibles en el documento: {count}. "
        "No se puede instalar ninguna emisora de este lote. Usa un documento compatible o "
        "cancela la importación."
    ),
    "Confirm this import": "Confirmar esta importación",
    "Review source import": "Revisar importación de emisoras",
    "No sources were installed.": "No se ha instalado ninguna emisora.",
    "No configuration was written.": "No se ha escrito ninguna configuración.",
    "{count} source(s) installed.": "Emisoras instaladas: {count}.",
    (
        "The save reported a durability error. Readback confirms the complete configuration is "
        "present; no second save was attempted. Verify storage health before restarting."
    ): (
        "El guardado notificó un error de durabilidad. La lectura posterior confirma que la "
        "configuración completa está presente; no se ha intentado guardar por segunda vez. "
        "Comprueba el estado del almacenamiento antes de reiniciar."
    ),
    "Source import complete": "Importación de emisoras completada",
    "Existing sources and playlist assignments are preserved.": (
        "Se conservan las emisoras existentes y las asignaciones a listas de reproducción."
    ),
    "Original ID": "ID original",
    "Available source examples": "Ejemplos de emisoras disponibles",
    (
        "These examples are not installed or queried automatically. Download a source preset, "
        "then use Import sources to preview and explicitly install it. No Spotify authorization "
        "is required."
    ): (
        "Estos ejemplos no se instalan ni se consultan automáticamente. Descarga un preajuste de "
        "emisora y usa Importar emisoras para previsualizarlo e instalarlo explícitamente. No se "
        "requiere autorización de Spotify."
    ),
    "All examples already installed.": "Todos los ejemplos están instalados.",
    (
        "Download portable source configuration, including disabled sources. This download does "
        "not contact Spotify."
    ): (
        "Descarga la configuración portable de emisoras, incluidas las desactivadas. Esta "
        "descarga no contacta con Spotify."
    ),
    "No sources are available to export. Add a source first.": (
        "No hay emisoras disponibles para exportar. Añade una emisora primero."
    ),
    "Export all sources": "Exportar todas las emisoras",
    "Add source": "Añadir emisora",
    "Audits can inspect up to {count} sources.": (
        "Las auditorías pueden inspeccionar hasta {count} emisoras."
    ),
    "Export all audits": "Exportar todas las auditorías",
    "{catalog_count} owner, {custom_count} custom": (
        "Propias: {catalog_count}, personalizadas: {custom_count}"
    ),
    "{catalog_count} built-in, {custom_count} custom": (
        "Integradas: {catalog_count}, personalizadas: {custom_count}"
    ),
    (
        "Startup inspection hold is active. Source edits, imports, enable/disable controls and "
        "audits are locked. Spotify writes are disabled."
    ): (
        "La inspección de inicio está activa. La edición, importación, activación y "
        "desactivación de emisoras y las auditorías están bloqueadas. Las escrituras en Spotify "
        "están deshabilitadas."
    ),
    (
        "Provider origin, editorial scope and language are separate; an institutional origin "
        "need not be a country."
    ): (
        "El origen del proveedor, el ámbito editorial y el idioma son independientes; un origen "
        "institucional no tiene por qué ser un país."
    ),
    "Catalogue": "Catálogo",
    "Broadcasters and sources": "Radiodifusoras y emisoras",
    "Origin": "Origen",
    "Scope": "Ámbito",
    "Health": "Salud",
    "State": "Estado",
    "Used by": "Usada por",
    "Ownership": "Titularidad",
    "Actions": "Acciones",
    "Built-in": "Integrada",
    "Custom": "Personalizada",
    "Enabled": "Activa",
    "Disabled": "Desactivada",
    "Owner-managed": "Gestionada por el propietario",
    "Image-owned": "Incluida en la imagen",
    "Not used": "Sin asignar",
    "Audit": "Auditar",
    "Edit": "Editar",
    "Delete": "Eliminar",
    "Enable": "Activar",
    "Disable": "Desactivar",
    "Public release": "Publicación pública",
    "Export source": "Exportar emisora",
    "Edit metadata": "Editar metadatos",
    "Edit public release time": "Editar hora de publicación pública",
    "Connect Spotify to edit source settings.": (
        "Conecta Spotify para editar la configuración de las emisoras."
    ),
    "Unassign before deletion.": "Quita las asignaciones antes de eliminar.",
    "Healthy": "Correcto",
    "Cannot disable": "No se puede desactivar",
    "Disable impact": "Efectos de la desactivación",
    (
        "Cannot disable: {playlists} would have no enabled sources. Add another enabled source "
        "or pause the active playlists first; resolve any pending activation."
    ): (
        "No se puede desactivar: {playlists} se quedaría sin emisoras activas. Añade otra "
        "emisora activa o pausa primero las listas activas; resuelve cualquier activación "
        "pendiente."
    ),
    (
        "Disable affects: {playlists}. This source stops contributing episodes at the next "
        "reconciliation; its episodes may be removed from Spotify. Playlists continue updating "
        "with their remaining enabled sources. Assignments are kept and return automatically on "
        "Enable."
    ): (
        "La desactivación afecta a: {playlists}. Esta emisora deja de aportar episodios en la "
        "próxima reconciliación; sus episodios podrían eliminarse de Spotify. Las listas siguen "
        "actualizándose con las emisoras activas restantes. Se conservan las asignaciones y se "
        "recuperan automáticamente al activar."
    ),
    "Previous IDs": "IDs anteriores",
    "Next IDs": "IDs siguientes",
    "Page {page} of {total}.": "Página {page} de {total}.",
    "Retry local cleanup": "Reintentar limpieza local",
    "Cleanup locked during inspection hold": "Limpieza bloqueada durante la inspección de inicio",
    (
        "{count} permanently reserved source IDs. After an interrupted deletion, retry "
        "clearing their local SQLite episode/detector journals. This does not contact "
        "Spotify or reuse IDs. Cleanup is idempotent; completed IDs remain listed."
    ): (
        "{count} IDs de emisora reservados permanentemente. Tras una eliminación "
        "interrumpida, reintenta limpiar sus registros locales SQLite de episodios y "
        "detectores. Esto no contacta con Spotify ni reutiliza IDs. La limpieza es "
        "idempotente; los IDs ya procesados siguen en la lista."
    ),
    "Retired source maintenance": "Mantenimiento de emisoras retiradas",
    "Retired source pages": "Páginas de emisoras retiradas",
    "Additional languages: {languages}; countries: {countries}. These are preserved when saving.": (
        "Idiomas adicionales: {languages}; países: {countries}. Se conservan al guardar."
    ),
    "none": "ninguno",
    "Edit installation source": "Editar emisora de la instalación",
    "Show identity and timezone cannot be changed here.": (
        "La identidad del programa y la zona horaria no se pueden cambiar aquí."
    ),
    "Save source": "Guardar emisora",
    "Display name": "Nombre visible",
    "Origin kind": "Tipo de origen",
    "Origin code": "Código de origen",
    "Primary language": "Idioma principal",
    "Editorial scope": "Ámbito editorial",
    "Source ID": "ID de emisora",
    "Spotify show ID": "ID del programa de Spotify",
    "Timezone": "Zona horaria",
    "parser": "analizador",
    "filter": "filtro",
    "state": "estado",
    (
        "Temporal changes apply at the next normal catalogue refresh. Saving does not "
        "force a Spotify request."
    ): (
        "Los cambios temporales se aplican en la próxima actualización normal del "
        "catálogo. Guardar no fuerza una petición a Spotify."
    ),
    "Edit source": "Editar emisora",
    "Edit installation-owned source metadata.": (
        "Edita los metadatos de una emisora de la instalación."
    ),
    "Pending playlist activation": "Activación de lista pendiente",
    "None": "Ninguna",
    "Unassign this source from every playlist and resolve pending activation before deletion.": (
        "Quita esta emisora de todas las listas y resuelve las activaciones pendientes "
        "antes de eliminarla."
    ),
    "Delete custom source": "Eliminar emisora personalizada",
    "Open Spotify show": "Abrir programa de Spotify",
    "Pending activation": "Activación pendiente",
    (
        "This removes the installation-owned custom definition, current accepted "
        "catalogue, source refresh state and public detector state. It does not delete "
        "the Spotify show, Spotify playlists, playlist definitions, 30-day "
        "accepted-episode research history, diagnostic history or authorization."
    ): (
        "Esto elimina la definición personalizada de la instalación, el catálogo aceptado "
        "actual, el estado de actualización de la emisora y del detector público. No "
        "elimina el programa de Spotify, las listas de Spotify, las definiciones de "
        "listas, el historial de investigación de episodios aceptados de 30 días, el "
        "historial de diagnósticos ni la autorización."
    ),
    "Delete source": "Eliminar emisora",
    "Confirm local source deletion.": "Confirma la eliminación local de la emisora.",
    "Spotify public release time": "Hora de publicación pública de Spotify",
    "timezone": "zona horaria",
    "Title time detection (read-only)": "Detección horaria del título (solo lectura)",
    (
        "Changes apply at the next normal catalogue refresh. Saving makes no Spotify "
        "requests. Already accepted public instants are retained in history; Disabled "
        "suspends their use."
    ): (
        "Los cambios se aplican en la próxima actualización normal del catálogo. Guardar "
        "no realiza peticiones a Spotify. Los instantes públicos ya aceptados se "
        "conservan en el historial; Desactivada suspende su uso."
    ),
    "Configure public release interpretation for this built-in source.": (
        "Configura la interpretación de la publicación pública de esta emisora integrada."
    ),
    "Auto only (recommended)": "Solo automático (recomendado)",
    "Auto + full date/editorial clock fallback": (
        "Automático + respaldo con fecha completa y hora editorial"
    ),
    "Auto + editorial clock/catalogue day fallback": (
        "Automático + respaldo con hora editorial y día del catálogo"
    ),
    "Auto + partial date/clock/catalogue day fallback": (
        "Automático + respaldo con fecha parcial, hora y día del catálogo"
    ),
    "Auto + explicit UTC/GMT fallback": "Automático + respaldo UTC/GMT explícito",
    "Disable semantic title detection": "Desactivar detección semántica del título",
    "Title time detection": "Detección horaria del título",
    (
        "Title time detection and Spotify public release time are independent policies. "
        "Proven title time always takes priority."
    ): (
        "La detección horaria del título y la hora de publicación pública de Spotify son "
        "políticas independientes. La hora demostrada por el título siempre tiene "
        "prioridad."
    ),
    "Instant (recommended)": "Instante (recomendado)",
    "Wall time in source timezone": "Hora local en la zona horaria de la emisora",
    (
        "Instant: Use the timezone/offset encoded by Spotify. Wall time: Treat Spotify's "
        "written date and clock as local time in this source's timezone. Disabled: Do not "
        "use Spotify public release time for exact chronology."
    ): (
        "Instante: usa la zona horaria o el desfase codificado por Spotify. Hora local: "
        "interpreta la fecha y hora escritas por Spotify como hora local de esta emisora. "
        "Desactivada: no uses la hora de publicación pública de Spotify para la "
        "cronología exacta."
    ),
    (
        "Choose origin kind explicitly, then search country or territory names or enter "
        "an institution code. Language suggestions use language and optional region tags; "
        "you can also type a valid tag. Neither field sets the timezone."
    ): (
        "Elige explícitamente el tipo de origen y busca el país o territorio, o introduce "
        "un código de institución. Las sugerencias de idioma usan etiquetas de idioma y "
        "región opcional; también puedes introducir una etiqueta válida. Ninguno de los "
        "campos establece la zona horaria."
    ),
    "Add Spotify source": "Añadir emisora de Spotify",
    "Spotify show ID, URI or URL": "ID, URI o URL del programa de Spotify",
    "Inspect source": "Inspeccionar emisora",
    "Operator classification": "Clasificación por el operador",
    "Validate again and add source": "Validar de nuevo y añadir emisora",
    "Provider-derived evidence": "Evidencia del proveedor",
    "Accepted duration profile": "Perfil de duración aceptada",
    "Observed duration profile": "Perfil de duración observada",
    "Download inspection report": "Descargar informe de inspección",
    "Back to Sources": "Volver a emisoras",
    "IANA timezone": "Zona horaria IANA",
    "Enter a Spotify show ID, URI or canonical URL. Inspection does not save a source.": (
        "Introduce un ID, URI o URL canónica de un programa de Spotify. La inspección no "
        "guarda ninguna emisora."
    ),
    "Confirm these fields explicitly. Spotify hints do not set origin, scope or timezone.": (
        "Confirma estos campos explícitamente. Las sugerencias de Spotify no establecen "
        "origen, ámbito ni zona horaria."
    ),
    (
        "Type to find a timezone or enter its IANA name (for example Europe/Madrid, "
        "Atlantic/Canary or UTC). Select independently of origin and language."
    ): (
        "Busca una zona horaria o introduce su nombre IANA (por ejemplo Europe/Madrid, "
        "Atlantic/Canary o UTC). Selecciónala independientemente del origen y el idioma."
    ),
    "Warnings are evidence, not an ordering guarantee.": (
        "Los avisos son evidencia, no una garantía de ordenación."
    ),
    "Publisher hint": "Editor sugerido",
    "Language hints": "Idiomas sugeridos",
    "Canonical ID": "ID canónico",
    "Catalogue complete": "Catálogo completo",
    "unknown null slots": "posiciones nulas desconocidas",
    "coverage proven": "cobertura demostrada",
    "observed": "observados",
    "accepted": "aceptados",
    "filter-rejected": "rechazados por filtro",
    "parser fallback": "respaldo del analizador",
    "Duration known": "Duración conocida",
    "missing": "sin duración",
    "min": "mín.",
    "max": "máx.",
    "Public observation": "Observación pública",
    "Observed items without duration": "Elementos observados sin duración",
    "Evaluated timezone": "Zona horaria evaluada",
    "Spotify public release mode": "Modo de publicación pública de Spotify",
    "Temporal strategy": "Estrategia temporal",
    "Latest public episode": "Último episodio público",
    "release-date shape": "formato de fecha de publicación",
    "Open canonical Spotify show": "Abrir programa canónico de Spotify",
    "Showing {shown} of {total} evidence rows.": (
        "Se muestran {shown} de {total} filas de evidencia."
    ),
    "Position": "Posición",
    "Title": "Título",
    "Release": "Publicación",
    "Seconds": "Segundos",
    "Filter": "Filtro",
    "Parser": "Analizador",
    "Edition": "Edición",
    "Provenance": "Procedencia",
    "Ordering": "Ordenación",
    "Warnings": "Avisos",
    "Read-only audit of": "Auditoría de solo lectura de",
    "source": "emisora",
    "This report does not modify the source or its playlists.": (
        "Este informe no modifica la emisora ni sus listas."
    ),
    "Inspect a Spotify show before creating it.": (
        "Inspecciona un programa de Spotify antes de crearlo."
    ),
    "Source audit": "Auditoría de emisora",
    "Review source": "Revisar emisora",
    "Read-only configured source inspection.": (
        "Inspección de solo lectura de una emisora configurada."
    ),
    "Review bounded evidence and classify this source.": (
        "Revisa la evidencia acotada y clasifica esta emisora."
    ),
    "Unknown": "Desconocido",
    "Unset": "Sin establecer",
    "yes": "sí",
    "no": "no",
    "seconds": "segundos",
    "No diagnostic events match these filters.": (
        "No hay eventos de diagnóstico que coincidan con estos filtros."
    ),
    (
        "Startup inspection hold is active. This installation is not production-ready; "
        "configuration and Spotify writes remain locked."
    ): (
        "La inspección de inicio está activa. Esta instalación no está lista para "
        "producción; la configuración y las escrituras en Spotify siguen bloqueadas."
    ),
    "Filters": "Filtros",
    "Structured events": "Eventos estructurados",
    "Apply filters": "Aplicar filtros",
    "History": "Historial",
    "Level": "Nivel",
    "Component": "Componente",
    "Event": "Evento",
    "Cycle": "Ciclo",
    "Details": "Detalles",
    "Severity": "Gravedad",
    "Window": "Periodo",
    "Rows": "Filas",
    "Times shown in": "Horas mostradas en",
    "Time": "Hora",
    (
        "UI limit={limit}; ZIP export uses a separate bounded capacity. Raw SQLite, OAuth "
        "material, authenticated provider response bodies and environment variables are "
        "never exposed here. A bounded response from an unauthenticated public Spotify "
        "schema failure may be retained only as a separate file in the authenticated ZIP."
    ): (
        "Límite de interfaz={limit}; la exportación ZIP usa una capacidad limitada "
        "independiente. Nunca se muestran aquí SQLite sin procesar, material OAuth, "
        "cuerpos de respuestas autenticadas del proveedor ni variables de entorno. Una "
        "respuesta limitada de un fallo de esquema público de Spotify sin autenticar solo "
        "puede conservarse como archivo separado en el ZIP autenticado."
    ),
    "Download sanitized diagnostics ZIP": "Descargar ZIP de diagnósticos depurados",
    "Spotify request metrics (last 24 hours)": (
        "Métricas de peticiones a Spotify (últimas 24 horas)"
    ),
    "Surface": "Superficie",
    "Operation": "Operación",
    "Outcome": "Resultado",
    "Quota reason": "Motivo de cuota",
    "Requests": "Peticiones",
    "Spotify request metrics are unavailable.": (
        "Las métricas de peticiones a Spotify no están disponibles."
    ),
    "No recorded Spotify HTTP attempts in this window.": (
        "No hay intentos HTTP de Spotify registrados en este periodo."
    ),
    (
        "Coverage: complete. Public Spotify requests (no OAuth): {public}. Spotify Web "
        "API requests (authenticated): {api}. OAuth token requests: {oauth}. HTTP 429s: "
        "{limits}. QUOTA_EXCEEDED: {quota}."
    ): (
        "Cobertura: completa. Peticiones públicas a Spotify (sin OAuth): {public}. "
        "Peticiones a Spotify Web API (autenticadas): {api}. Peticiones de token OAuth: "
        "{oauth}. HTTP 429: {limits}. QUOTA_EXCEEDED: {quota}."
    ),
    "Coverage: incomplete. Totals are unavailable; the rows below show only recorded attempts.": (
        "Cobertura: incompleta. Los totales no están disponibles; las filas siguientes "
        "muestran únicamente los intentos registrados."
    ),
    "These are local aggregates, not account quota.": (
        "Son agregados locales, no la cuota de la cuenta."
    ),
    "All": "Todos",
    "1 hour": "1 hora",
    "6 hours": "6 horas",
    "24 hours": "24 horas",
    "7 days": "7 días",
    "30 days": "30 días",
    "All retained": "Todo lo conservado",
    "Country": "País",
    "Institution": "Institución",
    "supporting titles": "títulos de respaldo",
    "structure detected": "estructura detectada",
    "supporting rows": "filas de respaldo",
    "coverage": "cobertura",
    "conflicts": "conflictos",
    "title": "título",
    "release date": "fecha de publicación",
    "Public release policy": "Política de publicación pública",
    "Collection filter": "Filtro de recopilación",
    "Unknown capability": "Capacidad desconocida",
    "Unsupported version": "Versión no compatible",
    "Unsupported parameters": "Parámetros no compatibles",
    "Capability not installed": "Capacidad no instalada",
    "Imported draft is unavailable or selection is invalid": (
        "El borrador importado no está disponible o la selección no es válida"
    ),
    "Invalid playlist import request": "Solicitud de importación de lista no válida",
    "Invalid import request": "Solicitud de importación no válida",
    "Invalid request": "Solicitud no válida",
    "Legacy playlist ZIP v1/v2 is retired; use ZIP v3": (
        "El ZIP v1/v2 de listas está retirado; usa ZIP v3"
    ),
    "Playlist import request exceeds limits": (
        "La solicitud de importación de lista supera los límites"
    ),
    "Administration form validation failed": (
        "Ha fallado la validación del formulario de administración"
    ),
    "Unsupported capabilities block the entire playlist": (
        "Las capacidades incompatibles bloquean toda la lista"
    ),
    "Playlist candidate is incompatible with local references or policy": (
        "La lista candidata es incompatible con las referencias o la política local"
    ),
    "Playlist configuration or artwork persistence is unavailable; inspect state before retrying": (
        "La persistencia de configuración o portadas no está disponible; inspecciona el "
        "estado antes de reintentar"
    ),
    "Too many import previews; cancel one or retry later": (
        "Demasiadas vistas previas de importación; cancela una o reintenta más tarde"
    ),
    "Playlist ZIP exceeds version size limit": (
        "El ZIP de la lista supera el límite de tamaño de la versión"
    ),
    "Invalid playlist import or draft fields": (
        "Importación de lista o campos de borrador no válidos"
    ),
    "Invalid configuration export request": "Solicitud de exportación de configuración no válida",
    "Configuration export is unavailable": "La exportación de configuración no está disponible",
    "Invalid owner inventory export request": (
        "Solicitud de exportación de inventario del propietario no válida"
    ),
    "Owner export is unavailable": "La exportación del propietario no está disponible",
    "Only playlist ZIP v3 is supported": "Solo se admite ZIP v3 de listas",
    "Persisted artwork storage is unavailable": (
        "El almacenamiento de portadas persistentes no está disponible"
    ),
    "Playlist configuration or selected cover is unavailable": (
        "La configuración de la lista o portada seleccionada no está disponible"
    ),
    "Invalid playlist export selection": "Selección de exportación de lista no válida",
    "Playlist identity preparation is unavailable": "No se puede preparar la identidad de la lista",
    "Invalid identity confirmation": "Confirmación de identidad no válida",
    "Source import is unavailable": "La importación de emisoras no está disponible",
    "Source import request is too large": (
        "La solicitud de importación de emisoras es demasiado grande"
    ),
    "Preview expired or unavailable. Upload a new preview.": (
        "Vista previa caducada o no disponible. Carga una nueva vista previa."
    ),
    "Source capability is unsupported. Nothing was imported.": (
        "La capacidad de la emisora no es compatible. No se ha importado nada."
    ),
    "Invalid portable source JSON. Nothing was imported.": (
        "JSON portable de emisoras no válido. No se ha importado nada."
    ),
    "Source configuration is unavailable. No import was confirmed.": (
        "La configuración de emisoras no está disponible. No se ha confirmado ninguna importación."
    ),
    "Invalid source import request": "Solicitud de importación de emisoras no válida",
    "Invalid source preset": "Preajuste de emisora no válido",
    "Source export is unavailable": "La exportación de emisoras no está disponible",
    "Invalid source export selection": "Selección de exportación de emisora no válida",
    "Configured source not found": "No se encuentra la emisora configurada",
    "No sources are available to export": "No hay emisoras disponibles para exportar",
    "Not found": "No encontrado",
    "Invalid source ID": "ID de emisora no válido",
    "Custom source not found": "No se encuentra la emisora personalizada",
    "Managed source state is unavailable": (
        "El estado de las emisoras gestionadas no está disponible"
    ),
    "Source state is unavailable": "El estado de la emisora no está disponible",
    "Source deletion is unavailable": "La eliminación de emisoras no está disponible",
    "Invalid source form": "Formulario de emisora no válido",
    "Engine cycle is active; retry shortly": "Hay un ciclo del motor activo; reintenta en breve",
    "Unassign source before deletion": "Quita las asignaciones de la emisora antes de eliminarla",
    "Custom source is unavailable": "La emisora personalizada no está disponible",
    "Source cleanup is unavailable": "La limpieza de emisoras no está disponible",
    "Source ID is not retired": "El ID de emisora no está retirado",
    "Retired source cleanup failed": "Ha fallado la limpieza de la emisora retirada",
    "Invalid source cleanup request": "Solicitud de limpieza de emisora no válida",
    "Source administration is unavailable": "La administración de emisoras no está disponible",
    "Custom source is unavailable or not editable": (
        "La emisora personalizada no está disponible o no se puede editar"
    ),
    "Invalid source metadata or form": "Metadatos o formulario de emisora no válidos",
    "No active inspection report": "No hay informe de inspección activo",
    "Audit job not found or expired": "Auditoría no encontrada o caducada",
    "Audit ZIP is not ready": "El ZIP de auditoría no está listo",
    "Invalid audit cancellation form": "Formulario de cancelación de auditoría no válido",
    "Audit job not found": "Auditoría no encontrada",
    "Source audit is unavailable": "La auditoría de emisoras no está disponible",
    "Invalid source audit export form": "Formulario de exportación de auditoría no válido",
    "A source audit is already running": "Ya hay una auditoría de emisoras en ejecución",
    "Invalid source classification or review": "Clasificación o revisión de emisora no válida",
    "Invalid source page selection": "Selección de página de emisoras no válida",
    "Retired source page is unavailable": "La página de emisoras retiradas no está disponible",
    "Invalid diagnostics filters": "Filtros de diagnóstico no válidos",
    "Diagnostic history is unavailable": "El historial de diagnósticos no está disponible",
    "Managed playlist state could not be loaded safely": (
        "No se ha podido cargar de forma segura el estado de las listas gestionadas"
    ),
    "Retired source journals were cleaned locally. The source ID remains permanently reserved.": (
        "Se han limpiado localmente los registros de la emisora retirada. El ID sigue "
        "reservado permanentemente."
    ),
    "Custom source added successfully.": "Emisora personalizada añadida correctamente.",
    "Custom source updated successfully.": "Emisora personalizada actualizada correctamente.",
    "Custom source enabled successfully.": "Emisora personalizada activada correctamente.",
    "Custom source disabled successfully.": "Emisora personalizada desactivada correctamente.",
    "Custom source deleted successfully.": "Emisora personalizada eliminada correctamente.",
    "Configuration or pending activation changed. Upload a new preview.": (
        "La configuración o activación pendiente ha cambiado. Carga una nueva vista previa."
    ),
    "Every conflict requires an explicit keep-local decision, or cancel.": (
        "Cada conflicto requiere decidir explícitamente conservar la configuración local "
        "o cancelar."
    ),
    "Explicit schema v8 compatibility acknowledgement is required.": (
        "Se requiere aceptar explícitamente la compatibilidad con el esquema v8."
    ),
    "Import durability is uncertain; inspect v11 before retrying.": (
        "La durabilidad de la importación es incierta; inspecciona v11 antes de reintentar."
    ),
    "Import not committed; request a fresh preview to retry.": (
        "La importación no se ha confirmado; solicita una nueva vista previa para reintentar."
    ),
    "Owner import outcome is ambiguous; inspect v11 before retrying.": (
        "El resultado de la importación del propietario es ambiguo; inspecciona v11 antes "
        "de reintentar."
    ),
    "Import durability is uncertain. Readback failed; upload a new preview before retrying.": (
        "La durabilidad de la importación es incierta. Ha fallado la lectura posterior; "
        "carga una nueva vista previa antes de reintentar."
    ),
    "Import was not saved; the previous configuration is intact. Upload a new preview to retry.": (
        "La importación no se ha guardado; la configuración anterior está intacta. Carga "
        "una nueva vista previa para reintentar."
    ),
    "Import outcome is uncertain. Configuration changed; upload a new preview before retrying.": (
        "El resultado de la importación es incierto. La configuración ha cambiado; carga "
        "una nueva vista previa antes de reintentar."
    ),
    "Pending activation references are not valid. Resolve activation before importing.": (
        "Las referencias de activación pendiente no son válidas. Resuelve la activación "
        "antes de importar."
    ),
    "ZIP v3 requires a v11 owner installation": (
        "ZIP v3 requiere una instalación v11 del propietario"
    ),
    "Linked owner state changed; request a fresh preview": (
        "El estado vinculado del propietario ha cambiado; solicita una nueva vista previa"
    ),
    "Incomplete ZIP v3 source mapping": "Correspondencia incompleta de emisoras del ZIP v3",
    "Linked draft ID conflicts with an existing draft": (
        "El ID del borrador vinculado entra en conflicto con un borrador existente"
    ),
    "Conflicting template cover attribution": "Atribución de portada de plantilla en conflicto",
    "ZIP v3 import outcome uncertain; inspect v11 before retrying": (
        "Resultado de importación ZIP v3 incierto; inspecciona v11 antes de reintentar"
    ),
    "ZIP v3 configuration not committed; uploaded artwork can be reused": (
        "La configuración ZIP v3 no se ha confirmado; las portadas cargadas se pueden reutilizar"
    ),
    "ZIP v3 outcome is ambiguous; inspect v11 authority": (
        "El resultado de ZIP v3 es ambiguo; inspecciona el estado autoritativo v11"
    ),
    "Configuration or pending provisioning changed; upload a new preview": (
        "La configuración o el aprovisionamiento pendiente ha cambiado; carga una nueva "
        "vista previa"
    ),
    "Every source conflict requires an explicit keep-local decision or cancel": (
        "Cada conflicto de emisora requiere decidir explícitamente conservar la "
        "configuración local o cancelar"
    ),
    "Import outcome is uncertain; inspect v11 before retrying": (
        "El resultado de la importación es incierto; inspecciona v11 antes de reintentar"
    ),
    (
        "Import was not committed; previous configuration is intact. Prepared artwork can "
        "be safely reused"
    ): (
        "La importación no se ha confirmado; la configuración anterior está intacta. Las "
        "portadas preparadas se pueden reutilizar de forma segura"
    ),
    "Import outcome is uncertain; readback failed. Do not retry blindly": (
        "El resultado de la importación es incierto; ha fallado la lectura posterior. No "
        "reintentes a ciegas"
    ),
    "Import outcome is uncertain; inspect configuration before retrying": (
        "El resultado de la importación es incierto; inspecciona la configuración antes "
        "de reintentar"
    ),
    "Expected a linked ZIP v3 owner template": (
        "Se esperaba una plantilla vinculada del propietario en ZIP v3"
    ),
    "Expected a standalone ZIP v3 draft": "Se esperaba un borrador independiente ZIP v3",
    "A logical identifier cannot be represented portably": (
        "Un identificador lógico no se puede representar en formato portable"
    ),
    "A policy value exceeds the portable format limits": (
        "Un valor de política supera los límites del formato portable"
    ),
    "Playlist text exceeds the portable format limits": (
        "El texto de la lista supera los límites del formato portable"
    ),
    "Playlist regions or languages cannot be represented portably": (
        "Las regiones o idiomas de la lista no se pueden representar en formato portable"
    ),
    "Selected cover is not a supported local asset": (
        "La portada seleccionada no es un recurso local compatible"
    ),
    "Selected cover cannot be decoded safely": (
        "La portada seleccionada no se puede decodificar de forma segura"
    ),
    "Selected cover is not a regular file": "La portada seleccionada no es un archivo normal",
    "Selected bundled cover is missing": "Falta la portada incluida seleccionada",
    "Prepare a portable identity before downloading this playlist": (
        "Prepara una identidad portable antes de descargar esta lista"
    ),
    "The playlist template is unavailable": "La plantilla de lista no está disponible",
    "Recovered owner template is missing": "Falta la plantilla recuperada del propietario",
    (
        "Current duration edits differ from the recovered owner template; ZIP v3 cannot "
        "represent both without loss"
    ): (
        "Los cambios de duración actuales difieren de la plantilla recuperada; ZIP v3 no "
        "puede representar ambos sin pérdida"
    ),
    "ZIP v3 draft has no linked owner template closure": (
        "El borrador ZIP v3 no contiene el conjunto completo de la plantilla vinculada "
        "del propietario"
    ),
    "Playlist assignments exceed portable source limits": (
        "Las asignaciones de la lista superan los límites de emisoras portables"
    ),
    "Complete owner template source closure exceeds ZIP v3 limits": (
        "El conjunto completo de emisoras de la plantilla del propietario supera los límites ZIP v3"
    ),
    "An assigned or template source is unavailable": (
        "Una emisora asignada o de la plantilla no está disponible"
    ),
    "Too many duration exceptions": "Demasiadas excepciones de duración",
    "Invalid playlist duration range": "Intervalo de duración de lista no válido",
    "Same cover digest produced different JPEG bytes": (
        "La misma huella de portada ha producido bytes JPEG distintos"
    ),
    "Playlist manifest exceeds the portable size limit": (
        "El manifiesto de lista supera el límite de tamaño portable"
    ),
    "Playlist ZIP exceeds the portable size limit": (
        "El ZIP de lista supera el límite de tamaño portable"
    ),
    "Invalid playlist selection": "Selección de lista no válida",
    "Playlist not found": "Lista no encontrada",
    "Repair the quarantined template before exporting": (
        "Repara la plantilla en cuarentena antes de exportar"
    ),
    "Repair quarantined drafts before bulk export": (
        "Repara los borradores en cuarentena antes de exportar en lote"
    ),
    "Configuration changed; open a new identity confirmation": (
        "La configuración ha cambiado; abre una nueva confirmación de identidad"
    ),
    "Explicit schema v9 compatibility acknowledgement is required": (
        "Se requiere aceptar explícitamente la compatibilidad con el esquema v9"
    ),
    "Identity save outcome is uncertain; inspect state before retrying": (
        "El resultado del guardado de identidad es incierto; inspecciona el estado antes "
        "de reintentar"
    ),
    "Identity was not saved; previous configuration is unchanged": (
        "La identidad no se ha guardado; la configuración anterior no ha cambiado"
    ),
    "Spotify authorization is not configured": "La autorización de Spotify no está configurada",
    "Exactly one Spotify callback URL is required": (
        "Se requiere exactamente una URL de retorno de Spotify"
    ),
    "Invalid login request": "Solicitud de inicio de sesión no válida",
    "Invalid logout request": "Solicitud de cierre de sesión no válida",
    "Draft saved": "Borrador guardado",
    "Local configuration saved; Spotify is unchanged.": (
        "Configuración local guardada; Spotify no ha cambiado."
    ),
    "Edit imported draft": "Editar borrador importado",
    (
        "Local portable draft. NEW Spotify creation requires confirmation; EXISTING "
        "destination relinking requires ownership verification."
    ): (
        "Borrador portable local. Crear una lista NUEVA en Spotify requiere confirmación; "
        "vincular un destino EXISTENTE requiere verificar la titularidad."
    ),
    "Startup inspection hold is active. Imported draft edits and Spotify writes are locked.": (
        "La inspección de inicio está activa. La edición de borradores importados y las "
        "escrituras en Spotify están bloqueadas."
    ),
    "Source audit export": "Exportación de auditoría de emisoras",
    "Read-only background source inspection.": (
        "Inspección de emisoras en segundo plano y de solo lectura."
    ),
    "Download sanitized ZIP": "Descargar ZIP depurado",
    "Awaiting next source result": "Esperando el resultado de la siguiente emisora",
    "Cancel after current source": "Cancelar tras la emisora actual",
    "Completed {completed} of {total} sources. The rest of Admin remains available.": (
        "Completadas {completed} de {total} emisoras. El resto de Administración sigue disponible."
    ),
    "Playlist activated successfully.": "Lista activada correctamente.",
    (
        "Spotify playlist created with initial project attribution, but its cover could "
        "not be applied. Use Apply Spotify metadata & cover to retry."
    ): (
        "Lista de Spotify creada con atribución inicial del proyecto, pero no se pudo "
        "aplicar su portada. Usa Aplicar metadatos y portada en Spotify para reintentar."
    ),
    "Playlist settings saved successfully.": "Configuración de lista guardada correctamente.",
    "Playback order saved locally.": "Orden de reproducción guardado localmente.",
    "Spotify metadata and cover applied successfully.": (
        "Metadatos y portada de Spotify aplicados correctamente."
    ),
    "Playlist is no longer managed.": "La lista ya no se gestiona.",
    "Existing Spotify playlist adopted successfully.": (
        "Lista existente de Spotify adoptada correctamente."
    ),
    (
        "Existing Spotify playlist linked to the imported draft in PAUSED mode. No "
        "Spotify data was changed. Resume it explicitly after reviewing the settings."
    ): (
        "Lista existente de Spotify vinculada al borrador importado en modo EN PAUSA. No "
        "se han modificado datos de Spotify. Reanúdala explícitamente tras revisar la "
        "configuración."
    ),
    "Uncertain playlist creation state cleared successfully.": (
        "Estado incierto de creación de lista borrado correctamente."
    ),
    "Custom playlist draft saved locally.": "Borrador de lista personalizada guardado localmente.",
    "Playlist example saved as a local draft; Spotify was not contacted.": (
        "Ejemplo de lista guardado como borrador local; no se ha contactado con Spotify."
    ),
    "Custom playlist draft updated locally.": (
        "Borrador de lista personalizada actualizado localmente."
    ),
    "Custom playlist draft deleted locally.": (
        "Borrador de lista personalizada eliminado localmente."
    ),
    "Owner template updated locally; Spotify was not contacted.": (
        "Plantilla del propietario actualizada localmente; no se ha contactado con Spotify."
    ),
    "Owner template deleted locally; Spotify was not contacted.": (
        "Plantilla del propietario eliminada localmente; no se ha contactado con Spotify."
    ),
    (
        "Custom cover saved locally. For an existing Spotify playlist, use Apply Spotify "
        "metadata & cover to publish this change."
    ): (
        "Portada personalizada guardada localmente. Para una lista existente de Spotify, "
        "usa Aplicar metadatos y portada en Spotify para publicar este cambio."
    ),
    "Damaged draft discarded locally after backup confirmation.": (
        "Borrador dañado descartado localmente tras confirmar la copia de seguridad."
    ),
    "Could not persist the selected custom cover": (
        "No se ha podido guardar la portada personalizada seleccionada"
    ),
    "Managed playlist state could not be changed safely": (
        "No se ha podido cambiar de forma segura el estado de la lista gestionada"
    ),
    "Spotify Web API cooldown is active; retry after the displayed deadline": (
        "La pausa de Spotify Web API está activa; reintenta tras el plazo indicado"
    ),
    "Spotify Web API cooldown state is unavailable; no request was sent": (
        "El estado de pausa de Spotify Web API no está disponible; no se ha enviado "
        "ninguna petición"
    ),
    "Spotify authorization is unavailable; reconnect Spotify and retry": (
        "La autorización de Spotify no está disponible; vuelve a conectar Spotify y reintenta"
    ),
    "Spotify could not apply the playlist change; local state was preserved": (
        "Spotify no ha podido aplicar el cambio de lista; se ha conservado el estado local"
    ),
    "Administration error": "Error de administración",
    "Return to administration": "Volver a administración",
    "Persisted cover is invalid": "La portada persistente no es válida",
    "Cover could not be read": "No se ha podido leer la portada",
    "Custom cover unavailable": "Portada personalizada no disponible",
    "Cover upload unavailable": "Carga de portada no disponible",
    "Managed playlist administration is not available": (
        "La administración de listas gestionadas no está disponible"
    ),
    (
        "Spotify reconciliation inspection is active. All administration writes are "
        "blocked until the separately confirmed inspection release and a normal restart."
    ): (
        "La inspección de reconciliación de Spotify está activa. Todas las escrituras de "
        "administración están bloqueadas hasta confirmar por separado la liberación de la "
        "inspección y reiniciar normalmente."
    ),
    "LAN administration": "Administración en red local",
    (
        "This authenticated session uses local HTTP without TLS. Keep port 8788 on a "
        "trusted private network only; never expose it to the Internet or an untrusted "
        "network."
    ): (
        "Esta sesión autenticada usa HTTP local sin TLS. Mantén el puerto 8788 solo en "
        "una red privada de confianza; nunca lo expongas a Internet ni a una red no "
        "confiable."
    ),
    "Spotify authorization": "Autorización de Spotify",
    "Spotify uses Authorization Code + PKCE. Only the refresh credential is persisted under": (
        "Spotify usa Authorization Code + PKCE. Solo se guarda la credencial de renovación en"
    ),
    "access tokens remain memory-only.": "los tokens de acceso se mantienen solo en memoria.",
    "Return to status": "Volver al estado",
    "LAN development flow.": "Flujo de desarrollo en red local.",
    "Keep this administration tab open.": "Mantén abierta esta pestaña de administración.",
    "Open Spotify authorization": "Abrir autorización de Spotify",
    "Approve access in the new Spotify tab.": "Aprueba el acceso en la nueva pestaña de Spotify.",
    "The browser will try to open": "El navegador intentará abrir",
    "and may show an error.": "y puede mostrar un error.",
    "Copy the complete URL from that tab's address bar and paste it below.": (
        "Copia la URL completa de la barra de direcciones de esa pestaña y pégala abajo."
    ),
    "Complete callback URL": "URL de retorno completa",
    "Complete Spotify connection": "Completar conexión con Spotify",
    "Cancel and return to administration": "Cancelar y volver a administración",
    "Sign in": "Iniciar sesión",
    "Migrate credentials": "Migrar credenciales",
    "Change credentials": "Cambiar credenciales",
    "Confirm your current password. All sessions will be signed out.": (
        "Confirma tu contraseña actual. Se cerrarán todas las sesiones."
    ),
    "Set up administration": "Configurar administración",
    "Setup code": "Código de configuración",
    "Current administration password": "Contraseña de administración actual",
    "Enter the temporary code configured by the server operator.": (
        "Introduce el código temporal configurado por el administrador del servidor."
    ),
    "Confirm the current password to replace the deployment credential.": (
        "Confirma la contraseña actual para sustituir la credencial del despliegue."
    ),
    "Credential setup failed. Check your entries.": (
        "No se han configurado las credenciales. Comprueba los datos introducidos."
    ),
    "New password (at least 16 characters)": "Nueva contraseña (al menos 16 caracteres)",
    "Confirm password": "Confirmar contraseña",
    "Save credentials": "Guardar credenciales",
    "Administration credentials unavailable. Restart and inspect the server.": (
        "Credenciales de administración no disponibles. Reinicia y revisa el servidor."
    ),
    "Username": "Usuario",
    "Password": "Contraseña",
    "Back to Status": "Volver al estado",
    "Username or password is incorrect.": "El usuario o la contraseña no son correctos.",
    "Trusted LAN mode.": "Modo de red local de confianza.",
    (
        "Credentials and session traffic use local HTTP without TLS in this deployment. Keep port "
        "8788 only on a trusted private network."
    ): (
        "En esta instalación, las credenciales y el tráfico de sesión usan HTTP local sin TLS. "
        "Mantén el puerto 8788 únicamente en una red privada de confianza."
    ),
    "Use the administration credentials configured for this installation.": (
        "Usa las credenciales de administración configuradas en esta instalación."
    ),
    "Ready": "Disponible",
    "Degraded": "Degradado",
    "Writable": "Escritura disponible",
    "Unavailable": "No disponible",
    "Not configured": "Sin configurar",
    "Cycle running": "Ciclo en ejecución",
    "Scheduled": "Programado",
    "INSPECTION HOLD - Spotify writes suspended": (
        "MODO DE INSPECCIÓN - Escrituras en Spotify suspendidas"
    ),
    "Not run yet": "Aún no ejecutado",
    "Success": "Correcto",
    "Failed": "Error",
    "Operational": "Operativo",
    "Operator inspection - NOT production ready": (
        "Inspección del operador - NO listo para producción"
    ),
    "Runtime degraded": "Servicio degradado",
    "Cycle needs attention": "El ciclo requiere atención",
    "Not connected": "Sin conexión",
    "Connected": "Conectado",
    "Reauthorization required": "Es necesario volver a autorizar",
    "Authorization state error": "Error de estado de autorización",
    "Inspection hold active:": "Modo de inspección activo:",
    (
        "the scheduler and all administration writes are suspended. The healthcheck only certifies "
        "HTTP/storage availability. A separate exact-state CLI release and normal restart are "
        "required."
    ): (
        "El planificador y todas las escrituras de administración están suspendidos. La "
        "comprobación de salud solo certifica la disponibilidad HTTP y del almacenamiento. Se "
        "requiere una liberación mediante CLI con el estado exacto y un reinicio normal."
    ),
    "Live operational status": "Estado operativo en directo",
    "Your news playlists, always current.": "Tus listas de noticias, siempre al día.",
    (
        "A read-only view of the engine, Spotify connection, sources and published playlists. "
        "Detailed failure context stays inside authenticated administration."
    ): (
        "Vista de solo lectura del motor, la conexión con Spotify, las emisoras y las listas "
        "publicadas. Los detalles de los fallos quedan en la administración autenticada."
    ),
    (
        "Pre-release: built-in playlist templates and custom sources are supported; creating "
        "arbitrary new playlist templates is not available yet."
    ): (
        "Versión preliminar: se admiten plantillas de listas integradas y emisoras personalizadas; "
        "la creación de nuevas plantillas arbitrarias aún no está disponible."
    ),
    "Configuration and diagnostics are protected.": (
        "La configuración y los diagnósticos están protegidos."
    ),
    "Runtime summary": "Resumen del servicio",
    "Runtime": "Servicio",
    "Persistent storage": "Almacenamiento persistente",
    "Authorization state": "Estado de autorización",
    "Engine": "Motor",
    "Next run": "Próxima ejecución",
    "Scheduler interval": "Intervalo del motor",
    "Scheduler interval: {seconds} seconds · {source}": (
        "Intervalo del motor: {seconds} segundos · {source}"
    ),
    "Saved setting": "Ajuste guardado",
    "Deployment environment": "Configuración del despliegue",
    "Built-in default": "Valor predeterminado",
    "Runtime override": "Valor de ejecución",
    "Interval (seconds)": "Intervalo (segundos)",
    "Save scheduler interval": "Guardar intervalo del motor",
    "Changing the interval re-arms the wait without starting a Spotify cycle.": (
        "Cambiar el intervalo reprograma la espera sin iniciar un ciclo de Spotify."
    ),
    "Scheduler interval saved locally.": "Intervalo del motor guardado localmente.",
    (
        "Scheduler interval applied, but disk durability could not be confirmed. "
        "Inspect the saved setting before restarting."
    ): (
        "Intervalo aplicado, pero no se pudo confirmar su persistencia en disco. "
        "Comprueba el ajuste guardado antes de reiniciar."
    ),
    "Scheduler settings unavailable": "Ajustes del motor no disponibles",
    "Invalid scheduler interval": "Intervalo del motor no válido",
    "Scheduler interval save could not be confirmed; inspect state": (
        "No se pudo confirmar el guardado del intervalo; comprueba el estado"
    ),
    "Last cycle": "Último ciclo",
    "Started {start} · ended {end}": "Inicio {start} · fin {end}",
    "Skip to main content": "Saltar al contenido principal",
    "Scroll horizontally if needed to see all columns.": (
        "Desplázate horizontalmente si es necesario para ver todas las columnas."
    ),
    "Collection": "Recopilación",
    "Public-safe source health and catalogue freshness.": (
        "Estado de las emisoras y actualización del catálogo, sin datos sensibles."
    ),
    "Source": "Emisora",
    "Result": "Resultado",
    "Detector success": "Último éxito del detector",
    "Catalogue refresh": "Actualización del catálogo",
    "Spotify state": "Estado de Spotify",
    "Publishing": "Publicación",
    "Desired, verified and write state from the latest cycle.": (
        "Episodios deseados, verificados y estado de escritura del último ciclo."
    ),
    "Playlist": "Lista",
    "Last success": "Último éxito",
    "Items": "Episodios",
    "Write": "Escritura",
    "Read-only status · sensitive diagnostics are not exposed here.": (
        "Estado de solo lectura · los diagnósticos sensibles no se muestran aquí."
    ),
    "Version": "Versión",
    "Build": "Compilación",
    "No source cycle data yet.": "Todavía no hay datos de ciclos de emisoras.",
    "No playlist cycle data yet.": "Todavía no hay datos de ciclos de listas.",
    "Failed — see admin diagnostics": "Error — consulta los diagnósticos",
    "{count} cached / {requests} API requests": "{count} en caché / {requests} peticiones API",
    "Degraded — additions only": "Degradado — solo adiciones",
    "partial / unverified": "parcial / sin verificar",
    "added {count} (no removals)": "añadidos: {count} (sin eliminaciones)",
    "Preserved — blocked by {sources}": "Conservada — bloqueada por {sources}",
    "not evaluated / unverified": "sin evaluar / sin verificar",
    "preserved": "conservada",
    "unverified": "sin verificar",
    "{desired} desired / {applied} verified": "{desired} deseados / {applied} verificados",
    "updated": "actualizada",
    "unchanged": "sin cambios",
    "Invalid appearance selection": "Selección de apariencia no válida",
}


@contextmanager
def web_locale(language: str | None) -> Iterator[None]:
    """Apply a supported language for one request and restore the previous context."""
    selected = language if language is not None and language in LANGUAGE_LABELS else "en"
    token = _CURRENT_LANGUAGE.set(selected)
    try:
        yield
    finally:
        _CURRENT_LANGUAGE.reset(token)


def current_language() -> str:
    return _CURRENT_LANGUAGE.get()


def tr(message: str) -> str:
    """Translate a first-party text label, falling back to the original English."""
    if current_language() == "es":
        return _SPANISH.get(message, message)
    return message


def tr_html(message: str, **values: object) -> str:
    """Escape first-party UI text and mark translated spans in mixed-language pages."""
    translated = tr(message)
    rendered = translated.format(**values) if values else translated
    escaped = html.escape(rendered)
    if translated != message:
        return f'<span lang="{current_language()}">{escaped}</span>'
    return escaped
