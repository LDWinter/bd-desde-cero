"""Convierte archivos CSV / TSV / TXT con separadores, Excel (.xlsx, .xlsm) y JSON al formato de POST /api/import
({sources, entities, relationships}).

Una tabla (un CSV o una hoja de Excel) es de RELACIONES si tiene columnas de origen y destino; si no, es de ENTIDADES.

Entidades — una fila por entidad:
    id      (opcional) referencia para las relaciones; si falta, se usa el nombre
    nombre  (obligatoria) también vale name / titulo
    tipo    (opcional) si falta, el tipo es el nombre del archivo CSV o de la hoja de Excel
    fuente  (opcional) si falta, la fuente es el nombre del archivo
    cualquier otra columna va a `data`; las celdas vacías se omiten

Relaciones — una fila por relación:
    origen / destino (o sourceId / targetId, desde / hasta): id (o nombre) de una entidad del archivo o
    id del front de una que ya existe ("cli-1"); tipo (opcional, por defecto "relacionado con")

Los encabezados no distinguen mayúsculas ni tildes. Un error lanza ErrorDeArchivo con el archivo y la fila.
"""
import csv
import io
import json
import re
import unicodedata
from datetime import date, datetime, time
from pathlib import PurePath

EXTENSIONES = (".csv", ".tsv", ".txt", ".xlsx", ".xlsm", ".json")
TIPO_RELACION_POR_DEFECTO = "relacionado con"

# encabezado normalizado -> campo
COLUMNAS_ENTIDAD = {
    "id": "id", "codigo": "id", "clave": "id",
    "nombre": "name", "name": "name", "titulo": "name",
    "tipo": "type", "type": "type",
    "fuente": "source", "source": "source", "origen de datos": "source",
}
COLUMNAS_RELACION = {
    "origen": "sourceId", "sourceid": "sourceId", "source id": "sourceId", "desde": "sourceId",
    "destino": "targetId", "targetid": "targetId", "target id": "targetId", "hasta": "targetId",
    "tipo": "type", "type": "type", "relacion": "type",
}
# un número "de verdad": sin ceros a la izquierda (así "0351 555" o "007" quedan como texto)
NUMERO = re.compile(r"-?(0|[1-9]\d*)(\.\d+)?")


class ErrorDeArchivo(ValueError):
    pass


def _clave(texto):
    """'Código ' -> 'codigo' (sin tildes, minúscula, sin espacios de más)."""
    sin_tildes = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return " ".join(sin_tildes.lower().split())


def _valor(celda):
    """Celda -> texto o número (lo que acepta `data`), o None si está vacía."""
    if celda is None:
        return None
    if isinstance(celda, bool):
        return "sí" if celda else "no"
    if isinstance(celda, float):
        if celda != celda or celda in (float("inf"), float("-inf")):
            return None
        return int(celda) if celda.is_integer() else celda
    if isinstance(celda, int):
        return celda
    if isinstance(celda, datetime):
        return celda.date().isoformat() if celda.time() == time() else celda.isoformat(timespec="minutes")
    if isinstance(celda, (date, time)):
        return celda.isoformat()
    texto = str(celda).strip()
    if not texto:
        return None
    if NUMERO.fullmatch(texto):
        return float(texto) if "." in texto else int(texto)
    return texto


def _texto(celda):
    v = _valor(celda)
    return None if v is None else str(v)


def _es_relaciones(encabezados):
    campos = {COLUMNAS_RELACION.get(_clave(h)) for h in encabezados}
    return {"sourceId", "targetId"} <= campos


def _tabla(encabezados, filas, tipo_por_defecto, fuente_por_defecto, donde, resultado):
    """Agrega a `resultado` las entidades o relaciones de una tabla."""
    encabezados = [("" if h is None else str(h)).strip() for h in encabezados]
    if not any(encabezados):
        return  # hoja vacía
    relaciones = _es_relaciones(encabezados)
    mapa = COLUMNAS_RELACION if relaciones else COLUMNAS_ENTIDAD
    columnas = []  # (índice, campo conocido o None, encabezado original)
    vistos = set()
    for i, h in enumerate(encabezados):
        if not h:
            continue
        campo = mapa.get(_clave(h))
        if campo in vistos:
            campo = None  # dos columnas para el mismo campo: la segunda va a data
        if campo:
            vistos.add(campo)
        columnas.append((i, campo, h))
    if not relaciones and "name" not in vistos:
        raise ErrorDeArchivo(f"{donde}: falta la columna «nombre» (encabezados: {', '.join(h for h in encabezados if h)})")

    for n, fila in enumerate(filas, start=2):  # la fila 1 son los encabezados
        fila = list(fila)
        if all(_valor(c) is None for c in fila):
            continue
        celda = {campo: (fila[i] if i < len(fila) else None) for i, campo, _ in columnas if campo}
        if relaciones:
            origen, destino = _texto(celda.get("sourceId")), _texto(celda.get("targetId"))
            if not origen or not destino:
                raise ErrorDeArchivo(f"{donde}, fila {n}: falta el origen o el destino")
            resultado["relationships"].append({
                "sourceId": origen, "targetId": destino,
                "type": _texto(celda.get("type")) or TIPO_RELACION_POR_DEFECTO,
            })
            continue
        nombre = _texto(celda.get("name"))
        if not nombre:
            raise ErrorDeArchivo(f"{donde}, fila {n}: el nombre está vacío")
        data = {}
        for i, campo, h in columnas:
            if campo is None and i < len(fila):
                v = _valor(fila[i])
                if v is not None:
                    data[h] = v
        resultado["entities"].append({
            "id": _texto(celda.get("id")) or nombre,
            "type": _texto(celda.get("type")) or tipo_por_defecto,
            "name": nombre,
            "source": _texto(celda.get("source")) or fuente_por_defecto,
            "data": data,
        })


def _leer_csv(contenido, nombre, resultado):
    for codificacion in ("utf-8-sig", "cp1252"):  # Excel en Windows guarda los CSV en cp1252
        try:
            texto = contenido.decode(codificacion)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialecto = csv.Sniffer().sniff(texto[:4096], delimiters=",;\t|")
    except csv.Error:
        dialecto = csv.excel
    filas = list(csv.reader(io.StringIO(texto), dialecto))
    if not filas:
        raise ErrorDeArchivo(f"{nombre}: el archivo está vacío")
    _tabla(filas[0], filas[1:], PurePath(nombre).stem, nombre, nombre, resultado)


def _leer_xlsx(contenido, nombre, resultado):
    from openpyxl import load_workbook  # solo hace falta para Excel
    try:
        libro = load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
    except Exception:
        raise ErrorDeArchivo(f"{nombre}: no es un Excel .xlsx válido")
    try:
        for hoja in libro.worksheets:
            filas = hoja.iter_rows(values_only=True)
            encabezados = next(filas, None)
            if encabezados:
                _tabla(encabezados, filas, hoja.title, nombre, f"{nombre} (hoja «{hoja.title}»)", resultado)
    finally:
        libro.close()


def _leer_json(contenido, nombre, resultado):
    try:
        datos = json.loads(contenido.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ErrorDeArchivo(f"{nombre}: no es un JSON válido ({e})")
    if not isinstance(datos, dict):
        raise ErrorDeArchivo(f"{nombre}: se esperaba un objeto con entities y relationships")
    for clave in ("sources", "entities", "relationships"):
        valor = datos.get(clave, [])
        if not isinstance(valor, list):
            raise ErrorDeArchivo(f"{nombre}: {clave} tiene que ser una lista")
        resultado[clave].extend(valor)


# .tsv y .txt son texto con separadores, igual que un CSV (el separador se detecta solo); .xlsm es un .xlsx con macros
LECTORES = {".csv": _leer_csv, ".tsv": _leer_csv, ".txt": _leer_csv,
            ".xlsx": _leer_xlsx, ".xlsm": _leer_xlsx, ".json": _leer_json}


def desde_archivos(archivos):
    """[(nombre, bytes)] -> {sources, entities, relationships}, juntando todos los archivos."""
    resultado = {"sources": [], "entities": [], "relationships": []}
    if not archivos:
        raise ErrorDeArchivo("no se recibió ningún archivo")
    for nombre, contenido in archivos:
        extension = PurePath(nombre).suffix.lower()
        lector = LECTORES.get(extension)
        if lector is None:
            pista = " (guardalo como .xlsx)" if extension == ".xls" else ""
            raise ErrorDeArchivo(f"{nombre}: formato no soportado{pista}; se aceptan {', '.join(EXTENSIONES)}")
        lector(contenido, nombre, resultado)
    if not resultado["entities"] and not resultado["relationships"]:
        raise ErrorDeArchivo("los archivos no traen entidades ni relaciones")
    _referencias_por_nombre(resultado)
    return resultado


def _referencias_por_nombre(resultado):
    """En una relación se puede poner el nombre de la entidad en vez de su id, si ese nombre es único."""
    ids = {e.get("id") for e in resultado["entities"] if isinstance(e, dict)}
    por_nombre = {}
    for e in resultado["entities"]:
        if isinstance(e, dict) and isinstance(e.get("name"), str):
            por_nombre.setdefault(e["name"].strip(), []).append(e.get("id"))
    for r in resultado["relationships"]:
        if not isinstance(r, dict):
            continue
        for clave in ("sourceId", "targetId"):
            ref = r.get(clave)
            if isinstance(ref, str) and ref not in ids and len(por_nombre.get(ref.strip(), [])) == 1:
                r[clave] = por_nombre[ref.strip()][0]
