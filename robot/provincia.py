"""Provincia de Buenos Aires + normas y fallos para Politicavs.

- Intendentes de los 135 municipios: Wikipedia (Anexo de partidos bonaerenses) contra el
  listado oficial de municipios (Georef).
- Ordenanzas: SIBOM (Sistema de Boletines Oficiales Municipales de la Provincia).
- Fallos: Suprema Corte de la Provincia (sentencias destacadas).
- Normas nacionales: Boletín Oficial, primera sección (la fuente de Infoleg).
Cada parte es independiente: si una falla, se conserva lo anterior.
"""
import html as htmlmod
import json
import re
import time
import urllib.parse

P = None  # módulo principal (helpers: http, leer, escribir, log, norm, AHORA, HOY)


def txt(b):
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return b.decode(enc)
        except Exception:  # noqa: BLE001
            continue
    return b.decode("utf-8", "ignore")


def limpio(s):
    s = re.sub(r"<script.*?</script>|<style.*?</style>", " ", s or "", flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>|</p>|</div>|</li>|</h\d>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = htmlmod.unescape(s)
    return re.sub(r"[ \t\r\f\v]+", " ", s).strip()


LIMITE = [0.0]


def quedan():
    return LIMITE[0] - time.time()


def correr(modulo):
    global P
    P = modulo
    for nombre, fn, seg in (("intendentes", intendentes, 90), ("scba", scba, 60), ("boletin", boletin, 60), ("sibom", sibom, 300)):
        t0 = time.time()
        LIMITE[0] = t0 + seg
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            P.log(f"ERROR {nombre}:", str(e)[:250])
        P.log(f"[{nombre}] {time.time() - t0:.0f} s")


# ------------------------------------------------------------------ intendentes
PARTICULAS = {"de", "del", "la", "las", "los", "van", "von", "di", "da", "mac", "san"}


def partir_nombre(n):
    w = n.split()
    if len(w) < 2:
        return n, ""
    i = len(w) - 1
    while i > 1 and w[i - 1].lower() in PARTICULAS:
        i -= 1
    return " ".join(w[:i]), " ".join(w[i:])


def wiki_limpio(c):
    c = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>", "", c, flags=re.S)
    c = re.sub(r"\{\{[^{}]*\}\}", "", c)
    c = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", c)
    c = re.sub(r"'''?", "", c)
    c = re.sub(r"<[^>]+>", " ", c)
    if "|" in c and not c.strip().startswith("("):   # atributos de celda: style="..." | valor
        c = c.split("|")[-1]
    return htmlmod.unescape(re.sub(r"\s+", " ", c)).strip()


def municipios_oficiales():
    url = "https://apis.datos.gob.ar/georef/api/municipios?provincia=06&max=200&campos=id,nombre"
    data = json.loads(P.http(url, intentos=2, timeout=20).decode("utf-8"))
    return [m["nombre"] for m in data.get("municipios", [])]


def intendentes():
    previo = P.leer("intendentes.json", {"lista": []})
    try:
        oficiales = municipios_oficiales()
    except Exception as e:  # noqa: BLE001
        P.log("Georef ERROR:", str(e)[:150])
        oficiales = [x["m"] for x in previo.get("lista", [])]
    por_norm = {P.norm(m).replace(",", ""): m for m in oficiales}
    lista, titulo_ok = [], ""
    for titulo in ("Anexo:Partidos de la provincia de Buenos Aires", "Anexo:Municipios de la provincia de Buenos Aires",
                   "Anexo:Intendentes de la provincia de Buenos Aires"):
        try:
            url = "https://es.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
                {"action": "parse", "page": titulo, "prop": "wikitext", "format": "json", "redirects": 1, "formatversion": 2})
            wt = json.loads(P.http(url, intentos=2, timeout=20).decode("utf-8")).get("parse", {}).get("wikitext", "")
        except Exception as e:  # noqa: BLE001
            P.log("Wikipedia", titulo, "ERROR", str(e)[:120])
            continue
        vistos = set()
        filas_mun = {}
        for fila in re.split(r"\n\|-", wt):
            celdas = []
            for linea in fila.split("\n"):
                linea = linea.strip()
                if linea.startswith("|") and not linea.startswith("|}") and not linea.startswith("|+"):
                    celdas += [wiki_limpio(c) for c in linea[1:].split("||")]
            mun = next((por_norm[P.norm(c).replace(",", "")] for c in celdas if P.norm(c).replace(",", "") in por_norm), None)
            if not mun or mun in vistos:
                continue
            idx_mun = next(i for i, c in enumerate(celdas) if P.norm(c).replace(",", "") == P.norm(mun).replace(",", ""))
            inte = None
            for c in celdas[idx_mun + 1:]:
                m = re.match(r"^([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñü'.,\- ]{3,70}?)\s*\(([^()]{0,40})\)$", c)
                if m and not re.search(r"\d", m.group(1)):
                    nombre = re.sub(r",\s*(interin[oa]|a cargo|en ejercicio).*$", "", m.group(1), flags=re.I).strip(" ,")
                    inte = (nombre, m.group(2).strip())
                    break
            if not inte:
                filas_mun[mun] = celdas
                continue
            sec = next((c for c in celdas if re.match(r"^\d+\.?\s*ª?$|^\d\.ª$|^Capital$", c)), "")
            no, ap = partir_nombre(inte[0])
            vistos.add(mun)
            lista.append({"id": "m:" + P.norm(mun).replace(",", "").replace(" ", "-"), "tipo": "intendente",
                          "m": mun, "no": no, "ap": ap, "bl": inte[1], "sec": sec.replace(" ", ""),
                          "cargo": f"Intendente/a de {mun}", "pr": "Buenos Aires"})
        if len(lista) >= 100:
            titulo_ok = titulo
            break
        P.log("Wikipedia", titulo, "filas con intendente:", len(lista))
        lista = []
    if len(lista) < 100:
        P.log("Intendentes: no se pudo armar la lista, se conserva la anterior", len(previo.get("lista", [])))
        return
    faltan = [m for m in oficiales if m not in {x["m"] for x in lista}]
    P.log("Intendentes:", len(lista), "desde", titulo_ok, "| sin dato:", ", ".join(faltan[:10]))
    for m in faltan:
        if m in filas_mun:
            P.log("Fila sin intendente reconocido:", m, json.dumps(filas_mun[m], ensure_ascii=False)[:300])
        viejo = next((x for x in previo.get("lista", []) if x.get("m") == m and x.get("ap") not in ("", "(sin dato)")), None)
        lista.append(viejo or {"id": "m:" + P.norm(m).replace(",", "").replace(" ", "-"), "tipo": "intendente", "m": m,
                               "no": "", "ap": "", "bl": "", "sec": "", "cargo": f"Intendente/a de {m}", "pr": "Buenos Aires",
                               "sin_dato": 1})
    # correcciones manuales hechas desde la app
    manual = {x["id"]: x for x in previo.get("lista", []) if x.get("manual")}
    lista = [manual.get(x["id"], x) for x in lista] + [x for i, x in manual.items() if i not in {y["id"] for y in lista}]
    P.escribir("intendentes.json", {"actualizado": P.AHORA, "fuente": "Wikipedia: " + titulo_ok,
                                     "lista": sorted(lista, key=lambda x: P.norm(x["m"]))})


# ------------------------------------------------------------------ SCBA
def scba():
    previo = P.leer("scba.json", {"items": []})
    items = {x["u"]: x for x in previo.get("items", [])}
    nuevos = 0
    for pg in (1, 2):
        url = "https://www.scba.gov.ar/novedades.asp?id=1&clase=2" + (f"&pg={pg}" if pg > 1 else "")
        h = txt(P.http(url, intentos=2, timeout=25))
        anclas = list(re.finditer(r'<a[^>]+href="([^"]*descarga\.asp\?id=(\d+)[^"]*)"[^>]*>(.*?)</a>', h, re.S | re.I))
        if pg == 1:
            P.log("SCBA anclas:", len(anclas))
            if anclas:
                ini = max(0, anclas[0].start() - 500)
                P.log("SCBA muestra:", re.sub(r"\s+", " ", h[ini:anclas[0].end()])[-500:])
        fin_prev = 0
        for a in anclas:
            bloque = limpio(h[fin_prev:a.start()])
            fin_prev = a.end()
            lineas = [l.strip() for l in bloque.split("\n") if len(l.strip()) > 15]
            tit = next((l for l in reversed(lineas) if re.search(r"causa|c\.|sentencia|fallo", l, re.I)), lineas[-1] if lineas else "")
            if not tit:
                tit = limpio(a.group(3))
            f = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", bloque)
            u = urllib.parse.urljoin("https://www.scba.gov.ar/", htmlmod.unescape(a.group(1))).replace(" ", "%20")
            if u not in items:
                nuevos += 1
            items[u] = {**items.get(u, {}), "t": tit[:400], "u": u, "id": a.group(2),
                        "f": f"{f.group(3)}-{int(f.group(2)):02d}-{int(f.group(1)):02d}" if f else items.get(u, {}).get("f", ""),
                        "visto": items.get(u, {}).get("visto") or P.HOY.isoformat()}
        time.sleep(1)
    lista = sorted(items.values(), key=lambda x: (x.get("f") or x.get("visto", ""), int(x.get("id", 0))), reverse=True)[:300]
    P.log("SCBA sentencias:", len(lista), "nuevas:", nuevos)
    if lista:
        P.escribir("scba.json", {"actualizado": P.AHORA, "items": lista})


# ------------------------------------------------------------------ Boletín Oficial nacional
TIPOS_BO = re.compile(r"^(Ley|Decreto|Decisi[oó]n Administrativa|Resoluci[oó]n Conjunta|Resoluci[oó]n Sintetizada|"
                      r"Resoluci[oó]n|Disposici[oó]n|Acordada|Comunicaci[oó]n|Aviso)", re.I)


def boletin():
    previo = P.leer("boletin.json", {"items": []})
    items = {x["u"]: x for x in previo.get("items", [])}
    h = txt(P.http("https://www.boletinoficial.gob.ar/seccion/primera", intentos=2, timeout=25))
    anclas = list(re.finditer(r'<a[^>]+href="([^"]*/detalleAviso/primera/(\d+)/(\d{8})[^"]*)"[^>]*>(.*?)</a>', h, re.S | re.I))
    P.log("Boletín anclas:", len(anclas))
    if anclas:
        P.log("Boletín muestra:", re.sub(r"\s+", " ", limpio(anclas[0].group(4)))[:300])
    nuevos = 0
    for a in anclas:
        partes = [l.strip() for l in limpio(a.group(4)).split("\n") if l.strip()]
        if not partes:
            continue
        u = urllib.parse.urljoin("https://www.boletinoficial.gob.ar/", a.group(1).split("?")[0])
        norma = next((p for p in partes if TIPOS_BO.match(p) and re.search(r"\d", p)), "")
        organismo = partes[0] if partes[0] != norma else ""
        resumen = " ".join(p for p in partes if p not in (norma, organismo))[:400]
        f = a.group(3)
        tipo = (TIPOS_BO.match(norma).group(1) if norma else "").capitalize()
        num = re.search(r"(\d[\d.]*)\s*/\s*(\d{4})|(\d[\d.]+)", norma)
        if u not in items:
            nuevos += 1
        items[u] = {"u": u, "f": f"{f[:4]}-{f[4:6]}-{f[6:]}", "n": norma or (partes[0][:120]), "o": organismo[:150],
                    "t": resumen, "tp": tipo, "id": a.group(2),
                    "num": (num.group(1) or num.group(3) or "").replace(".", "") if num else ""}
    det = 0
    for x in sorted(items.values(), key=lambda x: x["f"], reverse=True):
        if det >= 20 or quedan() < 10:
            break
        if x.get("tp", "").lower() not in ("ley", "decreto", "decisión administrativa", "decision administrativa") or x.get("det"):
            continue
        try:
            cuerpo = limpio(txt(P.http(x["u"], intentos=1, timeout=20)))
            cuerpo = re.sub(r"[ \t]+", " ", cuerpo)
            res = ""
            m = re.search(r"(DECTO|DNU|DECAD|LEY)-\d{4}-[\w#-]+\s*-\s*([^\n]{10,400})", cuerpo)
            if m:
                res = m.group(2)
            m2 = re.search(r"(?:Ley:|LEY:|DECRETA:|DECIDE:)\s*(?:ART[ÍI]CULO\s*1\s*[°º]?\s*[.:\-–]*)?\s*(.{20,400}?)(?=ART[ÍI]CULO\s*2|\n\n|$)", cuerpo, re.S)
            if m2:
                res = (res + " " if res else "") + re.sub(r"\s+", " ", m2.group(1)).strip()
            x["t"] = (res or x["t"])[:450]
            x["det"] = 1
            det += 1
            time.sleep(0.5)
        except Exception as e:  # noqa: BLE001
            P.log("Boletín detalle ERROR:", str(e)[:100])
            x["det"] = 1
    lista = sorted(items.values(), key=lambda x: (x["f"], int(x.get("id", 0))), reverse=True)[:600]
    P.log("Boletín normas:", len(lista), "nuevas:", nuevos)
    if lista:
        P.escribir("boletin.json", {"actualizado": P.AHORA, "items": lista})


# ------------------------------------------------------------------ SIBOM (ordenanzas)
SIBOM = "https://sibom.slyt.gba.gob.ar"


def sibom_pagina(bid):
    if quedan() < 0:
        raise TimeoutError("se acabó el tiempo de SIBOM")
    try:
        h = txt(P.http(f"{SIBOM}/bulletins/{bid}", intentos=1, timeout=12))
    except Exception:  # noqa: BLE001
        return None
    if "Boletines/" not in h and "/contents/" not in h:
        return None
    return h


def sibom_existe(bid):
    return any(sibom_pagina(bid + k) for k in range(3))


def titulo_norma(t):
    t = re.sub(r"\s+", " ", t or "").strip()
    mnum = re.match(r"^([A-Za-zÁÉÍÓÚáéíóú ]{3,40}?\s+N\s?[º°o]?\.?\s*[\d][\d./\-]*(?:/\d+)?)", t)
    if mnum:
        t = mnum.group(1)
    corte = re.search(r"\s(Publicad[oa]|V\s?I\s?S\s?T\s?O|CONSIDERANDO|[A-ZÁÉÍÓÚ][a-záéíóú .]+,\s*\d{1,2}/\d{1,2}/\d{4})", t)
    if corte and corte.start() > 5:
        t = t[:corte.start()]
    t = t.strip(" -–:.")[:140]
    p = P.norm(t.split(" ")[0]) if t else ""
    k = ("ordenanza" if p.startswith("ordenanza") else "decreto" if p.startswith("decreto")
         else "resolucion" if p.startswith("resolucion") else "otro")
    return t, k


def sibom():
    est = P.leer("robot_estado.json", {})
    datos = P.leer("ordenanzas.json", {"items": []})
    items = {x["u"]: x for x in datos.get("items", [])}
    ultimo = int(est.get("sibom_ultimo", 15852))
    for x in items.values():          # título corto y tipo según la primera palabra
        x["t"], x["k"] = titulo_norma(x["t"])
    vivo = next((ultimo - k for k in range(8) if sibom_pagina(ultimo - k)), None)
    if vivo is None:
        P.log("SIBOM no responde desde el robot (probados", ultimo - 7, "a", ultimo, ")")
        P.escribir("ordenanzas.json", {"actualizado": P.AHORA, "items": sorted(items.values(), key=lambda x: (x.get("f", ""), x.get("b", 0)), reverse=True)})
        return
    ultimo = vivo
    # buscar el último boletín publicado (galope + búsqueda binaria)
    lo, paso = ultimo, 32
    while paso <= 4096 and sibom_existe(lo + paso):
        lo += paso
        paso *= 2
    hi = lo + paso
    while hi - lo > 3:
        mid = (lo + hi) // 2
        if sibom_existe(mid):
            lo = mid
        else:
            hi = mid
    maximo = lo + 2
    P.log("SIBOM último boletín aprox:", maximo, "(antes", ultimo, ")")
    desde = ultimo + 1 if est.get("sibom_ultimo") else maximo - 60
    if maximo - desde > 400:
        desde = maximo - 400
    hasta = min(maximo, desde + 70)
    procesados = nuevos = resumidos = 0
    leido = ultimo
    muestra = False
    for bid in range(desde, hasta + 1):
        if quedan() < 60:
            hasta = bid - 1
            break
        h = sibom_pagina(bid)
        if not h:
            continue
        leido = bid
        procesados += 1
        texto = limpio(h)
        mun = re.search(r"Boletines/\s*([^\n<|]+)", texto)
        mun = mun.group(1).strip() if mun else ""
        f = re.search(r"(\d{2})/(\d{2})/(\d{4})", texto)
        fecha = f"{f.group(3)}-{f.group(2)}-{f.group(1)}" if f else ""
        cont = list(re.finditer(r'<a[^>]+href="([^"]*/bulletins/\d+/contents/(\d+)[^"]*)"[^>]*>(.*?)</a>', h, re.S | re.I))
        if not muestra:
            muestra = True
            P.log("SIBOM muestra:", bid, mun, fecha, "contenidos:", len(cont), "|",
                  re.sub(r"\s+", " ", texto)[:250])
        for a in cont:
            t = re.sub(r"\s+", " ", limpio(a.group(3))).strip()
            if not t:
                continue
            u = urllib.parse.urljoin(SIBOM, a.group(1))
            if u in items:
                continue
            nuevos += 1
            items[u] = {"u": u, "m": mun, "t": t[:300], "f": fecha, "b": bid}
        time.sleep(0.4)
    for x in items.values():          # título corto y tipo según la primera palabra
        x["t"], x["k"] = titulo_norma(x["t"])
    # resumen: qué dice el artículo 1 de las ordenanzas nuevas
    for x in sorted(items.values(), key=lambda x: x.get("f", ""), reverse=True):
        if resumidos >= 45 or quedan() < 15:
            break
        if x["k"] != "ordenanza" or "x" in x:
            continue
        try:
            t = limpio(txt(P.http(x["u"], intentos=1, timeout=12)))
            m = re.search(r"ART[ÍI]CULO\s*1\s*[°º]?\s*[.:\-–)]*\s*(.{20,500}?)(?=ART[ÍI]CULO\s*2|$)", t, re.S | re.I)
            x["x"] = re.sub(r"\s+", " ", m.group(1)).strip()[:350] if m else ""
            resumidos += 1
            time.sleep(0.4)
        except Exception:  # noqa: BLE001
            x["x"] = ""
    est = P.leer("robot_estado.json", {})
    est["sibom_ultimo"] = max(leido, ultimo)
    P.escribir("robot_estado.json", est)
    lista = sorted(items.values(), key=lambda x: (x.get("f", ""), x.get("b", 0)), reverse=True)[:2500]
    P.log("SIBOM boletines leídos:", procesados, f"({desde}-{hasta})", "normas nuevas:", nuevos, "resúmenes:", resumidos)
    P.escribir("ordenanzas.json", {"actualizado": P.AHORA, "items": lista})
