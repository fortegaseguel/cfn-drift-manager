"""Console and report translations. AWS identifiers and raw evidence stay unchanged."""
import re
from html import escape, unescape

ES = {
    "Matched by unique resource identity": "Coincidencia por identidad única de recursos",

    "Indexing local templates": "Indexando templates locales",
    "Comparing local templates": "Comparando templates locales",
    "Local comparison": "Comparación local",
    "Local template reconciliation": "Conciliación de templates locales",
    "Templates scanned": "templates revisados",
    "Template section changes": "Cambios de secciones del template",
    "AWS drift status": "Estado de drift AWS",
    "Changed template paths": "Rutas modificadas del template",
    "Local templates without a stack-name match": "Templates locales sin coincidencia de nombre con un stack",
    "Other or unresolved local candidates": "Otros candidatos locales o coincidencias no resueltas",
    "listed": "Inventario completado", "AWS_ONLY": "Solo inventario AWS",
    "Show only differences and unverified resources": "Mostrar solo diferencias y recursos no verificados",

    "Connecting to AWS…": "Conectando con AWS…",
    "Unknown environment": "Ambiente no identificado",
    "Environment inherited from the active AWS profile": "Ambiente heredado del perfil AWS activo",
    "AWS account not connected": "Cuenta AWS sin conexión",
    "Select a working AWS profile in the top bar.": "Selecciona un perfil AWS válido en la barra superior.",
    "Could not connect to the active AWS profile.": "No se pudo conectar con el perfil AWS activo.",
    "Environment could not be inferred from the active profile. Configure an account mapping at startup.": "No se pudo inferir el ambiente del perfil activo. Configura la asociación de cuenta al iniciar la herramienta.",

    "Enter name or ARN manually": "Introducir nombre o ARN manualmente", "Refresh stacks": "Actualizar stacks",
    "Nested": "Anidado", "{shown} of {total} stacks in this profile and region": "{shown} de {total} stacks en este perfil y región",
    "Loading AWS stacks…": "Cargando stacks de AWS…",
    "Could not list stacks. Enter a name or ARN manually.": "No se pudieron listar los stacks. Introduce el nombre o ARN manualmente.",
    "Browse…": "Examinar…", "Select a folder in your desktop dialog…": "Selecciona una carpeta en el diálogo de tu escritorio…",
    "Folder selected. Click Link directory to confirm.": "Carpeta seleccionada. Pulsa Vincular carpeta para confirmar.",
    "Folder selection cancelled.": "Selección de carpeta cancelada.",
    "No graphical desktop available; enter the directory path manually.": "No hay escritorio gráfico disponible; introduce la ruta manualmente.",
    "No native folder selector available. Install zenity, kdialog or Python Tk, or enter the path manually.": "No hay selector de carpetas disponible. Instala zenity, kdialog o Python Tk, o introduce la ruta manualmente.",
    "Native folder selector failed; enter the path manually or check your desktop session.": "Falló el selector nativo. Introduce la ruta manualmente o revisa tu sesión gráfica.",
    "Folder selection timed out; try again or enter the path manually.": "Se agotó el tiempo de selección. Reintenta o introduce la ruta manualmente.",

    "Browse environment templates": "Explorar templates del ambiente",
    "AWS account": "Cuenta AWS",
    "Scan limit reached; inventory is incomplete.": "Se alcanzó el límite de búsqueda; el inventario está incompleto.",
    "AWS stack listing unavailable": "No se pudo listar los stacks de AWS",
    "{count} templates · {excluded} files in other environments · {unreadable} non-template/unreadable files skipped": "{count} templates · {excluded} archivos de otros ambientes · {unreadable} archivos inválidos u omitidos",
    "Search template or stack": "Buscar template o stack",
    "Project": "Proyecto", "All projects": "Todos los proyectos",
    "Stack match": "Coincidencia con stack", "All templates": "Todos los templates",
    "Name match": "Coincidencia de nombre", "No name match": "Sin coincidencia de nombre",
    "Template": "Template", "Environment": "Ambiente", "Actions": "Acciones",
    "Review template": "Revisar template", "Full local template": "Template local completo",
    "Stack to compare": "Stack a comparar", "Choose a stack": "Seleccionar stack",
    "Audited": "Auditado", "Compare / audit stack": "Comparar / auditar stack",
    "Run the audit, then return to the template inventory to compare.": "Ejecuta la auditoría y vuelve al inventario de templates para comparar.",
    "Choose the AWS account environment first": "Primero configura el ambiente de la cuenta AWS",

    "Use AWS values for conflicting local literals": "Usar valores AWS en literales locales en conflicto",
    "Conflicting local literals will be replaced in the candidate only.": "Los literales locales en conflicto se reemplazarán únicamente en el candidato.",

    "Local template sources": "Templates locales", "Template directory": "Carpeta de templates",
    "AWS account environment": "Ambiente de la cuenta AWS", "Link directory": "Vincular carpeta",
    "The directory is read locally. Automatic matching uses the account environment and stack name; ambiguous matches require selection.": "La carpeta se lee localmente. La búsqueda usa el ambiente de la cuenta y el nombre del stack; las coincidencias ambiguas requieren selección.",
    "auto": "Automático", "production": "Producción", "development": "Desarrollo", "staging": "Staging", "shared": "Compartido",
    "Compare local and deployed templates": "Comparar templates local y desplegado",
    "Deployed template": "Template desplegado", "Local template": "Template local", "Local source": "Fuente local",
    "Searching local templates…": "Buscando templates locales…", "Absent": "Ausente",
    "environment_required": "Configura el ambiente de la cuenta", "not_configured": "Sin carpeta vinculada",
    "not_found": "Sin coincidencias", "ambiguous": "Coincidencias ambiguas", "matched": "Vinculado",
    "scan_limit": "Límite de búsqueda alcanzado; selecciona una ruta manual", "error": "Error",
    "Matching templates": "Templates coincidentes", "Relative template path": "Ruta relativa al directorio",
    "Bind selected template": "Vincular template seleccionado", "Bind path": "Vincular ruta",
    "Resolved stack expectations": "Valores esperados resueltos por CloudFormation",
    "Local vs deployed changes": "Cambios locales frente al despliegue",
    "Local and deployed resource definitions match.": "Las definiciones local y desplegada coinciden.",
    "Local changes": "Cambios locales", "Search logical ID or status": "Buscar ID lógico o estado",
    "Show only source differences": "Mostrar solo diferencias de templates", "Other template sections": "Otras secciones del template",
    "LOCAL_ONLY": "Solo local", "DEPLOYED_ONLY": "Solo desplegado", "MATCH": "Coincide", "CHANGED": "Modificado",
    "Keep local · deployment proposal": "Mantener local · propuesta de despliegue",
    "Keep deployed · local proposal": "Mantener desplegado · propuesta local",
    "Keep deployed template": "Mantener template desplegado", "Keep local template": "Mantener template local",
    "Saves a new candidate only. Review dependencies and deploy through your normal workflow.": "Solo guarda un candidato nuevo. Revisa las dependencias y despliega por tu flujo habitual.",

    "Manual review · save evidence": "Revisión manual · guardar evidencia",
    "Save review bundle": "Guardar revisión",
    "Automatic action is blocked. Prepare a manual review with evidence and suggested corrections.": "La acción automática está bloqueada. Prepara una revisión manual con evidencia y correcciones sugeridas.",
    "Open manual review": "Abrir revisión manual",
    "Manual review": "Revisión manual",
    "Saves evidence and suggested corrections locally. No AWS changes or template deployment.": "Guarda evidencia y correcciones sugeridas localmente. No modifica AWS ni despliega templates.",
    "Manual review saved locally. Use the recommendations in your deployment workflow.": "Revisión manual guardada localmente. Usa las recomendaciones en tu flujo de despliegue.",

    "Language": "Idioma", "AWS profile": "Perfil AWS", "Default credential chain": "Cadena de credenciales predeterminada",
    "Region": "Región", "Profile": "Perfil", "Scope": "Alcance", "Generated (UTC)": "Generado (UTC)",
    "CloudFormation drift": "Drift de CloudFormation", "CloudFormation drift audit": "Auditoría de drift de CloudFormation",
    "Toggle navigation": "Alternar navegación", "Console navigation": "Navegación de la consola",
    "Audit": "Auditoría", "Plan & Repair": "Planificar y reparar", "Verify": "Verificar", "Investigate": "Investigar",
    "Local session": "Sesión local", "Reports and template proposals stay on this machine.": "Los informes y propuestas de templates permanecen en este equipo.",
    "Audit stacks": "Auditar stacks", "Audit configuration": "Configuración de auditoría", "Stack name, ARN or all": "Nombre del stack, ARN o all",
    "Run audit": "Ejecutar auditoría", "Cancel audit": "Cancelar auditoría", "Audit progress": "Progreso de auditoría",
    "Verify resource": "Verificar recurso", "Stack": "Stack", "Logical ID": "ID lógico", "Stack name or ARN": "Nombre del stack o ARN",
    "Resource logical ID": "ID lógico del recurso", "Investigate deletion": "Investigar eliminación",
    "SQS only. CloudTrail Event History covers the last 90 days. Historical Logs Insights queries may incur charges.": "Solo SQS. El historial de eventos de CloudTrail cubre los últimos 90 días. Las consultas históricas de Logs Insights pueden generar cargos.",
    "CloudWatch log group (optional)": "Grupo de logs de CloudWatch (opcional)", "UTC date": "Fecha UTC",
    "Accept possible Logs Insights charges": "Aceptar posibles cargos de Logs Insights", "Latest report": "Último informe",
    "No audit yet": "Sin auditoría previa", "All non-deleted stacks in selected region": "Todos los stacks no eliminados de la región seleccionada",
    "Executive summary": "Resumen ejecutivo", "Stacks": "Stacks", "Resources": "Recursos", "In sync": "Sin diferencias",
    "Drifted / Modified": "Desviados / Modificados", "Deleted": "Eliminados", "Not verified / other": "No verificados / Otros",
    "Stack errors": "Errores de stack", "Stack results": "Resultados por stack",
    "Run an audit to populate this inventory.": "Ejecuta una auditoría para completar este inventario.",
    "No stacks were returned. No compliance conclusion can be made.": "No se encontraron stacks. No se puede concluir que estén sincronizados.",
    "Stack overview": "Resumen de stacks", "Status": "Estado", "Other": "Otros", "Search stacks": "Buscar stacks",
    "Search stacks…": "Buscar stacks…", "Filter by stack status": "Filtrar por estado del stack",
    "All statuses": "Todos los estados", "Drifted": "Con drift", "Review": "Revisar", "Audit error": "Error de auditoría",
    "Findings by status": "Hallazgos por estado", "Resource inventory": "Inventario de recursos",
    "No property differences reported.": "No se informaron diferencias de propiedades.", "Review live differences": "Revisar diferencias en AWS",
    "Back to stack overview": "Volver al resumen de stacks", "No resources inventoried.": "No se inventariaron recursos.",
    "Generated locally by CFN Drift Manager · Audit snapshot. Live reviews recheck AWS before any action.": "Generado localmente por CFN Drift Manager · Instantánea de auditoría. La revisión en vivo vuelve a comprobar AWS antes de actuar.",
    "Download PDF": "Descargar PDF", "Downloading PDF…": "Descargando PDF…", "PDF downloaded.": "PDF descargado.",
    "Search findings": "Buscar hallazgos", "Stack, resource, type or property…": "Stack, recurso, tipo o propiedad…",
    "Resource type": "Tipo de recurso", "Resource": "Recurso", "Differences": "Diferencias", "All resources": "Todos los recursos",
    "All stacks": "Todos los stacks", "Filter by finding status": "Filtrar por estado del hallazgo",
    "Filter by stack": "Filtrar por stack", "No matching findings.": "No hay hallazgos que coincidan.",
    "Clear filters": "Limpiar filtros", "Showing {shown} of {total}": "Mostrando {shown} de {total}",
    "Page {page} of {pages}": "Página {page} de {pages}", "Previous": "Anterior", "Next": "Siguiente",
    "Resource identifiers": "Identificadores del recurso", "Reported differences": "Diferencias informadas",
    "Page": "Página", "Complete audit snapshot": "Instantánea completa de auditoría",
    "CloudFormation checks explicitly declared properties for supported resources. IN_SYNC does not guarantee application health or absence of undeclared differences. Unknown, unchecked and unsupported resources require review. Property values are intentionally omitted; the inventory includes reported property paths and change kinds.": "CloudFormation comprueba las propiedades declaradas explícitamente de los recursos compatibles. IN_SYNC no garantiza la salud de la aplicación ni la ausencia de diferencias no declaradas. Los recursos desconocidos, no verificados o no compatibles requieren revisión. Los valores de propiedades se omiten intencionalmente; se incluyen las rutas y tipos de cambio informados.",
    "not reported": "no informado", "Request failed": "La solicitud falló", "Stack expected": "Esperado por el stack", "AWS actual": "Real en AWS",
    "Refreshing resource from AWS…": "Consultando recurso en AWS…", "Live status": "Estado actual", "Original template": "Template original",
    "No property differences returned by the current detection.": "La detección actual no devolvió diferencias de propiedades.",
    "Original deployed resource definition": "Definición original del recurso desplegado",
    "Keep template · plan AWS repair": "Conservar template · planificar reparación en AWS",
    "Keep AWS reality · propose template": "Conservar realidad de AWS · proponer template",
    "Preparing fresh plan…": "Preparando un plan actualizado…", "Type confirmation": "Escribir confirmación",
    "Apply to AWS": "Aplicar en AWS", "Save candidate template": "Guardar template candidato",
    "Prepare a new plan before retrying.": "Prepara un nuevo plan antes de reintentar.",
    "Type {confirmation} to confirm:": "Escribe {confirmation} para confirmar:",
    "Switch AWS profile? The current audit view and pending plans will be cleared.": "¿Cambiar perfil AWS? Se limpiarán la vista de auditoría y los planes pendientes.",
    "Cancelling audit…": "Cancelando auditoría…", "Working…": "Procesando…",
    "Confirm possible Logs Insights charges first.": "Primero confirma los posibles cargos de Logs Insights.",
    "Restore AWS to template": "Restaurar AWS según el template",
    "Only supported SQS adapters can apply changes. State is rechecked before writing.": "Solo los adaptadores SQS compatibles pueden aplicar cambios. El estado se vuelve a comprobar antes de escribir.",
    "Adopt AWS reality": "Adoptar la realidad de AWS",
    "Saves a NEW JSON template candidate locally. Does not deploy or edit your source repository.": "Guarda un NUEVO template candidato JSON local. No despliega ni modifica el repositorio fuente.",
    "Repair attempted; verification result below.": "Reparación intentada; resultado de verificación a continuación.",
    "Candidate saved locally. Review and deploy through your normal CloudFormation workflow.": "Candidato guardado localmente. Revisa y despliega mediante tu flujo habitual de CloudFormation.",
    "Discovering stacks": "Descubriendo stacks", "Listing resources": "Listando recursos", "Starting drift detection": "Iniciando detección de drift",
    "Waiting for CloudFormation": "Esperando CloudFormation", "Fetching drift results": "Obteniendo resultados de drift",
    "Stack processed": "Stack procesado", "Stack error": "Error de stack", "Writing report": "Escribiendo informe",
    "Ready": "Listo", "Cancelling audit locally…": "Cancelando auditoría localmente…",
    "Audit cancelled. No incomplete report saved. AWS detections already started may continue.": "Auditoría cancelada. No se guardó un informe incompleto. Las detecciones iniciadas en AWS pueden continuar.",
}


def language(value):
    return "es" if value == "es" else "en"


def tr(lang, text):
    return ES.get(text, text) if lang == "es" else text


def static_markup(lang, markup):
    """Translate only trusted UI markup before inserting any AWS data."""
    if lang != "es":
        return markup
    def text(match):
        raw = match.group(1)
        stripped = raw.strip()
        translated = tr(lang, unescape(stripped))
        if translated == unescape(stripped):
            return match.group(0)
        return ">" + raw.replace(stripped, escape(translated), 1) + "<"
    def attr(match):
        return match.group(1) + '="' + escape(tr(lang, unescape(match.group(2))), quote=True) + '"'
    markup = re.sub(r">([^<>]+)<", text, markup)
    return re.sub(r'(aria-label|placeholder|title)="([^"]*)"', attr, markup)

ES.update({
    "Home":"Inicio","Account overview":"Resumen de la cuenta","Local templates":"Templates locales",
    "Stacks and tags":"Stacks y etiquetas","Selected stacks":"stacks seleccionados",
    "Matching selected stacks…":"Buscando templates de los stacks seleccionados…",
    "Create local template":"Crear template local","Loading audit snapshot…":"Cargando resultado de auditoría…",
    "No editable property differences in this audit.":"No hay diferencias de propiedades editables en esta auditoría.",
    "Keep this value":"Conservar este valor","Final value (JSON)":"Valor final (JSON)","Remove property":"Eliminar propiedad",
    "Staged":"Pendiente de aplicar","Stage manual value":"Añadir valor manual","Remove decision":"Quitar decisión",
    "Decision removed":"Decisión eliminada","Pending changes":"Cambios pendientes","Staged decisions":"decisiones pendientes",
    "Save template":"Guardar template","Deploy":"Desplegar","Save new files":"Guardar archivos nuevos",
    "Preparing drift-aware change sets…":"Preparando Change Sets con detección de drift…",
    "Review every change, including unexpected changes, replacements and ignored properties. Deployment is not atomic across stacks.":"Revisa todos los cambios, incluidos los imprevistos, reemplazos y propiedades ignoradas. El despliegue entre stacks no es atómico.",
    "Execute change sets":"Ejecutar Change Sets",
    "Resolved or inherited value: edit the final JSON manually to preserve template semantics":"Valor resuelto o heredado: edita el JSON final manualmente para conservar la semántica del template.",
    "No live audit evidence available. Run a new audit.":"No hay evidencia de auditoría en memoria. Ejecuta una auditoría nueva.",
    "Template snapshot unavailable. Run a new audit after linking the template directory.":"No hay una copia del template auditado. Ejecuta otra auditoría después de vincular la carpeta."
})
ES.update({
    "Local templates without a matching stack":"Templates locales sin stack asociado",
    "The candidate uses the deployed template plus staged decisions. Unselected local edits are not included.":"El candidato parte del template desplegado e incorpora las decisiones pendientes. No incluye cambios locales que no seleccionaste.",
    "Replace audited local file (backup created)":"Reemplazar el archivo local auditado (se crea respaldo)",
    "Save template files":"Guardar archivos de template"
})
ES.update({"Review differences":"Revisar diferencias","Generated locally by CFN Drift Manager · Audit snapshot.":"Generado localmente por CFN Drift Manager · Resultado de auditoría."})
ES.update({"Run the audit to capture the linked template.":"Ejecuta la auditoría para capturar el template vinculado."})
ES.update({
    "Approved decisions":"decisiones aprobadas","Approved":"Aprobado","Not approved":"Sin aprobar",
    "Approve individual decisions or a whole stack. Unapproved stacks will not be deployed.":"Aprueba decisiones individuales o un stack completo. Los stacks sin aprobar no se desplegarán.",
    "Approve at least one pending change first":"Aprueba al menos un cambio pendiente.",
    "Resolve and approve all detected drift properties in each targeted stack before deployment":"Resuelve y aprueba todas las propiedades desviadas del stack que vas a desplegar."
})
ES.update({"Stack results":"Resultados de stacks","Stack name":"Nombre del stack","Select":"Seleccionar",
           "Select all stacks in this region":"Seleccionar todos los stacks de esta región",
           "Clear selection":"Limpiar selección","Nested stack":"Stack anidado",
           "No matching stacks.":"No hay stacks que coincidan."})
ES.update({
    "Choose a relative YAML path (.yaml or .yml) inside the linked directory":"Elige una ruta YAML relativa (.yaml o .yml) dentro de la carpeta vinculada.",
    "Choose a relative YAML path (.yaml or .yml) for each stack":"Elige una ruta YAML relativa (.yaml o .yml) para cada stack.",
    "Relative YAML path (.yaml or .yml)":"Ruta YAML relativa (.yaml o .yml)",
    "Save a new YAML file instead of overwriting a JSON template":"Guarda un archivo YAML nuevo en lugar de sobrescribir el template JSON.",
    "Saves a NEW YAML template candidate locally. Does not deploy or edit your source repository.":"Guarda un NUEVO template candidato YAML local. No despliega ni modifica tu repositorio fuente."
})
ES.update({
    "Stack selection":"Selección de stacks","Resource selection":"Selección de recursos",
    "Search resources":"Buscar recursos","Logical ID, stack, type or physical ID":"ID lógico, stack, tipo o ID físico",
    "Load resources":"Cargar recursos","Stop loading":"Detener carga","Resource results":"Resultados de recursos",
    "Select matching resources":"Seleccionar recursos coincidentes","Logical ID / Stack":"ID lógico / stack",
    "Load resources from the selected stacks.":"Carga los recursos de los stacks seleccionados.",
    "Loading resources…":"Cargando recursos…","No matching resources.":"No hay recursos coincidentes.",
    "Selected resources":"recursos seleccionados","Resource inventory loaded.":"Inventario de recursos cargado.",
    "Inventory loading stopped.":"Carga de inventario detenida.","Stopping after the current request…":"Deteniendo después de la consulta actual…",
    "Verify selected resources":"Verificar recursos seleccionados","Investigate selected resources":"Investigar recursos seleccionados",
    "Evidence source":"Fuente de evidencia","CloudTrail Event History (90 days)":"Historial de eventos CloudTrail (90 días)",
    "Historical CloudWatch Logs Insights":"Histórico de CloudWatch Logs Insights","CloudWatch log group":"Grupo de logs de CloudWatch",
    "Enter a log group, date and confirm possible charges.":"Ingresa grupo de logs, fecha y confirma posibles cargos.",
    "Events found":"Eventos encontrados","Coverage":"Cobertura","Time (UTC)":"Hora (UTC)","Principal":"Identidad",
    "Source IP":"IP de origen","Result":"Resultado","No error reported":"Sin error informado",
    "No matching events in the available history.":"No hay eventos coincidentes en el historial disponible.",
    "Completed":"Completado","Cancelled":"Cancelado","Cancelling…":"Cancelando…",
    "Load the resource inventory before running diagnostics":"Carga el inventario de recursos antes de ejecutar el diagnóstico.",
    "Select between 1 and 1000 resources":"Selecciona entre 1 y 1000 recursos."
})

ES.update({"Cancel operation":"Cancelar operación"})
ES.update({
    "Settings":"Configuración","Global template configuration":"Configuración global de templates",
    "Link one directory for all tools. The active AWS profile determines the environment.":"Vincula una carpeta para todas las herramientas. El profile de AWS activo determina el ambiente.",
    "No directory linked":"Sin carpeta vinculada","Manage directory in Settings":"Administrar carpeta en Configuración",
    "Directory linked.":"Carpeta vinculada.","Directory unlinked.":"Carpeta desvinculada.",
    "Pending decisions kept; approve them again before deployment.":"Decisiones pendientes conservadas; vuelve a aprobarlas antes de desplegar.",
    "Directory changes are paused while an operation runs. Your selections and results remain available.":"Los cambios de carpeta están pausados mientras se ejecuta una operación. Se conservan tus selecciones y resultados.",
    "Changing the directory keeps the audit and staged values, but requires fresh approval. Previously exported audit reports are unchanged.":"Cambiar la carpeta conserva la auditoría y los valores pendientes, pero requiere una nueva aprobación. Los informes exportados anteriormente no cambian.",
    "Local template linked. Existing AWS audit is unchanged.":"Template local vinculado. La auditoría de AWS no cambia.",
    "Link a template directory in Settings.":"Vincula una carpeta de templates en Configuración.",
    "Select stacks to see their local templates.":"Selecciona stacks para ver sus templates locales.",
    "Template actions are paused while an operation runs.":"Las acciones de templates están pausadas mientras se ejecuta una operación.",
    "How to use this tool":"Cómo utilizar esta herramienta",
    "Review the current AWS account and the last audit at a glance.":"Revisa la cuenta AWS activa y los resultados de la última auditoría.",
    "Counts stacks and compatible local templates for the selected profile and region.":"Cuenta los stacks y templates locales compatibles con el profile y región seleccionados.",
    "Expand a stack to inspect its status and AWS tags.":"Expande un stack para revisar su estado y etiquetas en AWS.",
    "Shows the latest audit totals. Select a count to open its resource list.":"Muestra los totales de la última auditoría. Selecciona una cifra para abrir sus recursos.",
    "Compare CloudFormation's deployed template, AWS resources and the linked local template to detect drift.":"Compara el template desplegado, los recursos reales de AWS y el template local vinculado para detectar desviaciones.",
    "Filter the account's stacks by name or ARN. Check one, several or all stacks in the current region.":"Filtra los stacks de la cuenta por nombre o ARN. Selecciona uno, varios o todos los de la región.",
    "Reload the stack inventory without changing the profile.":"Actualiza el inventario de stacks sin cambiar de profile.",
    "Find or create the corresponding YAML template for the selected stack using the global directory.":"Busca o crea el template YAML correspondiente al stack seleccionado usando la carpeta global.",
    "Detect drift and capture the current inventory. Cancel stops local processing; work already started in AWS may continue.":"Detecta desviaciones y registra el inventario actual. Cancelar detiene el procesamiento local; las tareas iniciadas en AWS pueden continuar.",
    "Export the latest completed audit without raw property values.":"Exporta la última auditoría completada sin los valores sensibles de las propiedades.",
    "Review the audit findings, decide what each property should be and apply only approved changes.":"Revisa los hallazgos, decide qué valor debe tener cada propiedad y aplica solo los cambios aprobados.",
    "Choose the local template, deployed template or actual AWS value; the choice is staged, not applied immediately.":"Elige el valor del template local, desplegado o real de AWS; la decisión queda pendiente y no se aplica inmediatamente.",
    "Edit an individual property manually; JSON is the editor format, not the saved template format.":"Edita manualmente una propiedad; JSON es el formato del editor, no del template guardado.",
    "Approve individual decisions or a complete stack. Unapproved stacks remain unchanged.":"Aprueba decisiones individuales o un stack completo. Los stacks sin aprobar permanecen intactos.",
    "Write the approved candidate to YAML locally, optionally replacing an audited YAML file with a backup.":"Guarda el candidato aprobado en YAML local, con opción de reemplazar un archivo YAML auditado creando un respaldo.",
    "Prepare a drift-aware Change Set, inspect its impact and confirm execution. All detected drift in a targeted stack must be resolved and approved.":"Prepara un Change Set con detección de drift, revisa su impacto y confirma su ejecución. Todas las desviaciones del stack objetivo deben resolverse y aprobarse.",
    "Recheck selected resources against CloudFormation and compare current values without modifying AWS.":"Vuelve a comprobar los recursos seleccionados contra CloudFormation y compara valores actuales sin modificar AWS.",
    "Choose stacks, load their resources and search by logical ID, type or physical ID. Select one or several resources.":"Elige stacks, carga sus recursos y busca por ID lógico, tipo o ID físico. Selecciona uno o varios recursos.",
    "Run a fresh drift check for each resource. Expand a result to compare local, deployed and actual values when available.":"Ejecuta una nueva detección por recurso. Expande el resultado para comparar los valores local, desplegado y real cuando estén disponibles.",
    "Stop local processing and retain completed results. An AWS request already started may continue.":"Detiene el procesamiento local y conserva los resultados completados. Una consulta iniciada en AWS puede continuar.",
    "Look for evidence of SQS queue deletion in AWS logs, including who performed the action and when.":"Busca evidencia de eliminación de colas SQS en los logs de AWS, incluyendo quién realizó la acción y cuándo.",
    "Select SQS queues from the inventory of the chosen stacks.":"Selecciona colas SQS del inventario de los stacks elegidos.",
    "Search recent management events in the active account and region.":"Busca eventos de administración recientes en la cuenta y región activas.",
    "Choose a CloudWatch log group and start date to search older retained events. Queries may incur charges.":"Elige un grupo de logs de CloudWatch y una fecha inicial para buscar eventos históricos conservados. Las consultas pueden generar cargos.",
    "Show matching deletion events with timestamp, identity, source IP and request details. No matching events do not prove that no deletion occurred.":"Muestra eventos de eliminación coincidentes con fecha, identidad, IP de origen y detalles. La ausencia de eventos no demuestra que no haya ocurrido una eliminación.",
    "Stop local processing and retain completed results. A historical AWS query may continue.":"Detiene el procesamiento local y conserva los resultados completados. Una consulta histórica iniciada en AWS puede continuar.",
    "Configure the shared local template directory once for all tools.":"Configura una sola carpeta de templates locales para todas las herramientas.",
    "Choose the root containing project and environment directories. The active AWS profile determines compatible templates.":"Elige la carpeta raíz que contiene los proyectos y ambientes. El profile activo de AWS determina los templates compatibles.",
    "Open the operating system folder picker.":"Abre el selector de carpetas del sistema operativo.",
    "Save the source locally without reloading the page. Leave the field empty to unlink.":"Guarda la fuente en la configuración local sin recargar la página. Deja el campo vacío para desvincularla.",
    "Pending decisions":"Decisiones pendientes",
    "Changing the linked directory preserves staged values and the AWS audit. Approvals must be reviewed again before deployment.":"Cambiar la carpeta vinculada conserva los valores pendientes y la auditoría de AWS. Debes revisar y aprobar nuevamente antes del despliegue."
})

ES.update({
    "Select and approve":"Seleccionar y aprobar",
    "Approve edited value":"Aprobar valor editado",
    "Approved — ready to save or deploy":"Aprobado — listo para guardar o desplegar",
    "Select an approval checkbox below before saving or deploying.":"Aprueba al menos una decisión antes de guardar o desplegar.",
    "Choose template destinations":"Elegir destinos de los templates",
    "Destination folder":"Carpeta de destino",
    "YAML filename":"Nombre del archivo YAML",
    "Templates saved":"Templates guardados",
    "Deployment target":"Destino del despliegue",
    "Default AWS credentials":"Credenciales AWS predeterminadas",
    "Choose and approve a value from a source, or approve your edited value. AWS is unchanged until deployment.":"Selecciona y aprueba un valor de origen o el valor editado. AWS no cambia hasta el despliegue.",
    "Choose a YAML destination for each approved stack":"Elige un destino YAML para cada stack aprobado",
    "Choose a destination folder and YAML filename":"Elige una carpeta y un nombre de archivo YAML",
    "Choose an absolute destination folder":"Elige una ruta de carpeta absoluta",
    "Choose an existing folder and a new YAML filename":"Elige una carpeta existente y un nombre de archivo YAML nuevo",
    "AWS deployment context changed; prepare a new change set":"Cambió la cuenta, perfil o región de AWS; prepara otro Change Set",
    "Stack account or region does not match the selected AWS profile":"La cuenta o región del stack no coincide con el perfil AWS seleccionado",
    "Update AWS CLI v2 to support drift-aware change sets; no regular deployment was attempted":"Actualiza AWS CLI v2 para usar Change Sets con drift; no se intentó un despliegue normal"
})
