# Futbase 7-11 · Conector automático Liga Educa

## Qué hace este proyecto
- Consulta la URL pública de Liga Educa configurada en `FUTBASE_LEAGUE_URL`.
- Extrae equipos, escudos disponibles en el HTML, jornadas, fechas, horarios, marcadores y estados publicados.
- Expone `POST /api/cron-sync`, protegido con `CRON_SECRET`.
- Reenvía los datos a un endpoint privado de Futbase mediante `FUTBASE_SYNC_URL` y `FUTBASE_SYNC_TOKEN`.
- No necesita que nadie entre en esta web ni pulse un botón.

**Importante:** este ZIP no contiene el backend de la aplicación Futbase. Por tanto, no puede inventar ni crear el endpoint receptor de Futbase. Para completar la sincronización real, el backend de Futbase debe proporcionar un endpoint que acepte el contrato JSON descrito abajo. No se debe conectar a producción hasta que el equipo de Futbase confirme ese endpoint y su autenticación.

## Variables de entorno en Render (servicio web del conector)
Configurar:
- `FUTBASE_LEAGUE_URL`: URL completa del grupo de Liga Educa.
- `FUTBASE_SYNC_URL`: URL HTTPS del endpoint receptor que debe facilitar/crear Futbase.
- `FUTBASE_SYNC_TOKEN`: secreto compartido con el backend Futbase.
- `CRON_SECRET`: secreto aleatorio largo para autorizar las llamadas de Render Cron.

No poner contraseñas de padres, usuarios ni credenciales de Liga Educa aquí.

## Tareas programadas en Render
Crear dos Render Cron Jobs que llamen al servicio web desplegado. En ambos configurar `CRON_SECRET` con el mismo valor del servicio web.

Comando:
```sh
curl --fail --silent --show-error -X POST "$CONNECTOR_URL/api/cron-sync" -H "X-Cron-Secret: $CRON_SECRET"
```
Configurar también `CONNECTOR_URL` con la URL pública del servicio web, por ejemplo `https://futbase-importador-liga-educa.onrender.com`.

Horarios cron en UTC:
- Viernes, sábado, domingo y lunes: `0 */6 * * 5,6,0,1` (cada 6 horas).
- Martes, miércoles y jueves: `0 5 * * 2-4` (una vez al día, a las 05:00 UTC).

Render usa UTC. En España la hora local cambia con el horario de verano/invierno.

## Contrato que enviará el conector a Futbase
Petición `POST` con `Authorization: Bearer <FUTBASE_SYNC_TOKEN>` y JSON:
```json
{
  "source": "liga_educa",
  "competition_params": {},
  "teams": [
    {"name": "Nombre equipo", "profile_url": "https://...", "crest_url": "https://..."}
  ],
  "rounds": [
    {
      "number": 1,
      "date": "fecha publicada",
      "matches": [
        {
          "home": "Equipo local",
          "away": "Equipo visitante",
          "day_label": "Sáb 28",
          "time": "10:00",
          "score": "2 - 1",
          "status": "Finalizado",
          "date": "fecha jornada"
        }
      ]
    }
  ],
  "fetched_at": "fecha ISO-8601"
}
```

El endpoint receptor debe hacer una actualización idempotente: actualizar partidos existentes usando identificadores estables de competición/jornada/encuentro, sin duplicarlos; actualizar solo horarios, fechas, estados, resultados y escudos. No debe modificar usuarios, contraseñas, roles, equipos vinculados a cuentas ni estadísticas manuales de Futbase.

## Endpoints de comprobación
- `GET /health`: estado del conector.
- `POST /api/inspect`: lectura manual técnica de una URL permitida de Liga Educa.
- `POST /api/cron-sync`: sincronización programada, requiere `X-Cron-Secret`.

## Despliegue
Build: `pip install -r requirements.txt`
Start: `gunicorn app:app`

## Limitaciones que deben verificarse
La extracción depende del HTML público que entregue Liga Educa al servidor. Si Liga Educa carga parte de los partidos/escudos con JavaScript o cambia su HTML, habrá que adaptar el extractor. Los escudos se envían solo cuando aparecen como imágenes dentro del enlace de equipo; si Liga Educa los publica en otra estructura, habrá que ajustar ese selector.
