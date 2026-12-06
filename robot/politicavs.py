#!/usr/bin/env python3
"""Robot de Politicavs.

Corre en GitHub Actions (cada 3 h). Solo usa la biblioteca estándar de Python.
- Legisladores y votaciones nominales: API pública ArgentinaDatos
  (https://argentinadatos.com, datos de las actas oficiales de HCDN y Senado).
- Noticias y señales judiciales: Google Noticias (RSS), por persona, en tandas.
Nunca borra datos buenos: si una fuente falla, deja lo que había.
"""
import datetime as dt
import email.utils
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(RAIZ, "data")
API = "https://api.argentinadatos.com/v1"
UA = "Mozilla/5.0 (Politicavs robot; +https://github.com/klasito7/politicavs)"
HOY = dt.date.today()
AHORA = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
DESDE_VOTOS = os.environ.get("POLITICAVS_DESDE", "2025-01-01")
TANDA = int(os.environ.get("POLITICAVS_TANDA", "60"))
PAUSA = float(os.environ.get("POLITICAVS_PAUSA", "0.8"))
LOG = []


def log(*a):
    s = " ".join(str(x) for x in a)
    LOG.append(s)
    print(s, flush=True)


# ---------------------------------------------------------------- utilidades
def http(url, intentos=3, timeout=40):
    """GET con reintentos. Las pruebas reemplazan esta función."""
    ult = None
    for i in range(intentos):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            ult = e
            time.sleep(2 + i * 3)
    raise RuntimeError(f"{url}: {ult}")


def http_post(url, datos, timeout=30):
    req = urllib.request.Request(url, data=datos, headers={
        "User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def get_json(url):
    return json.loads(http(url).decode("utf-8"))


def leer(nombre, defecto):
    p = os.path.join(DATA, nombre)
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return defecto


def escribir(nombre, obj):
    os.makedirs(DATA, exist_ok=True)
    p = os.path.join(DATA, nombre)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, p)


def norm(s):
    s = unicodedata.normalize("NFD", str(s or ""))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"[^a-z0-9, ]", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def titulo_nombre(s):
    s = str(s or "").strip()
    if s.isupper() or s.islower():
        s = " ".join(p.capitalize() for p in s.split())
    return s


def clave(apellido, nombre):
    ap = norm(apellido).replace(",", " ").strip()
    no = norm(nombre).replace(",", " ").split()
    return f"{ap}|{no[0] if no else ''}"


def separar(nombre_completo):
    """'Apellido, Nombre' -> (apellido, nombre). Sin coma: última palabra = apellido."""
    s = str(nombre_completo or "").strip()
    if "," in s:
        ap, no = s.split(",", 1)
        return ap.strip(), no.strip()
    partes = s.split()
    if len(partes) >= 2:
        return partes[-1], " ".join(partes[:-1])
    return s, ""


def fecha_iso(s):
    s = str(s or "").strip()
    if not s:
        return ""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return m.group(0)
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    return s[:10]


def pick(d, *claves, defecto=""):
    for k in claves:
        if isinstance(d, dict) and d.get(k) not in (None, ""):
            return d[k]
    return defecto


VOTO = [
    (re.compile(r"afirm|a favor|^si$|^s$|positiv"), "A"),
    (re.compile(r"negat|en contra|^no$|^n$"), "N"),
    (re.compile(r"absten"), "B"),
    (re.compile(r"ausen"), "X"),
    (re.compile(r"presid"), "P"),
]


def codigo_voto(s):
    t = norm(s)
    for rx, c in VOTO:
        if rx.search(t):
            return c
    return "?"


# ---------------------------------------------------------------- legisladores
def vigente(inicio, fin):
    i, f = fecha_iso(inicio), fecha_iso(fin)
    hoy = HOY.isoformat()
    return (not i or i <= hoy) and (not f or f >= hoy)


def cargar_legisladores():
    previo = leer("legisladores.json", {"lista": []})
    personas = {}
    ok = {"D": False, "S": False}
    try:
        lista = get_json(f"{API}/diputados/diputados")
        if lista:
            log("Muestra diputado:", json.dumps({k: v for k, v in lista[-1].items() if k != "foto"}, ensure_ascii=False)[:400])
        for d in lista:
            pm = d.get("periodoMandato") or {}
            cese = fecha_iso(d.get("ceseFecha"))
            if cese and cese < HOY.isoformat():
                continue
            if not vigente(pm.get("inicio") or d.get("juramentoFecha"), pm.get("fin")):
                continue
            ap, no = titulo_nombre(d.get("apellido")), titulo_nombre(d.get("nombre"))
            k = clave(ap, no)
            personas[k] = {
                "id": k, "c": "D", "ap": ap, "no": no,
                "pr": titulo_nombre(d.get("provincia")), "bl": titulo_nombre(d.get("bloque")),
                "ini": fecha_iso(pm.get("inicio")), "fin": fecha_iso(pm.get("fin")),
                "g": d.get("genero") or "", "src": "argentinadatos", "aid": d.get("id"),
            }
        ok["D"] = True
        log("Diputados vigentes:", sum(1 for p in personas.values() if p["c"] == "D"))
    except Exception as e:  # noqa: BLE001
        log("ERROR diputados:", e)
    try:
        for s in get_json(f"{API}/senado/senadores"):
            pr = s.get("periodoReal") or s.get("periodoLegal") or {}
            if not vigente(pr.get("inicio"), pr.get("fin")):
                continue
            ap, no = separar(s.get("nombre"))
            ap, no = titulo_nombre(ap), titulo_nombre(no)
            k = clave(ap, no)
            personas[k] = {
                "id": k, "c": "S", "ap": ap, "no": no,
                "pr": titulo_nombre(s.get("provincia")),
                "bl": titulo_nombre(s.get("bloque") or s.get("partido")),
                "pa": titulo_nombre(s.get("partido")),
                "ini": fecha_iso(pr.get("inicio")), "fin": fecha_iso(pr.get("fin")),
                "src": "argentinadatos", "aid": s.get("id"),
            }
        ok["S"] = True
        log("Senadores vigentes:", sum(1 for p in personas.values() if p["c"] == "S"))
    except Exception as e:  # noqa: BLE001
        log("ERROR senadores:", e)
    # si una cámara falló, conservar la versión anterior de esa cámara
    for p in previo.get("lista", []):
        if not ok.get(p.get("c")) and p["id"] not in personas:
            personas[p["id"]] = p
    return personas


# ---------------------------------------------------------------- votaciones
def actas_de(camara, anio):
    ruta = "diputados" if camara == "D" else "senado"
    data = get_json(f"{API}/{ruta}/actas/{anio}")
    if isinstance(data, dict):
        data = data.get("actas") or data.get("data") or []
    return data


def cargar_votaciones(personas):
    previo = leer("votaciones.json", {"actas": [], "leg": []})
    anios = sorted({int(DESDE_VOTOS[:4]), HOY.year})
    anios = list(range(anios[0], HOY.year + 1))
    actas_raw = []
    fallo = set()
    for c in ("D", "S"):
        for a in anios:
            try:
                lst = actas_de(c, a)
                actas_raw += [(c, x) for x in lst]
                log(f"Actas {c} {a}:", len(lst))
            except Exception as e:  # noqa: BLE001
                fallo.add((c, a))
                log(f"ERROR actas {c} {a}:", e)

    # índice de legisladores para votos (incluye a los que ya no están)
    leg, idx = [], {}
    por_apellido = {}
    for p in personas.values():
        por_apellido.setdefault((p["c"], norm(p["ap"])), []).append(p["id"])

    def indice(c, nombre, bloque, provincia):
        ap, no = separar(nombre)
        k = clave(ap, no)
        if k not in personas:
            cand = por_apellido.get((c, norm(ap)), [])
            if len(cand) == 1:
                k = cand[0]
        if k not in idx:
            idx[k] = len(leg)
            p = personas.get(k)
            leg.append({
                "id": k, "c": c, "n": f"{titulo_nombre(ap)}, {titulo_nombre(no)}".strip(", "),
                "bl": titulo_nombre(bloque) or (p or {}).get("bl", ""),
                "pr": titulo_nombre(provincia) or (p or {}).get("pr", ""),
                "act": k in personas,
            })
        elif bloque and not leg[idx[k]]["bl"]:
            leg[idx[k]]["bl"] = titulo_nombre(bloque)
        return idx[k]

    actas = []
    raros = {}
    muestras = set()
    for c, x in actas_raw:
        if c not in muestras and (x.get("votos") or []):
            muestras.add(c)
            log(f"Muestra voto {c}:", json.dumps(x["votos"][0], ensure_ascii=False)[:300],
                "| claves acta:", ",".join(list(x.keys())[:25]))
        f = fecha_iso(pick(x, "fecha", "fechaVotacion", "date"))
        if not f or f < DESDE_VOTOS:
            continue
        aid = pick(x, "actaId", "id", "acta")
        votos = pick(x, "votos", "votaciones", "detalle", defecto=[]) or []
        grupos = {"A": [], "N": [], "B": [], "X": [], "P": [], "?": []}
        for v in votos:
            nom = pick(v, "nombre", "diputado", "senador", "legislador", "apellidoNombre")
            if not nom:
                continue
            i = indice(c, nom, pick(v, "bloque", "partido"), pick(v, "provincia", "distrito"))
            crudo = pick(v, "tipoVoto", "voto", "sentido", "votoDescripcion", "resultado")
            cod = codigo_voto(crudo)
            if cod == "?":
                raros[str(crudo)] = raros.get(str(crudo), 0) + 1
            grupos[cod].append(i)
        cnt = {k: len(v) for k, v in grupos.items()}
        actas.append({
            "id": f"{c}{aid}", "c": c, "f": f,
            "t": str(pick(x, "titulo", "title", "descripcion"))[:300],
            "d": str(pick(x, "descripcion", "proyecto"))[:400] if pick(x, "titulo") else "",
            "p": str(pick(x, "proyecto", "expediente"))[:120],
            "r": str(pick(x, "resultado")).strip().lower(),
            "a": int(pick(x, "afirmativos", "votosAfirmativos", defecto=cnt["A"]) or 0),
            "n": int(pick(x, "negativos", "votosNegativos", defecto=cnt["N"]) or 0),
            "b": int(pick(x, "abstenciones", defecto=cnt["B"]) or 0),
            "x": int(pick(x, "ausentes", defecto=cnt["X"]) or 0),
            "q": str(pick(x, "tipoMayoria", "mayoria", "quorumTipo"))[:60],
            "v": {k: v for k, v in grupos.items() if v},
            "u": (f"https://diputados.argentinadatos.com/actas/{aid}" if c == "D"
                  else "https://www.senado.gob.ar/votaciones/actas"),
        })

    # Si una consulta falló, recuperar del archivo anterior las actas de ese año/cámara
    if fallo and previo.get("actas"):
        viejos = previo.get("leg", [])
        nuevos_ids = {a["id"] for a in actas}
        for a in previo["actas"]:
            if (a["c"], int(a["f"][:4])) in fallo and a["id"] not in nuevos_ids:
                v2 = {}
                for cod, lst in a.get("v", {}).items():
                    v2[cod] = []
                    for i in lst:
                        if i < len(viejos):
                            o = viejos[i]
                            v2[cod].append(indice(o["c"], o["n"], o.get("bl"), o.get("pr")))
                a = dict(a, v=v2)
                actas.append(a)

    if raros:
        log("Votos sin reconocer:", json.dumps(sorted(raros.items(), key=lambda kv: -kv[1])[:10], ensure_ascii=False))
    actas.sort(key=lambda a: (a["f"], a["id"]), reverse=True)
    if not actas and previo.get("actas"):
        log("Sin actas nuevas: se conserva el archivo anterior")
        return previo
    return {"actualizado": AHORA, "desde": DESDE_VOTOS, "leg": leg, "actas": actas}


# ---------------------------------------------------------------- resúmenes
CORTE = re.compile(r"\b(DICT\.|DICTAMEN DE (MAY|MIN)|VOT\.?\s*EN\s*(GRAL|GENERAL|PART)|VOTACI[OÓ]N EN|T[IÍ]TULO\s+[IVXL\d]|CAP[IÍ]TULO|CAP\.\s|ART[IÍ]CULOS?\b|ARTS?\.|EN GENERAL|EN PARTICULAR|O\.?\s?D\.?\s?\d|CD-\d|PE-\d|S-\d)", re.I)
PROC = re.compile(r"apartamiento|mocion|habilitacion|cuestion de privilegio|reconsideracion|levantamiento|homenaje|acta de la sesion|plan de labor|sobre tablas|modificacion propuesta|^od de acuerdos|acuerdos? para designacion", re.I)


def tema(a):
    """Tema del proyecto votado (sin 'O.D. 123 -' ni 'VOT. EN GRAL.')."""
    t = a.get("t", "") or ""
    base = t
    if a.get("c") == "S" and re.match(r"\s*O\.?\s*D\.?\s*\d", t) and a.get("p"):
        base = a["p"]
    base = re.sub(r"^\s*(O\.?\s*D\.?\s*[\d/]+\s*(,|y|Y)?\s*)+[-–:.]?\s*", "", base)
    m = CORTE.search(base)
    if m and m.start() > 8:
        base = base[: m.start()]
    return re.sub(r"[\s.,;:-]+$", "", re.sub(r"\s+", " ", base)).strip()


def clave_tema(a):
    t = tema(a)
    if len(t) < 5 or PROC.search(norm(a.get("t", ""))) or PROC.search(norm(t)):
        return ""
    return norm(t)[:120]


MODELOS = ["gemini-flash-latest", "gemini-2.5-flash", "gemini-flash-lite-latest", "gemini-2.5-flash-lite"]


def prompt_resumen(a):
    return (
        "Explicá en 2 o 3 oraciones, en castellano rioplatense simple y de forma neutral (sin opinar ni calificar), "
        "de qué se trata este proyecto que votó el Congreso argentino: qué propone o cambia y a quién afecta. "
        "Buscá en la web para no inventar. Si no encontrás información confiable, respondé solo: SIN_DATOS.\n"
        f"Cámara: {'Diputados' if a['c'] == 'D' else 'Senado'}. Fecha de la votación: {a['f']}.\n"
        f"Título del acta: {a['t']}\nProyecto: {a.get('p', '')}\nDescripción: {a.get('d', '')}")


def gemini(texto, clave_api):
    ult = None
    for modelo in MODELOS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent?key={clave_api}"
        body = json.dumps({"contents": [{"parts": [{"text": texto}]}], "tools": [{"google_search": {}}],
                           "generationConfig": {"temperature": 0.2}}).encode()
        try:
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=60) as r:
                j = json.loads(r.read().decode())
            cand = (j.get("candidates") or [{}])[0]
            txt = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []) if not p.get("thought")).strip()
            if not txt:
                raise RuntimeError(f"respuesta vacía ({cand.get('finishReason', '?')}) {json.dumps(j)[:200]}")
            fuentes = []
            for ch in (cand.get("groundingMetadata") or {}).get("groundingChunks", []) or []:
                w = ch.get("web") or {}
                if w.get("uri"):
                    fuentes.append({"u": w["uri"], "t": w.get("title", "")})
            return txt, fuentes[:4], modelo
        except Exception as e:  # noqa: BLE001
            ult = e
            if any(c in str(e) for c in ("429", "404", "503", "vacía")):
                continue
            break
    raise RuntimeError(str(ult))


def cargar_resumenes(votos):
    res = leer("resumenes.json", {"items": {}})
    items = res.get("items", {})
    clave_api = os.environ.get("GEMINI_API_KEY", "").strip()
    if not clave_api:
        log("Resúmenes: falta el secreto GEMINI_API_KEY, se saltean")
        return res
    hechos, errores = 0, 0
    tope = int(os.environ.get("POLITICAVS_RESUMENES", "30"))
    for a in votos.get("actas", []):
        k = clave_tema(a)
        if not k:
            continue
        viejo = items.get(k)
        if viejo and not (viejo.get("sin") and viejo.get("d", "") < (HOY - dt.timedelta(days=7)).isoformat()):
            continue
        if hechos >= tope or errores >= 3:
            break
        try:
            txt, fuentes, modelo = gemini(prompt_resumen(a), clave_api)
            if "SIN_DATOS" in txt or len(txt) < 20:
                items[k] = {"t": "", "sin": True, "d": HOY.isoformat()}
            else:
                items[k] = {"t": txt[:700], "fu": fuentes, "m": modelo, "d": HOY.isoformat(), "tema": tema(a)}
            hechos += 1
            time.sleep(4)
        except Exception as e:  # noqa: BLE001
            errores += 1
            log("Resumen ERROR:", str(e)[:200])
    log("Resúmenes nuevos:", hechos, "total:", len(items))
    return {"actualizado": AHORA, "items": items}


# ---------------------------------------------------------------- noticias
JUDICIAL = [
    ("condena", re.compile(r"\bcondena(do|da|dos|das|ron)?\b|\bcondeno\b|condena firme")),
    ("absolucion", re.compile(r"\babsuel(to|ta|tos|tas|ve|ven)\b|absolucion")),
    ("sobreseimiento", re.compile(r"sobrese")),
    ("procesamiento", re.compile(r"\bprocesad[oa]s?\b|procesamiento|\bprocesaron\b|\bprocesan\b|\bproceso a\b")),
    ("juicio", re.compile(r"elev(a|o|an|aron)? a juicio|juicio oral|banquillo")),
    ("detencion", re.compile(r"\bdetenid[oa]s?\b|detencion|prision preventiva|arresto domiciliario")),
    ("indagatoria", re.compile(r"indagatoria")),
    ("imputacion", re.compile(r"\bimputad[oa]s?\b|imputacion|\bimputo\b|\bimputan\b")),
    ("allanamiento", re.compile(r"allanamiento|allanaron")),
    ("denuncia", re.compile(r"\bdenuncia|denunciad[oa]")),
    ("judicial", re.compile(r"\bcausa\b|\bfiscal\b|\bjuez\b|\bjueza\b|camara federal|comodoro py|corte suprema|tribunal oral|casacion")),
]


ORDENANZA = re.compile(r"ordenanza|concejo deliberante|\bhcd\b|concejales|\bconcejal|tasa municipal|presupuesto municipal")


def señal_judicial(titulo):
    t = norm(titulo)
    for etiqueta, rx in JUDICIAL:
        if rx.search(t):
            return etiqueta
    return ""


# ---- solo medios argentinos
EXTRANJEROS_TLD = {"uy", "cl", "py", "bo", "pe", "mx", "es", "co", "ve", "ec", "br", "cu", "do", "gt", "hn", "sv",
                   "ni", "cr", "pa", "pr", "it", "fr", "de", "uk", "us", "ch", "pt", "ca", "au"}
EXTRANJEROS_DOM = {
    "elpais.com", "elmundo.es", "cadenaser.com", "eldiario.es", "europapress.es", "rtve.es", "abc.es",
    "eluniversal.com", "milenio.com", "excelsior.com", "elsoldemexico.com", "jornada.com", "proceso.com",
    "latercera.com", "emol.com", "cooperativa.cl", "biobiochile.cl", "eldinamo.cl",
    "ultimahora.com", "hoy.com", "lanacion.com.py", "abc.com.py",
    "montevideo.com", "elobservador.com", "elpais.com.uy", "subrayado.com", "telemundo.com", "univision.com",
    "eltiempo.com", "semana.com", "elespectador.com", "eluniverso.com", "primicias.ec",
    "elcomercio.pe", "larepublica.pe", "rpp.pe", "correodelorinoco", "eldeber.com", "lostiempos.com",
    "mercopress.com", "cnn.com", "bbc.com", "dw.com", "france24.com", "rfi.fr", "euronews.com", "swissinfo.ch",
    "nytimes.com", "washingtonpost.com", "theguardian.com", "bloomberglinea.com", "voanoticias.com",
}
EXTRANJEROS_NOMBRE = re.compile(
    r"\b(paraguay|montevideo|mexico|peru|colombia|colombiano|espana|venezuela|bolivia|ecuador|honduras|hidalgo|chile)\b|"
    r"la diaria|abc color|el sol de mexico|el universal|cadena ser|eldiario\.es|^el pais\b|la nueva espana|la jornada|la tercera|"
    r"cnn en espanol|\bbbc\b|deutsche welle|\bdw\b|france 24|\brfi\b|telemundo|univision|mercopress|voz de america|euronews|^el mundo$|^el tiempo$", re.I)


def dominio(url):
    h = urllib.parse.urlparse(url or "").netloc.lower()
    return h[4:] if h.startswith("www.") else h


def es_argentina(it):
    d = it.get("dm") or dominio(it.get("r", ""))
    if d and "news.google" not in d:
        if d.endswith(".ar"):
            return True
        if d.rsplit(".", 1)[-1] in EXTRANJEROS_TLD:
            return False
        if any(d == x or d.endswith("." + x) for x in EXTRANJEROS_DOM):
            return False
    return not EXTRANJEROS_NOMBRE.search(norm(it.get("s", "")))


def gnews(q):
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": q, "hl": "es-419", "gl": "AR", "ceid": "AR:es-419"})
    raiz = ET.fromstring(http(url, intentos=2, timeout=25))
    out = []
    for it in raiz.iter("item"):
        tit = html.unescape(it.findtext("title") or "").strip()
        src = it.find("source")
        fuente = (it.findtext("source") or "").strip()
        dm = dominio(src.get("url", "")) if src is not None else ""
        if fuente and tit.endswith(" - " + fuente):
            tit = tit[: -len(fuente) - 3].strip()
        fecha = ""
        try:
            fecha = email.utils.parsedate_to_datetime(it.findtext("pubDate")).strftime("%Y-%m-%dT%H:%M")
        except Exception:  # noqa: BLE001
            pass
        x = {"t": tit, "u": (it.findtext("link") or "").strip(), "s": fuente, "f": fecha, "dm": dm}
        if es_argentina(x):
            out.append(x)
    return out


def decodificar_gnews(u):
    """Link de Google Noticias -> link real del diario (para el modo lector)."""
    m = re.search(r"/articles/([^?/]+)", u or "")
    if not m:
        return u
    gid = m.group(1)
    pag = http(f"https://news.google.com/rss/articles/{gid}", intentos=1, timeout=20).decode("utf-8", "ignore")
    sg = re.search(r'data-n-a-sg="([^"]+)"', pag)
    ts = re.search(r'data-n-a-ts="([^"]+)"', pag)
    if not sg or not ts:
        raise RuntimeError("sin firma")
    interno = ["garturlreq", [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None, 0, 1],
                              "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0], gid, int(ts.group(1)), sg.group(1)]
    freq = [[["Fbv4je", json.dumps(interno), None, "generic"]]]
    txt = http_post("https://news.google.com/_/DotsSplashUi/data/batchexecute",
                    urllib.parse.urlencode({"f.req": json.dumps(freq)}).encode()).decode("utf-8", "ignore")
    datos = json.loads(txt.split("\n\n")[1])[:-2]
    real = json.loads(datos[0][2])[1]
    if not str(real).startswith("http"):
        raise RuntimeError("respuesta rara")
    return real


def decodificar_tanda(noticias, tope):
    """Busca el link real de las noticias nuevas (primero judiciales y portada)."""
    pend = []
    for x in noticias.get("portada", []):
        if not x.get("r"):
            pend.append((0 if x.get("j") else 1, x.get("f", ""), x))
    for lst in noticias.get("por", {}).values():
        for x in lst:
            if not x.get("r"):
                pend.append((0 if x.get("j") else 2, x.get("f", ""), x))
    pend.sort(key=lambda t: (t[0], "".join(chr(0x10FFFF - ord(c)) for c in t[1])))
    ok = err = 0
    for _, _, x in pend[:tope]:
        if err >= 6:
            break
        try:
            x["r"] = decodificar_gnews(x["u"])
            ok += 1
            err = 0
        except Exception as e:  # noqa: BLE001
            err += 1
            log("Link real ERROR:", str(e)[:150])
        time.sleep(PAUSA)
    # copiar los links ya resueltos a la misma nota en otras listas
    mapa = {}
    for x in noticias.get("portada", []) + [y for l in noticias.get("por", {}).values() for y in l]:
        if x.get("r"):
            mapa[x["u"]] = x["r"]
    for x in noticias.get("portada", []) + [y for l in noticias.get("por", {}).values() for y in l]:
        if not x.get("r") and x["u"] in mapa:
            x["r"] = mapa[x["u"]]
    log("Links reales resueltos:", ok, "pendientes:", max(0, len(pend) - ok))
    return noticias


def probar_lector(noticias):
    """Prueba una vez el lector (r.jina.ai) para saber si anda."""
    for x in noticias.get("portada", []):
        if x.get("r"):
            try:
                t = http("https://r.jina.ai/" + x["r"], intentos=1, timeout=40).decode("utf-8", "ignore")
                log("Prueba lector:", len(t), "caracteres |", t[:120].replace("\n", " "))
            except Exception as e:  # noqa: BLE001
                log("Prueba lector ERROR:", str(e)[:150])
            return


def nombre_corto(p):
    no = (p.get("no") or "").split()
    return f"{no[0] if no else ''} {p.get('ap', '')}".strip()


def consulta(p):
    n = nombre_corto(p)
    if p.get("tipo") == "intendente":
        m = p["m"]
        return (f'"Municipio de {m}" OR "Municipalidad de {m}" OR "Concejo Deliberante de {m}" '
                f'OR "intendente de {m}" OR "intendenta de {m}"' + (f' OR "{n}"' if n.strip() else ""))
    if p.get("tipo") in ("ejecutivo", "gobernador"):
        return f'"{n}"'
    rol = "(diputado OR diputada)" if p.get("c") == "D" else "(senador OR senadora)"
    return f'"{n}" {rol}'


def cargar_noticias(personas, funcionarios, intendentes=()):
    previo = leer("noticias.json", {"por": {}, "portada": []})
    estado = leer("robot_estado.json", {"cursor": 0})
    por = previo.get("por", {})
    todos = []
    for f in funcionarios:
        todos.append(dict(f, id=f["id"]))
    destacados = [p["id"] for p in todos]
    legs = sorted(personas.values(), key=lambda p: p["id"])
    cur = estado.get("cursor", 0) % max(1, len(legs) or 1)
    tanda = legs[cur:cur + TANDA] + (legs[: max(0, cur + TANDA - len(legs))] if legs else [])
    estado["cursor"] = (cur + TANDA) % max(1, len(legs) or 1)
    ints = sorted(intendentes, key=lambda p: p["id"])
    tm = int(os.environ.get("POLITICAVS_TANDA_MUNI", "35"))
    cm = estado.get("cursor_m", 0) % max(1, len(ints) or 1)
    tanda_m = (ints[cm:cm + tm] + ints[: max(0, cm + tm - len(ints))]) if ints else []
    estado["cursor_m"] = (cm + tm) % max(1, len(ints) or 1)
    lista = todos + tanda + tanda_m
    fallos = 0
    for p in lista:
        if fallos >= 8:
            log("Demasiados errores en Google Noticias, se corta la tanda")
            break
        try:
            items = gnews(consulta(p))
            fallos = 0
        except Exception as e:  # noqa: BLE001
            fallos += 1
            log("noticias", p["id"], "ERROR", e)
            continue
        viejos = {x["u"]: x for x in por.get(p["id"], [])}
        for it in items:
            it["j"] = señal_judicial(it["t"])
            if p.get("tipo") == "intendente" and ORDENANZA.search(norm(it["t"])):
                it["o"] = 1
            viejos[it["u"]] = {**viejos.get(it["u"], {}), **it}
        merged = sorted([x for x in viejos.values() if es_argentina(x)], key=lambda x: x.get("f", ""), reverse=True)[:12]
        por[p["id"]] = merged
        time.sleep(PAUSA)
    portada = previo.get("portada", [])
    try:
        nuevas = []
        for q in ("Congreso de la Nación sesión votación", "Senado de la Nación votó ley", "Cámara de Diputados de la Nación aprobó",
                  "Comodoro Py funcionario", "procesado exfuncionario", "sobreseído político"):
            for it in gnews(q):
                it["j"] = señal_judicial(it["t"])
                it["q"] = q
                nuevas.append(it)
            time.sleep(PAUSA)
        vistos = {}
        for it in nuevas + portada:
            if it["u"] in vistos:
                if it.get("r") and not vistos[it["u"]].get("r"):
                    vistos[it["u"]]["r"] = it["r"]
            else:
                vistos[it["u"]] = it
        portada = sorted([x for x in vistos.values() if es_argentina(x)], key=lambda x: x.get("f", ""), reverse=True)[:120]
    except Exception as e:  # noqa: BLE001
        log("ERROR portada:", e)
    antes = sum(len(v) for v in por.values())
    por = {k: [x for x in v if es_argentina(x)] for k, v in por.items()}
    log("Noticias extranjeras sacadas:", antes - sum(len(v) for v in por.values()))
    escribir("robot_estado.json", estado)
    log("Noticias: personas consultadas", len(lista), "destacados", len(destacados))
    return {"actualizado": AHORA, "por": por, "portada": portada}


# ---------------------------------------------------------------- novedades
def novedades(votos_prev, votos, noticias_prev, noticias, nombres):
    nov = leer("novedades.json", {"items": []})
    items = nov.get("items", [])
    ids_prev = {a["id"] for a in votos_prev.get("actas", [])}
    primera = not ids_prev
    for a in votos.get("actas", [])[:400]:
        if a["id"] not in ids_prev and not primera:
            items.append({"k": "voto", "f": AHORA, "id": a["id"], "t": a["t"], "c": a["c"], "r": a["r"]})
    for pid, lst in noticias.get("por", {}).items():
        prev = {x["u"] for x in noticias_prev.get("por", {}).get(pid, [])}
        for x in lst:
            if x["u"] not in prev and x.get("j") and noticias_prev.get("por", {}).get(pid) is not None:
                items.append({"k": "judicial", "f": x.get("f") or AHORA, "pid": pid,
                              "n": nombres.get(pid, pid), "t": x["t"], "u": x["u"], "s": x.get("s", ""), "j": x["j"]})
    items = [it for it in items if it["k"] != "judicial" or es_argentina(it)]
    vistos, out = set(), []
    for it in sorted(items, key=lambda x: x.get("f", ""), reverse=True):
        k = (it["k"], it.get("id") or it.get("u"))
        if k in vistos:
            continue
        vistos.add(k)
        out.append(it)
    return {"actualizado": AHORA, "items": out[:300]}


# ---------------------------------------------------------------- main
def main():
    funcionarios = leer("funcionarios.json", {"lista": []}).get("lista", [])
    personas = cargar_legisladores()
    escribir("legisladores.json", {"actualizado": AHORA, "lista": sorted(personas.values(), key=lambda p: (p["c"], p["ap"]))})

    votos_prev = leer("votaciones.json", {"actas": []})
    votos = cargar_votaciones(personas)
    escribir("votaciones.json", votos)
    log("Actas guardadas:", len(votos.get("actas", [])), "legisladores con votos:", len(votos.get("leg", [])))

    escribir("resumenes.json", cargar_resumenes(votos))

    if os.environ.get("POLITICAVS_SIN_PROVINCIA") != "1":
        import provincia
        provincia.correr(sys.modules[__name__])
    intendentes = leer("intendentes.json", {"lista": []}).get("lista", [])

    noticias_prev = leer("noticias.json", {"por": {}})
    if os.environ.get("POLITICAVS_SIN_NOTICIAS") == "1":
        noticias = noticias_prev
    else:
        noticias = cargar_noticias(personas, funcionarios, intendentes)
        noticias = decodificar_tanda(noticias, int(os.environ.get("POLITICAVS_LINKS", "250")))
        probar_lector(noticias)
        escribir("noticias.json", noticias)

    nombres = {p["id"]: nombre_corto(p) for p in personas.values()}
    nombres.update({f["id"]: nombre_corto(f) for f in funcionarios})
    nombres.update({f["id"]: nombre_corto(f) + f" ({f['m']})" for f in intendentes})
    escribir("novedades.json", novedades(votos_prev, votos, noticias_prev, noticias, nombres))
    escribir("estado.json", {"actualizado": AHORA, "log": LOG[-60:]})
    return 0


if __name__ == "__main__":
    sys.exit(main())
