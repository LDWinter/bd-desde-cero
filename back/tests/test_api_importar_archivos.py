import io
import json
import pathlib
from datetime import datetime

import pytest
from openpyxl import Workbook

import semilla
from app import crear_app
from convertir import ErrorDeArchivo, desde_archivos

DOCS = pathlib.Path(__file__).resolve().parents[2] / "docs"


@pytest.fixture
def cliente():
    app = crear_app(":memory:")
    semilla.cargar(app.config["CONN"])
    app.config["CONN"].commit()
    c = app.test_client()
    c.post("/api/auth/login", json={"email": semilla.USUARIO_PRUEBA["email"],
                                    "password": semilla.USUARIO_PRUEBA["clave"]})
    return c


def _subir(cliente, archivos, replace="false"):
    datos = {"files": [(io.BytesIO(contenido), nombre) for nombre, contenido in archivos], "replace": replace}
    return cliente.post("/api/import/files", data=datos, content_type="multipart/form-data")


def _excel(hojas):
    libro = Workbook()
    libro.remove(libro.active)
    for nombre, filas in hojas.items():
        hoja = libro.create_sheet(nombre)
        for fila in filas:
            hoja.append(fila)
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


# ---- conversión (sin base) ----

def test_csv_tipo_por_nombre_de_archivo_y_datos_con_tipos():
    csv = "nombre;teléfono;edad;precio\nAna;0351 555;29;10.5\n".encode("cp1252")  # como lo guarda Excel en Windows
    datos = desde_archivos([("Personas.csv", csv)])
    (e,) = datos["entities"]
    assert (e["id"], e["type"], e["name"], e["source"]) == ("Ana", "Personas", "Ana", "Personas.csv")
    assert e["data"] == {"teléfono": "0351 555", "edad": 29, "precio": 10.5}


def test_encabezados_sin_importar_mayusculas_ni_tildes():
    datos = desde_archivos([("x.csv", "Código,NOMBRE,Tipo,Fuente\nc1,Acme,Cliente,CRM\n".encode())])
    e = datos["entities"][0]
    assert (e["id"], e["name"], e["type"], e["source"], e["data"]) == ("c1", "Acme", "Cliente", "CRM", {})


def test_tabla_de_relaciones_y_referencia_por_nombre():
    datos = desde_archivos([
        ("gente.csv", b"id,nombre\np1,Ana\np2,Bruno\n"),
        ("rel.csv", b"origen,destino,tipo\nAna,p2,conoce a\np2,p1,\n"),
    ])
    assert datos["relationships"] == [
        {"sourceId": "p1", "targetId": "p2", "type": "conoce a"},
        {"sourceId": "p2", "targetId": "p1", "type": "relacionado con"},
    ]


def test_excel_una_hoja_por_tipo_fechas_y_celdas_vacias():
    contenido = _excel({
        "Obra": [["id", "nombre", "inicio", "avance", "nota"], ["o1", "Torre", datetime(2026, 3, 1), 35.0, None]],
        "Vacía": [],
        "Relaciones": [["origen", "destino"], ["o1", "o1"]],
    })
    datos = desde_archivos([("obras.xlsx", contenido)])
    (e,) = datos["entities"]
    assert (e["type"], e["source"], e["data"]) == ("Obra", "obras.xlsx", {"inicio": "2026-03-01", "avance": 35})
    assert len(datos["relationships"]) == 1


@pytest.mark.parametrize("archivos, mensaje", [
    ([("a.xls", b"x")], "guardalo como .xlsx"),
    ([("a.pdf", b"x")], "formato no soportado"),
    ([("a.csv", b"id,precio\n1,2\n")], "falta la columna «nombre»"),
    ([("a.csv", b"nombre,edad\n,3\n")], "fila 2: el nombre está vacío"),
    ([("a.xlsx", b"no es un zip")], "no es un Excel"),
    ([("a.json", b"{mal")], "no es un JSON"),
    ([], "ningún archivo"),
])
def test_errores_de_archivo_claros(archivos, mensaje):
    with pytest.raises(ErrorDeArchivo, match=mensaje):
        desde_archivos(archivos)


# ---- ruta ----

def test_subir_csv_de_ejemplo_reemplaza_todo(cliente):
    archivos = [(p.name, p.read_bytes()) for p in sorted((DOCS / "ejemplo-csv").glob("*.csv"))]
    res = _subir(cliente, archivos, replace="true")
    assert res.status_code == 201, res.get_json()
    assert (res.get_json()["entities"], res.get_json()["relationships"]) == (7, 7)
    tipos = {e["type"] for e in cliente.get("/api/entities").get_json()}
    assert tipos == {"Persona", "Proyecto", "Área"}


def test_subir_excel_de_ejemplo_igual_que_el_json(cliente):
    res = _subir(cliente, [("ejemplo-obras.xlsx", (DOCS / "ejemplo-obras.xlsx").read_bytes())], replace="true")
    assert res.status_code == 201, res.get_json()
    original = json.loads((DOCS / "ejemplo-obras-corregido.json").read_text(encoding="utf-8"))
    assert res.get_json()["entities"] == len(original["entities"])
    assert res.get_json()["relationships"] == len(original["relationships"])
    nombres = sorted(e["name"] for e in cliente.get("/api/entities").get_json())
    assert nombres == sorted(e["name"] for e in original["entities"])


def test_subir_excel_universidad_hecho_a_mano(cliente):
    # sin columnas tipo ni id, relaciones por nombre (Desde/Hasta/Relación), fechas, legajos con 0 y una hoja vacía
    res = _subir(cliente, [("ejemplo-universidad.xlsx", (DOCS / "ejemplo-universidad.xlsx").read_bytes())], replace="true")
    assert res.status_code == 201, res.get_json()
    assert (res.get_json()["entities"], res.get_json()["relationships"]) == (16, 22)
    entidades = {e["name"]: e for e in cliente.get("/api/entities").get_json()}
    assert {e["type"] for e in entidades.values()} == {"Facultad", "Carrera", "Materia", "Docente", "Estudiante"}
    sosa = entidades["Pablo Sosa"]
    assert (sosa["source"], sosa["data"]["Legajo"], sosa["data"]["Ingreso"]) == ("RR. HH.", "00321", "2012-03-01")
    tipos = {r["type"] for r in cliente.get("/api/relationships").get_json()}
    assert {"pertenece a", "dicta", "requiere", "relacionado con"} <= tipos


def test_subir_json_y_sumar_sin_replace(cliente):
    antes = len(cliente.get("/api/entities").get_json())
    json_ = json.dumps({"entities": [{"id": "x", "type": "Persona", "name": "Xime"}]}).encode()
    res = _subir(cliente, [("uno.json", json_), ("dos.csv", "nombre\nYago\n".encode())])
    assert res.status_code == 201, res.get_json()
    assert len(cliente.get("/api/entities").get_json()) == antes + 2


def test_error_en_un_archivo_no_guarda_nada(cliente):
    antes = len(cliente.get("/api/entities").get_json())
    res = _subir(cliente, [("bien.csv", b"nombre\nAna\n"), ("rel.csv", b"origen,destino\nAna,Nadie\n")])
    assert res.status_code == 400
    assert "no existe" in res.get_json()["error"]
    assert len(cliente.get("/api/entities").get_json()) == antes


def test_replace_invalido_y_sin_archivos(cliente):
    assert _subir(cliente, [("a.csv", b"nombre\nAna\n")], replace="si").status_code == 400
    res = cliente.post("/api/import/files", data={}, content_type="multipart/form-data")
    assert res.status_code == 400 and "ningún archivo" in res.get_json()["error"]


def test_convertir_no_guarda_y_devuelve_el_json_de_import(cliente):
    antes = len(cliente.get("/api/entities").get_json())
    res = cliente.post("/api/import/convert", content_type="multipart/form-data",
                       data={"files": (io.BytesIO((DOCS / "ejemplo-universidad.xlsx").read_bytes()), "u.xlsx")})
    assert res.status_code == 200, res.get_json()
    datos = res.get_json()
    assert (len(datos["entities"]), len(datos["relationships"])) == (16, 22)
    assert len(cliente.get("/api/entities").get_json()) == antes  # no guardó nada
    # lo que devuelve es exactamente lo que acepta /api/import (así lo usa la web)
    res = cliente.post("/api/import", json={**datos, "replace": True})
    assert res.status_code == 201 and res.get_json()["entities"] == 16


def test_convertir_error_claro_y_login(cliente):
    res = cliente.post("/api/import/convert", content_type="multipart/form-data",
                       data={"files": (io.BytesIO(b"x"), "foto.png")})
    assert res.status_code == 400 and "formato no soportado" in res.get_json()["error"]
    anonimo = crear_app(":memory:").test_client()
    res = anonimo.post("/api/import/convert", content_type="multipart/form-data",
                       data={"files": (io.BytesIO(b"nombre\nAna\n"), "a.csv")})
    assert res.status_code == 401


@pytest.mark.parametrize("nombre, contenido", [
    ("gente.tsv", "nombre\tedad\nAna\t29\n".encode()),
    ("gente.txt", "nombre|edad\nAna|29\n".encode()),
])
def test_tsv_y_txt_con_separadores(nombre, contenido):
    (e,) = desde_archivos([(nombre, contenido)])["entities"]
    assert (e["type"], e["name"], e["data"]) == ("gente", "Ana", {"edad": 29})


def test_xlsm_se_lee_como_excel():
    libro = Workbook()
    libro.active.title = "Persona"
    libro.active.append(["nombre"])
    libro.active.append(["Ana"])
    salida = io.BytesIO()
    libro.save(salida)
    (e,) = desde_archivos([("macros.xlsm", salida.getvalue())])["entities"]
    assert (e["type"], e["name"]) == ("Persona", "Ana")


def test_subir_archivos_pide_login():
    c = crear_app(":memory:").test_client()
    res = c.post("/api/import/files", data={"files": (io.BytesIO(b"nombre\nAna\n"), "a.csv")},
                 content_type="multipart/form-data")
    assert res.status_code == 401


def test_pagina_cargar_archivos():
    res = crear_app(":memory:").test_client().get("/cargar-archivos")
    assert res.status_code == 200 and b"/api/import/files" in res.data
