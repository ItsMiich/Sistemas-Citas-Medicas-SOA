"""Prueba de integración contra los cuatro microservicios ya iniciados."""
from datetime import date, timedelta
from uuid import uuid4
import requests

BASE = {"medicos": "http://127.0.0.1:8001", "pacientes": "http://127.0.0.1:8002",
        "citas": "http://127.0.0.1:8003", "pagos": "http://127.0.0.1:8004"}


def pedir(metodo, servicio, ruta, esperado, **kwargs):
    r = requests.request(metodo, BASE[servicio] + ruta, timeout=10, **kwargs)
    try:
        data = r.json()
    except ValueError:
        data = r.text
    if r.status_code != esperado:
        raise AssertionError(f"{metodo} {servicio}{ruta}: HTTP {r.status_code}, se esperaba {esperado}: {data}")
    print(f"OK {metodo} {servicio}{ruta}: HTTP {esperado}")
    return data


def main():
    print("1. Comprobando servidores...")
    for nombre in BASE:
        pedir("GET", nombre, "/", 200)

    uid = uuid4().hex[:8]
    paciente = pedir("POST", "pacientes", "/pacientes", 201, json={
        "nombre": "Paciente", "apellido_paterno": "Prueba", "fecha_nacimiento": "2002-05-15",
        "telefono": "4421234567", "correo": f"paciente-{uid}@ejemplo.com"})
    assert paciente["activo"] is True and isinstance(paciente["edad"], int)
    medico = pedir("POST", "medicos", "/medicos", 201, json={
        "nombre": "Doctora", "apellido_paterno": "Prueba", "especialidad": "General",
        "telefono": "4427654321", "correo": f"medico-{uid}@ejemplo.com"})
    fecha = (date.today() + timedelta(days=10)).isoformat()

    print("2. Cita aprobada...")
    h1 = pedir("POST", "medicos", "/horarios", 201, json={"medico_id": medico["id"], "fecha": fecha, "hora": "09:00"})
    cita = pedir("POST", "citas", "/citas", 201, json={
        "paciente_id": paciente["id"], "horario_id": h1["id"], "monto": 500,
        "metodo_pago": "TARJETA", "simular_rechazo": False})
    assert cita["estado"] == "CONFIRMADA"
    assert pedir("GET", "medicos", f"/horarios/{h1['id']}", 200)["estado"] == "RESERVADO"
    assert pedir("GET", "pagos", f"/pagos/{cita['pago_id']}", 200)["estado"] == "APROBADO"

    print("3. Rechazo de pago: horario liberado...")
    h2 = pedir("POST", "medicos", "/horarios", 201, json={"medico_id": medico["id"], "fecha": fecha, "hora": "10:00"})
    pedir("POST", "citas", "/citas", 400, json={
        "paciente_id": paciente["id"], "horario_id": h2["id"], "monto": 350,
        "metodo_pago": "EFECTIVO", "simular_rechazo": True})
    assert pedir("GET", "medicos", f"/horarios/{h2['id']}", 200)["estado"] == "DISPONIBLE"

    print("4. Evitar horario duplicado...")
    pedir("POST", "citas", "/citas", 409, json={
        "paciente_id": paciente["id"], "horario_id": h1["id"], "monto": 500,
        "metodo_pago": "TARJETA", "simular_rechazo": False})
    print("\nTODAS LAS PRUEBAS PASARON")


if __name__ == "__main__":
    try:
        main()
    except requests.ConnectionError as e:
        print("ERROR: verifica que los cuatro servidores estén encendidos:", e)
        raise SystemExit(1)
