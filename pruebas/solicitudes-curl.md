# Pruebas manuales con cURL en PowerShell

Ejecuta desde la raíz con RabbitMQ y los seis servicios iniciados. Crea un paciente, un médico y cuatro horarios de demostración.

```powershell
function Post-Json($url, $body) {
    $body | ConvertTo-Json -Compress | curl.exe -fsS --json '@-' $url | ConvertFrom-Json
}

$paciente = Post-Json 'http://127.0.0.1:8002/pacientes' @{
    nombre = 'Luis'; apellido_paterno = 'Prueba'; fecha_nacimiento = '2002-05-15'
    telefono = '4421234567'; correo = "paciente-$([guid]::NewGuid())@example.com"
}
$medico = Post-Json 'http://127.0.0.1:8001/medicos' @{
    nombre = 'Ana'; apellido_paterno = 'Prueba'; especialidad = 'Medicina general'
    telefono = '4427654321'; correo = "medico-$([guid]::NewGuid())@example.com"
}
$fecha = (Get-Date).AddDays(10).ToString('yyyy-MM-dd')
$horarios = @(
    foreach ($hora in '09:00','10:00','11:00','12:00') {
        Post-Json 'http://127.0.0.1:8001/horarios' @{
            medico_id = $medico.id; fecha = $fecha; hora = $hora
        }
    }
)

function Solicitar-Cita($indice, $rechazar = $false, $fallarRecordatorio = $false) {
    @{
        paciente_id = $paciente.id; horario_id = $horarios[$indice].id
        metodo_pago = 'TARJETA'; simular_rechazo = $rechazar
        simular_fallo_recordatorio = $fallarRecordatorio
    } | ConvertTo-Json -Compress | curl.exe -sS -i --json '@-' 'http://127.0.0.1:8003/citas'
}
```

## 1. Cita confirmada

```powershell
Solicitar-Cita 0
curl.exe -sS 'http://127.0.0.1:8005/recordatorios'
```

Deberás ver HTTP 201 y un registro `ENVIADO` cuando termine el consumidor.

## 2. Pago rechazado

```powershell
Solicitar-Cita 1 $true
curl.exe -i "http://127.0.0.1:8001/horarios/$($horarios[1].id)"
```

Debes obtener HTTP 400 en Citas y `DISPONIBLE` en Médicos.

## 3. Consumidor apagado

Detén el servicio del puerto 8005 y deja RabbitMQ en ejecución. Ejecuta:

```powershell
Solicitar-Cita 2
```

Verifica el HTTP 201 y el mensaje listo en `recordatorios_queue` desde el [panel de RabbitMQ](http://127.0.0.1:15672). Inicia 8005 y consulta:

```powershell
curl.exe -sS 'http://127.0.0.1:8005/recordatorios'
```

## 4. Dead Letter Queue

```powershell
Solicitar-Cita 3 $false $true
```

Observa los tres intentos en la terminal del puerto 8005 y revisa que el mensaje aparezca en `citas_dlq`.
