# Sistema de Citas Médicas y Laboratorio (Opción 4)

## 1. Datos del equipo

| Nombre completo               | No. de Control |
| ----------------------------- | -------------- |
| Luis Américo Casas Vázquez    | 22140750       |
| Fernanda Michelle Ruiz Avilés | 22140756       |

## 2. Descripción y arquitectura del sistema

El sistema administra médicos, pacientes y horarios. Citas consulta a los servicios de Médicos y Pacientes, reserva el horario, solicita el cobro simulado y confirma la cita. El Orquestador aplica una tarifa de demostración de **$500 MXN** por consulta. Una restricción en SQLite impide que un paciente reserve dos citas a la misma hora, incluso con médicos distintos.

Cada servicio administra su propia base SQLite con SQLAlchemy. Las llamadas HTTP entre servicios usan HTTPX. Tras confirmar la cita, el Orquestador publica directamente `cita.confirmada`. El consumidor de Recordatorios simula el envío del correo y guarda el resultado. Laboratorio valida la cita por HTTP, registra la orden y la procesa en segundo plano. El pago rechazado libera el horario. Si se aprueba el pago y falla el registro de la cita, Citas solicita el reembolso y cancela o libera el horario.

![Arquitectura del sistema con los seis servicios, bases, rutas HTTP y topología RabbitMQ](docs/arquitectura.png)

| Evento           | Exchange directo      | Clave de enrutamiento | Cola principal        | Exchange de fallos | Clave de fallos | DLQ               |
| ---------------- | --------------------- | --------------------- | --------------------- | ------------------ | --------------- | ----------------- |
| Cita confirmada  | `citas_eventos`       | `cita.confirmada`     | `recordatorios_queue` | `citas_dlx`        | `fallido`       | `citas_dlq`       |
| Orden registrada | `laboratorio_eventos` | `orden.registrada`    | `laboratorio_queue`   | `laboratorio_dlx`  | `fallido`       | `laboratorio_dlq` |

Las colas son duraderas. Los consumidores confirman cada mensaje procesado y rechazan sin reencolar los que agotan tres intentos. Las API de Recordatorios y Laboratorio inician sus consumidores en un hilo administrado por el ciclo de vida de FastAPI. Si falla la publicación de una cita confirmada, `GET /notificaciones` permite consultar el registro pendiente y `POST /notificaciones/{id}/reintentar` volver a publicarlo.

## 3. Catálogo de microservicios y puertos

| Puerto | Servicio          | Base SQLite        | Endpoints principales                                                                                                                                                          | RabbitMQ                      |
| ------ | ----------------- | ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------- |
| 8001   | Médicos y Agendas | `medicos.db`       | `GET/POST /medicos`, `GET/PUT/DELETE /medicos/{id}`, `GET/POST /horarios`, `GET /horarios/disponibles`, `PATCH /horarios/{id}/bloquear`, `/confirmar`, `/liberar`, `/cancelar` | N/A                           |
| 8002   | Pacientes         | `pacientes.db`     | `GET/POST /pacientes`, `GET/PUT/DELETE /pacientes/{id}`                                                                                                                        | N/A                           |
| 8003   | Citas             | `citas.db`         | `GET/POST /citas`, `GET /citas/{id}`, `GET /notificaciones`, `POST /notificaciones/{id}/reintentar`                                                                            | Productor                     |
| 8004   | Facturación       | `facturacion.db`   | `GET/POST /pagos`, `GET /pagos/{id}`, `GET /pagos/referencia/{referencia}`, `PATCH /pagos/{id}/reembolsar`                                                                     | N/A                           |
| 8005   | Recordatorios     | `recordatorios.db` | `GET /recordatorios`, `GET /recordatorios/{id}`, `POST /recordatorios/publicar` para pruebas o publicaciones manuales                                                          | Consumidor y productor manual |
| 8006   | Laboratorio       | `laboratorio.db`   | `GET/POST /ordenes`, `GET /ordenes/{id}`, `POST /ordenes/{id}/reintentar`                                                                                                      | Productor y consumidor        |

Cada servicio publica su Swagger UI en `http://127.0.0.1:<puerto>/docs`.

## 4. Requisitos previos e instalación

Se verificó el arranque con Python 3.12 y los cuatro escenarios de integración con Python 3.14. Los comandos requieren PowerShell, Python y Docker Desktop en ejecución. Para usar `F5`, instala la extensión Python Debugger en VS Code.

Desde la raíz del repositorio, ejecuta:

```powershell
py -3.14 -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Crea el contenedor de RabbitMQ con los valores de demostración del archivo `.env.example`. Si cambias esos valores en tu `.env`, usa los mismos al crear el contenedor. Los puertos 5672 y 15672 deben estar disponibles.

```powershell
docker run -d --name rabbitmq-citas -p 127.0.0.1:5672:5672 -p 127.0.0.1:15672:15672 -e RABBITMQ_DEFAULT_USER=citas_app -e RABBITMQ_DEFAULT_PASS=citas_demo_local rabbitmq:3.13.7-management
```

Cuando ya exista el contenedor, utiliza `docker start rabbitmq-citas` para arranques posteriores. Abre el [panel de RabbitMQ](http://127.0.0.1:15672/) con el usuario y contraseña de tu `.env`.

## 5. Instrucciones de ejecución

En VS Code, abre la raíz del repositorio. En **Ejecutar y depurar**, elige **Sistema Completo - 6 Microservicios** y presiona `F5`. Para iniciar manualmente, ejecuta un comando por terminal desde la raíz:

```powershell
.\venv\Scripts\python.exe -m uvicorn main:app --app-dir servicio_1_catalogo --port 8001 --reload
.\venv\Scripts\python.exe -m uvicorn main:app --app-dir servicio_2_usuarios --port 8002 --reload
.\venv\Scripts\python.exe -m uvicorn main:app --app-dir servicio_3_orquestador --port 8003 --reload
.\venv\Scripts\python.exe -m uvicorn main:app --app-dir servicio_4_pagos --port 8004 --reload
.\venv\Scripts\python.exe -m uvicorn main:app --app-dir servicio_5_worker_a --port 8005 --reload
.\venv\Scripts\python.exe -m uvicorn main:app --app-dir servicio_6_worker_b --port 8006 --reload
```

Cada servicio crea su base y tablas al iniciar. Para migrar datos de una instalación anterior, copia cada archivo SQLite a la carpeta nueva de su servicio antes de arrancar. Los nombres de las bases aparecen en el catálogo de la sección 3. El script de pruebas crea médicos, pacientes y horarios ficticios con fechas futuras. También puedes preparar datos desde Swagger con `POST /pacientes`, `POST /medicos` y `POST /horarios`.

## 6. Guía de pruebas y escenarios de validación

Las solicitudes de abajo se envían a `POST http://127.0.0.1:8003/citas`. Los JSON ilustran la forma del cuerpo. Sustituye los identificadores con los reales y usa un horario disponible distinto para cada escenario. Las pruebas automatizadas generan sus propios identificadores.

| Escenario           | Ejemplo de cuerpo JSON                                                                       | Resultado esperado                                                                                                                                                                    |
| ------------------- | -------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Flujo feliz         | `{"paciente_id":1,"horario_id":1,"metodo_pago":"TARJETA"}`                                   | HTTP 201, cita `CONFIRMADA`, pago `APROBADO` y recordatorio `PUBLICADA`. El consumidor lo registra como `ENVIADO`.                                                                    |
| Rollback            | `{"paciente_id":1,"horario_id":2,"metodo_pago":"TARJETA","simular_rechazo":true}`            | HTTP 400. `GET /horarios/2` en el puerto 8001 devuelve `DISPONIBLE` y `bloqueo_id: null`.                                                                                             |
| Desacoplamiento     | `{"paciente_id":1,"horario_id":3,"metodo_pago":"TARJETA"}`                                   | Detén `:8005` y deja RabbitMQ activo. La cita responde 201 y el mensaje queda listo en `recordatorios_queue`. Al volver a iniciar `:8005`, aparece `ENVIADO` en `GET /recordatorios`. |
| Tolerancia a fallos | `{"paciente_id":1,"horario_id":4,"metodo_pago":"TARJETA","simular_fallo_recordatorio":true}` | La cita responde 201. El consumidor intenta procesar tres veces, RabbitMQ enruta el mensaje a `citas_dlq` y el consumidor sigue procesando citas posteriores.                         |

Con los seis servicios iniciados:

```powershell
.\venv\Scripts\python.exe pruebas/prueba.py feliz
.\venv\Scripts\python.exe pruebas/prueba.py rollback
.\venv\Scripts\python.exe pruebas/prueba.py dlq
```

Para la prueba de desacoplamiento, utiliza terminales separadas o inicios individuales en VS Code. Detén únicamente el puerto 8005, ejecuta `pruebaprueba.py acumular`s/, vuelve a iniciar 8005 y ejecuta `pruebas/prueba.py consumir --cita-id ID_DE_LA_CITA`. El script comprueba la acumulación y la recuperación. La [colección cURL](pruebas/solicitudes-curl.md) permite repetir las peticiones manualmente.

## 7. Evidencias de funcionamiento

| Evidencia                           | Captura                                                                             |
| ----------------------------------- | ----------------------------------------------------------------------------------- |
| Swagger UI del Orquestador          | [Orquestador1.png](docs/Orquestador1.png) [Orquestador2.png](docs/Orquestador2.png) |
| Exchanges de RabbitMQ               | [rabbitmq-exchanges.png](docs/rabbitmq-exchanges.png)                               |
| Colas de RabbitMQ y mensajes en DLQ | [rabbitmq-colas-y-dlq.png](docs/rabbitmq-colas-y-dlq.png)                           |
| Compensación tras un pago rechazado | [rollback.png](docs/Rollback.png)                                                   |

El repositorio de entrega es [ItsMiich/Sistemas-Citas-Medicas-SOA](https://github.com/ItsMiich/Sistemas-Citas-Medicas-SOA).
