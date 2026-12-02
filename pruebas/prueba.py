"""Pruebas de integración. Ejecutar con RabbitMQ y las APIs indicadas iniciadas."""

import argparse
import os
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", encoding="utf-8-sig")


def pedir(puerto, metodo, ruta, esperado, **kwargs):
    respuesta = httpx.request(
        metodo,
        f"http://127.0.0.1:{puerto}{ruta}",
        timeout=15,
        trust_env=False,
        **kwargs,
    )
    if respuesta.status_code != esperado:
        raise AssertionError(
            f"{metodo} {puerto}{ruta}: se esperaba {esperado}. {respuesta.status_code}: {respuesta.text}"
        )
    return respuesta.json()


def esperar(comprobar, mensaje):
    limite = time.monotonic() + 35
    while time.monotonic() < limite:
        try:
            resultado = comprobar()
            if resultado:
                return resultado
        except httpx.TransportError:
            pass
        time.sleep(0.4)
    raise AssertionError(mensaje)


def cola(nombre):
    usuario, clave = os.getenv("RABBITMQ_USER"), os.getenv("RABBITMQ_PASSWORD")
    if not usuario or not clave:
        raise SystemExit(
            "Configura RABBITMQ_USER y RABBITMQ_PASSWORD en el .env de la raíz."
        )
    respuesta = httpx.get(
        f"http://127.0.0.1:15672/api/queues/%2F/{quote(nombre, safe='')}",
        auth=(usuario, clave),
        timeout=5,
        trust_env=False,
    )
    if respuesta.status_code == 404:
        return {}
    respuesta.raise_for_status()
    return respuesta.json()


def correo_enviado(cita_id):
    return any(
        r["cita_id"] == cita_id and r["estado"] == "ENVIADO"
        for r in pedir(8005, "GET", "/recordatorios", 200)
    )


def crear_datos(hora):
    sufijo = uuid4().hex[:8]
    paciente = pedir(
        8002,
        "POST",
        "/pacientes",
        201,
        json={
            "nombre": "Paciente",
            "apellido_paterno": "Prueba",
            "fecha_nacimiento": "2002-05-15",
            "telefono": "4421234567",
            "correo": f"paciente-{sufijo}@example.com",
        },
    )
    detalle = pedir(8002, "GET", f"/pacientes/{paciente['id']}", 200)
    assert detalle["activo"] is True and isinstance(detalle["edad"], int), detalle
    medico = pedir(
        8001,
        "POST",
        "/medicos",
        201,
        json={
            "nombre": "Ana",
            "apellido_paterno": "Prueba",
            "especialidad": "Medicina general",
            "telefono": "4427654321",
            "correo": f"medico-{sufijo}@example.com",
        },
    )
    horario = pedir(
        8001,
        "POST",
        "/horarios",
        201,
        json={
            "medico_id": medico["id"],
            "fecha": (date.today() + timedelta(days=10)).isoformat(),
            "hora": hora,
        },
    )
    return {
        "paciente_id": paciente["id"],
        "horario_id": horario["id"],
        "metodo_pago": "TARJETA",
    }


def flujo_feliz():
    datos = crear_datos("09:00")
    cita = pedir(8003, "POST", "/citas", 201, json=datos)
    assert cita["estado"] == "CONFIRMADA" and cita["recordatorio"] == "PUBLICADA", cita
    assert cita["monto"] == "500.00", cita
    assert (
        pedir(8001, "GET", f"/horarios/{datos['horario_id']}", 200)["estado"]
        == "RESERVADO"
    )
    assert pedir(8004, "GET", f"/pagos/{cita['pago_id']}", 200)["estado"] == "APROBADO"
    esperar(lambda: correo_enviado(cita["cita_id"]), "El recordatorio no se procesó.")
    pedir(8003, "POST", "/citas", 409, json=datos)
    orden = pedir(
        8006,
        "POST",
        "/ordenes",
        201,
        json={
            "cita_id": cita["cita_id"],
            "paciente_id": cita["paciente_id"],
            "estudio": "Biometría hemática",
        },
    )
    assert orden["estado_publicacion"] == "PUBLICADA", orden
    esperar(
        lambda: (
            pedir(8006, "GET", f"/ordenes/{orden['orden_id']}", 200)["estado"]
            == "PROCESADA"
        ),
        "Laboratorio no procesó la orden.",
    )
    print(
        "OK | Cita 201, pago aprobado, recordatorio enviado, reserva duplicada 409 y orden procesada."
    )


def rollback():
    datos = crear_datos("10:00")
    ruta = f"/horarios/{datos['horario_id']}"
    antes = pedir(8001, "GET", ruta, 200)
    assert antes["estado"] == "DISPONIBLE", antes
    error = pedir(8003, "POST", "/citas", 400, json={**datos, "simular_rechazo": True})
    assert "rechazado" in error["detail"].lower(), error
    despues = pedir(8001, "GET", ruta, 200)
    assert despues["estado"] == "DISPONIBLE" and despues["bloqueo_id"] is None, despues
    assert all(
        c["horario_id"] != datos["horario_id"]
        for c in pedir(8003, "GET", "/citas", 200)
    )
    print(f"GET  :8001{ruta} → HTTP 200, estado {antes['estado']}")
    print(f"POST :8003/citas → HTTP 400, {error['detail']}")
    print(f"GET  :8001{ruta} → HTTP 200, estado {despues['estado']}, bloqueo_id null")
    print("OK | Rollback verificado. El horario quedó libre y la cita no se registró.")
    return datos


def acumular():
    estado = cola("recordatorios_queue")
    assert estado.get("consumers", 0) == 0, (
        "Detén únicamente el servicio de Recordatorios (:8005)."
    )
    previos = estado.get("messages_ready", 0)
    cita = pedir(8003, "POST", "/citas", 201, json=crear_datos("11:00"))
    assert cita["estado"] == "CONFIRMADA" and cita["recordatorio"] == "PUBLICADA", cita
    esperar(
        lambda: cola("recordatorios_queue").get("messages_ready", 0) > previos,
        "No se acumuló el mensaje.",
    )
    print(
        f"OK | Cita {cita['cita_id']} confirmada con :8005 apagado. Reinicia :8005 y verifica ese ID."
    )
    return cita["cita_id"]


def verificar_consumo(cita_id):
    esperar(
        lambda: correo_enviado(cita_id),
        f"El recordatorio de la cita {cita_id} no se procesó.",
    )
    print(f"OK | El consumidor procesó el recordatorio acumulado de la cita {cita_id}.")


def dlq():
    previos = cola("citas_dlq").get("messages_ready", 0)
    cita = pedir(
        8003,
        "POST",
        "/citas",
        201,
        json={
            **crear_datos("12:00"),
            "simular_fallo_recordatorio": True,
        },
    )
    assert cita["recordatorio"] == "PUBLICADA", cita
    esperar(
        lambda: cola("citas_dlq").get("messages_ready", 0) > previos,
        "El mensaje no llegó a citas_dlq.",
    )
    pedir(8005, "GET", "/", 200)
    siguiente = pedir(8003, "POST", "/citas", 201, json=crear_datos("13:00"))
    esperar(
        lambda: correo_enviado(siguiente["cita_id"]),
        "El consumidor no siguió procesando.",
    )
    print(f"OK | Cita {cita['cita_id']} en citas_dlq y consumidor aún activo.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "escenario",
        choices=("feliz", "rollback", "acumular", "consumir", "dlq", "todos"),
        nargs="?",
        default="todos",
    )
    parser.add_argument("--cita-id", type=int)
    args = parser.parse_args()
    if args.escenario == "consumir":
        if args.cita_id is None:
            parser.error("La opción consumir requiere --cita-id.")
        verificar_consumo(args.cita_id)
    elif args.escenario == "todos":
        flujo_feliz()
        rollback()
        dlq()
        print("El escenario de desacoplamiento se ejecuta con acumular y consumir.")
    else:
        {"feliz": flujo_feliz, "rollback": rollback, "acumular": acumular, "dlq": dlq}[
            args.escenario
        ]()


if __name__ == "__main__":
    main()
