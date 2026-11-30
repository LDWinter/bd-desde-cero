"""Parche del front compilado (web/assets/index-*.js) para que «Importar» acepte CSV y Excel además de JSON.

El código fuente del front está en otro repositorio (NickSPC/Knowledge-System); mientras el cambio no esté
allá, este script lo aplica sobre el build. Lo corre paquete/armar.sh después de compilar; se puede correr
a mano (python paquete/parche_front.py) y es idempotente: si ya está aplicado, no cambia nada.

Qué cambia en el botón de Fuentes:
- el selector de archivos acepta .json, .csv, .tsv, .txt, .xlsx y .xlsm (antes solo .json: no se podían elegir);
- un .json se sigue leyendo en el navegador; cualquier otro se manda a POST /api/import/convert, que lo
  devuelve convertido, y sigue el flujo de siempre (vista previa, «Reemplazar», Importar);
- los textos «Importar JSON» pasan a «Importar archivo» y el error muestra el motivo que da el servidor.
"""
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"

CONVERTIR = (
    "(async()=>{let d=new FormData;d.append(`files`,e);let q;try{q=await fetch(`/api/import/convert`,"
    "{method:`POST`,body:d,credentials:`include`})}catch{let x=Error(`No se pudo conectar con el servidor.`);"
    "x.ks=!0;throw x}let b=await q.json().catch(()=>({}));if(!q.ok){let x=Error(q.status===401?"
    "`La sesión venció: volvé a iniciar sesión.`:b.error||`No se pudo leer \"${e.name}\".`);x.ks=!0;throw x}"
    "return b})()"
)

CAMBIOS = [
    # 1. el selector de archivos
    ("accept:`.json,application/json`",
     "accept:`.json,.csv,.tsv,.txt,.xlsx,.xlsm,application/json,text/csv,text/tab-separated-values,text/plain,"
     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/vnd.ms-excel.sheet.macroEnabled.12`"),
    # 2. leer el archivo: JSON en el navegador, CSV / Excel en el servidor
    ("try{let n=JSON.parse(await e.text());",
     "try{let n=/\\.json$/i.test(e.name)?JSON.parse(await e.text()):await " + CONVERTIR + ";"),
    # 3. el mensaje de error: el del servidor si lo hay
    ("}catch{f(`\"${e.name}\" no es un JSON válido.`)",
     "}catch(x){f(x&&x.ks?x.message:`\"${e.name}\" no es un JSON válido.`)"),
]
TEXTOS = [  # se aplican siempre (también sobre un build ya parchado)
    ("children:`Importar JSON`", "children:`Importar archivo`"),  # botón y título del diálogo
    ("Importá un JSON para empezar.", "Importá un archivo (JSON, CSV o Excel) para empezar."),
]
MARCA = "/api/import/convert"


def _textos(texto):
    for viejo, nuevo in TEXTOS:
        texto = texto.replace(viejo, nuevo)
    return texto


def aplicar(web=WEB):
    archivos = sorted((web / "assets").glob("index-*.js"))
    if not archivos:
        sys.exit(f"No hay front compilado en {web / 'assets'}")
    for js in archivos:
        texto = js.read_bytes().decode("utf-8")  # bytes: sin convertir saltos de línea
        if MARCA in texto:
            nuevo_texto = _textos(texto)
            if nuevo_texto != texto:
                js.write_bytes(nuevo_texto.encode("utf-8"))
            print(f"{js.name}: ya tenía el parche")
            continue
        for viejo, nuevo in CAMBIOS:
            if texto.count(viejo) != 1:
                sys.exit(f"{js.name}: no se encontró (o está repetido) {viejo[:50]!r}; el front cambió, "
                         "hay que revisar el parche")
            texto = texto.replace(viejo, nuevo)
        js.write_bytes(_textos(texto).encode("utf-8"))
        print(f"{js.name}: parche aplicado (Importar acepta JSON, CSV/TSV/TXT y Excel)")


if __name__ == "__main__":
    aplicar()
