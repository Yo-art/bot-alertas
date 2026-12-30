#!/usr/bin/env python3
"""
Avisos por Telegram de lo que abren y cierran traders de Copy Trading de Binance. SOLO AVISA: no opera.

    python bot_alertas.py --probar   # muestra lo último de cada trader y manda un mensaje de prueba
    python bot_alertas.py            # queda vigilando

Una ficha (un mensaje) por posición: si el trader suma o reduce, se actualiza ese mensaje sin sonar. El cierre
total llega como respuesta a la ficha, con sonido. Además avisa coincidencias entre traders y manda un resumen
diario y uno semanal.

Usa TELEGRAM_TOKEN y TELEGRAM_CHAT_ID del .env. No usa claves de Binance.
Lee la misma consulta pública que usa la página web (no es una API oficial: Binance puede cambiarla).
"""
import datetime as dt
import html
import json
import os
import re
import sys
import time

import requests

TRADERS = ["4751838302089254401", "5170016259600335617",
           "5237550357789132545",
           "4684215290674475521",      # 做交易的墨白
           "4788776444236355328",      # 星辰社区-意钦
           "4553378712623087105",      # Lee Jae-ho
           "5187466338239440897",      # UsGguiY
           "4566696155639181057",      # Eenis的绝对盘感
           "5152672783936404993"]      # Alpha猎手2026

# Apodo, puesto y palabra de cada trader. El ranking es un criterio propio armado el 28-12-2026
# (historial, capital propio, caída máxima y ganancia de copiadores): editalo a gusto.
FICHAS = {
    "4751838302089254401": ("BTC Star", 1, "Veterano fuerte"),
    "4684215290674475521": ("Mobai", 2, "Equilibrado"),
    "4788776444236355328": ("Yiqin", 3, "Acierta mucho, pierde grande"),
    "4553378712623087105": ("Lee", 4, "Agresivo con historia"),
    "5170016259600335617": ("Shuang", 5, "Popular, caídas fuertes"),
    "4566696155639181057": ("Eenis", 6, "Tranquilo"),
    "5187466338239440897": ("UsG", 7, "Mucho capital, poca historia"),
    "5237550357789132545": ("500u", 8, "Muy arriesgado"),
    "5152672783936404993": ("Alpha", 9, "Nuevo y muy activo"),
}

# Activos de Binance Futures que NO son cripto (acciones, materias primas, divisas), al 28-12-2026.
NO_CRIPTO = set("""XAU XAG TSLA XPT XPD INTC HOOD MSTR AMZN CRCL COIN PLTR COPPER EWY EWJ PAYP META NVDA GOOGL CL BZ NATGAS QQQ
SPY AAPL TSM MU SNDK MSFT AVGO BABA AMD QCOM USAR LITE ORCL DIS UBER CSCO HD SOXL MRVL CRWV WMT JPM V BRKB
FLNC DRAM RKLB CBRS SPCX OPENAI NBIS WDC ARM BE COHR QNTX LLY NVO BBX NOK EWT ASTS SKHYNIX SAMSUNG HYUNDAI
ANTHROPIC DELL IBM NOW CRM IREN ONDS BX HPE AMAT CRWD CRDO AAOI IWM AXTI NFLX COST URNM HIMS EBAY ZM DKNG RIVN
GME XLE EWZ BMNR UVXY ADBE GLW STXX ASML LRCX KLAC ALAB SMCI CIEN KORU SONY MVLL TQQQ SQQQ STRC CAT TXN FLEX
TER TTWO KSTR BSP BOT WEN INTW SNXX XBI BNC FWDI GEV VRT SNOW APP SKHY MUU SOXS TZA MINIMAX ZHIPU HK0700
HK1810 TENCENT SHAZ SOFI PANW PENG POPMART TMF TBT BITO PYPL GS SMH GIGADEV KO RDDT KUAISHOU MEITUAN
CSOPSKHYNIX2L CSOPSAMSUNG2L ZHONGJI SAMSUNGEM HANMI LGELECTRONICS NAVER KODEX200 GDX NET VST SHOP LYTE CXMT
UNITREE SKUU SKDD RAM DJT MRNA TEM MRK IONQ MARA PDD HK0625 NVDL TSLL DDOG TEAM MDB ZS GTLB GPRO BYD HK0992
PATH AMC CYPH ANET HUT APLD AGPU USDBRL MOONSHOT OURA OKLO TWST CVNA RUM XOM CRML BWET ACN MP SECZ UNH NKE
USDE VKTX MCD AKAM ZCSH MSTU SNPS RDW CEG BAC IBKR MDT EIDO EQT STM ABBV EWZS SMR OXY AMGN PFE MELI NU FRHC
ANT SOXX IGV ARTY IBIT CCJ ETN JNJ AMDL NIO XIAOMI HK1888 MEDIATEK FOXCONN ASE DAMD NVD ANDD ANUU EUR GBP
USDJPY TSMC JD RBLX FTNT IVV""".split())
HORA_RESUMEN = 22                                             # hora local del resumen diario
VENTANA = 24 * 3600 * 1000                                    # una coincidencia cuenta aperturas de las últimas 24 h
DIA_SEMANAL = 6                                               # 0 = lunes ... 6 = domingo
MIN_PCT_CAPITAL = 1.0                                         # no avisa posiciones menores a este % del capital del trader
PUESTOS_CON_DETALLE = 4                                       # del puesto 5 en adelante: solo apertura y cierre total
CADA = 30                                                     # segundos entre revisiones
BASE = "https://www.binance.com/bapi/futures/v1/friendly/future/copy-trade/lead-portfolio"
HEADERS = {"User-Agent": "Mozilla/5.0", "Content-Type": "application/json", "clienttype": "web"}
ESTADO = "alertas_vistas.json"


def leer_env(ruta=".env"):
    if os.path.exists(ruta):
        with open(ruta, encoding="utf-8-sig") as f:
            for linea in f:
                if "=" in linea and not linea.lstrip().startswith("#"):
                    k, v = linea.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


def respuesta(r):
    r.raise_for_status()
    j = r.json()
    if j.get("code") != "000000":
        raise RuntimeError(f"Binance respondió {j.get('code')}: {j.get('message')}")
    return j.get("data") or {}


def nombre(pid):
    try:
        return respuesta(requests.get(f"{BASE}/detail", params={"portfolioId": pid}, headers=HEADERS,
                                      timeout=20)).get("nickname") or pid
    except Exception:
        return pid


def operaciones(pid):
    ahora = int(time.time() * 1000)
    cuerpo = dict(portfolioId=pid, startTime=ahora - 7 * 86_400_000, endTime=ahora, pageSize=50)
    lista = respuesta(requests.post(f"{BASE}/order-history", json=cuerpo, headers=HEADERS, timeout=20)).get("list") or []
    return sorted(lista, key=lambda x: x["orderTime"])


def clave(pid, o):
    return "|".join(str(x) for x in (pid, o["symbol"], o["side"], o.get("positionSide"), o["orderTime"]))


def num(x, dec=8):
    """49000.5 -> 49.000,5 (formato argentino), sin ceros de más."""
    if 0 < abs(x) < 1:
        dec = 8
    t = f"{x:,.{dec}f}"
    if "." in t:
        t = t.rstrip("0").rstrip(".")
    return t.translate(str.maketrans(",.", ".,"))


def con_signo(x, dec=2):
    return ("+" if x > 0 else "") + num(x, dec)


def datos(o):
    """Sentido (LONG/SHORT) y si la orden abre o cierra."""
    pnl, compra, lado = float(o.get("totalPnl") or 0), o["side"] == "BUY", o.get("positionSide")
    if lado in ("LONG", "SHORT"):
        return lado, compra == (lado == "SHORT")
    cierre = pnl != 0                                      # modo One-way: un cierre trae PnL
    return (("SHORT" if compra else "LONG") if cierre else ("LONG" if compra else "SHORT")), cierre


def momento(o):
    return o.get("orderUpdateTime") or o["orderTime"]


def hora(ms):
    return dt.datetime.fromtimestamp(ms / 1000).strftime("%d-%m %H:%M")


def duracion(ms):
    m = max(0, int(ms / 60000))
    if m < 60:
        return f"{m} min"
    if m < 48 * 60:
        return f"{m // 60} h {m % 60} min"
    return f"{m // 1440} días"


def puesto(pid):
    return FICHAS.get(pid, ("", 99, ""))[1]


def apodo(pid, nombres):
    alias, p, _ = FICHAS.get(pid, ("", None, ""))
    return f"{alias} (#{p})" if p else html.escape(nombres.get(pid, pid))


# ------------------------------------------------------------------ consultas a Binance

def posiciones(pid, pagina):
    cuerpo = dict(portfolioId=pid, pageNumber=pagina, pageSize=50, sort="OPENING")
    return respuesta(requests.post(f"{BASE}/position-history", json=cuerpo, headers=HEADERS, timeout=20)).get("list") or []


def capital(pid):
    """Capital propio del trader (para saber cuánto pesa cada posición). None si no se puede leer."""
    try:
        d = respuesta(requests.get(f"{BASE}/detail", params={"portfolioId": pid}, headers=HEADERS, timeout=20))
        return float(d.get("marginBalance") or 0) or None
    except Exception:
        return None


def rendimiento(pid, nombre_trader, plazo):
    try:
        cuerpo = dict(pageNumber=1, pageSize=20, timeRange=plazo, dataType="AUM", favoriteOnly=False, hideFull=False,
                      nickname=nombre_trader, order="DESC", userAsset=0, portfolioType="ALL")
        url = BASE.replace("lead-portfolio", "home-page/query-list")
        lista = respuesta(requests.post(url, json=cuerpo, headers=HEADERS, timeout=20)).get("list") or []
        return next(float(x["roi"]) for x in lista if x.get("leadPortfolioId") == pid)
    except Exception:
        return None


def buscar_posicion(pid, symbol, lado, t, leer=posiciones):
    """La posición del historial a la que pertenece un cierre, o None si no se puede saber."""
    try:
        for pagina in (1, 2, 3):
            lista = leer(pid, pagina)
            for p in lista:
                if (p.get("symbol") == symbol and str(p.get("side", "")).upper() == lado
                        and p.get("opened", 0) <= t + 10_000
                        and (p.get("closed") is None or p["closed"] >= t - 10_000)):
                    return p
            if len(lista) < 50:
                break
    except Exception as e:
        print(f"No pude ver si la posición quedó cerrada ({type(e).__name__})")
    return None


# ------------------------------------------------------------------ Telegram

def telegram(metodo, **datos_envio):
    try:
        r = requests.post(f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}/{metodo}", timeout=20,
                          json=dict(chat_id=os.environ["TELEGRAM_CHAT_ID"], parse_mode="HTML",
                                    disable_web_page_preview=True, **datos_envio))
        return r.json()
    except Exception as e:                                 # no se imprime el error: trae el token en el link
        print(f"Telegram no respondió ({type(e).__name__})")
        return {}


def enviar(texto, silencio=False, responder=None):
    """Devuelve el número del mensaje enviado, o None si no salió."""
    extra = dict(disable_notification=silencio)
    if responder:
        extra.update(reply_to_message_id=responder, allow_sending_without_reply=True)
    r = telegram("sendMessage", text=texto, **extra)
    return r["result"]["message_id"] if r.get("ok") else None


def editar(mensaje_id, texto):
    """True: actualizado. False: ese mensaje ya no se puede editar. None: falló la conexión (reintentar)."""
    r = telegram("editMessageText", message_id=mensaje_id, text=texto)
    if r.get("ok") or "not modified" in str(r.get("description", "")):
        return True
    return False if r.get("error_code") == 400 else None


# ------------------------------------------------------------------ fichas de posición

def nueva_ficha(o, lado):
    return dict(symbol=o["symbol"], lado=lado,
                moneda=o.get("baseAsset") or re.sub(r"(USDT|USDC|USD1)$", "", o["symbol"]),
                cotiza=o.get("quoteAsset") or "USDT", q_ab=0.0, v_ab=0.0, q_ce=0.0, v_ce=0.0, pnl=0.0,
                sumas=0, reducciones=0, abrio=momento(o), ultima=momento(o), entrada=None, previa=False,
                msg=None, cap=None, duda=0)


def aplicar(f, o, cantidad, contar=True):
    """Suma a la ficha la parte todavía no contada de una orden."""
    precio, (_, cierre) = float(o["avgPrice"]), datos(o)
    if cierre:
        f["q_ce"] += cantidad
        f["v_ce"] += cantidad * precio
        f["pnl"] += float(o.get("totalPnl") or 0) * cantidad / float(o["executedQty"])
        f["reducciones"] += contar
    else:
        if contar and (f["q_ab"] > 0 or f["previa"]):
            f["sumas"] += 1
        f["q_ab"] += cantidad
        f["v_ab"] += cantidad * precio
    f["ultima"] = max(f["ultima"], momento(o))


def anteriores(lista, symbol, lado, desde):
    """Si por las órdenes de los últimos 7 días la posición ya venía abierta, la reconstruye."""
    f = None
    for o in sorted(lista, key=momento):
        l, cierre = datos(o)
        if o["symbol"] != symbol or l != lado or momento(o) >= desde or float(o["executedQty"]) <= 0:
            continue
        if f is None:
            if cierre:
                continue
            f = nueva_ficha(o, lado)
        aplicar(f, o, float(o["executedQty"]), contar=False)
        if f["q_ce"] >= f["q_ab"] * 0.999:
            f = None
    if f:
        f["previa"], f["pnl"], f["reducciones"] = True, 0.0, 0
    return f


def entrada(f):
    return f["entrada"] or (f["v_ab"] / f["q_ab"] if f["q_ab"] else None)


def abierta(f):
    return max(0.0, f["q_ab"] - f["q_ce"])


def valor(f):
    return abierta(f) * (entrada(f) or 0)


def titulo(f, pid):
    alias, p, _ = FICHAS.get(pid, ("", None, ""))
    medalla = {1: "🥇", 2: "🥈", 3: "🥉"}.get(p, f"#{p}" if p else "")
    accion = " ⚠️ no es cripto" if f["moneda"] in NO_CRIPTO else ""
    return f"<b>{f['lado']} {html.escape(f['moneda'])}</b>{accion} · {alias} {medalla}".rstrip()


def texto_ficha(f, pid, nombre_trader, cerrada=False):
    icono = "⚫ CERRADA ·" if cerrada else ("🟢" if f["lado"] == "LONG" else "🔴")
    lineas = [f"{icono} {titulo(f, pid)}",
              f"<code>{html.escape(nombre_trader)}</code> · {FICHAS.get(pid, ('', 0, ''))[2]}"]
    if f["previa"]:
        lineas.append("<i>Ya estaba abierta antes de este aviso</i>")
    if entrada(f):
        lineas.append(f"Entrada prom.: {num(entrada(f))} {f['cotiza']}")
    if not cerrada:
        if abierta(f) > 0:
            peso = f" ({num(100 * valor(f) / f['cap'], 1)}% de su capital)" if f["cap"] else ""
            lineas.append(f"Tamaño: {num(valor(f), 2)} {f['cotiza']} · {num(abierta(f))} {html.escape(f['moneda'])}{peso}")
        else:
            lineas.append("Tamaño: sin dato")
    cambios = []
    if f["sumas"]:
        cambios.append(f"Sumó {f['sumas']} {'vez' if f['sumas'] == 1 else 'veces'}")
    if f["reducciones"] and not cerrada:
        cambios.append(f"Redujo {f['reducciones']} {'vez' if f['reducciones'] == 1 else 'veces'} "
                       f"(PnL {con_signo(f['pnl'])})")
    if cambios:
        lineas.append(" · ".join(cambios))
    if f["duda"] and not cerrada:
        lineas.append("❔ Todavía no pude confirmar si cerró todo")
    cuando = f"abrió {hora(f['abrio'])}" if not f["previa"] else "abierta de antes"
    lineas.append(f"🕒 {cuando} · último movimiento {hora(f['ultima'])}")
    lineas.append(f'<a href="https://www.binance.com/es-AR/copy-trading/lead-details/{pid}">Ver perfil</a>')
    return "\n".join(lineas)


def resultado(f, pos):
    """Números del cierre total; usa los de la posición completa que publica Binance."""
    pos = pos or {}
    entra = float(pos.get("avgCost") or 0) or entrada(f)
    sale = float(pos.get("avgClosePrice") or 0) or (f["v_ce"] / f["q_ce"] if f["q_ce"] else None)
    pnl = float(pos["closingPnl"]) if pos.get("closingPnl") is not None else f["pnl"]
    movimiento = None
    if entra and sale:
        movimiento = (sale / entra - 1) * 100 * (1 if f["lado"] == "LONG" else -1)
    return entra, sale, pnl, movimiento


def texto_cierre(f, pid, pos):
    entra, sale, pnl, movimiento = resultado(f, pos)
    lineas = [f"{'✅' if pnl > 0 else '❌'} CERRÓ {titulo(f, pid)}",
              f"PnL: <b>{con_signo(pnl)} {f['cotiza']}</b>"]
    if movimiento is not None:
        lineas.append(f"Precio: {con_signo(movimiento)}% ({num(entra)} → {num(sale)})")
    if pos.get("roi") is not None:
        lineas.append(f"Sobre el margen: {con_signo(float(pos['roi']) * 100, 1)}% (x{pos.get('leverage', '?')})")
    if pos.get("opened") and pos.get("closed"):
        lineas.append(f"Duró {duracion(pos['closed'] - pos['opened'])}")
    lineas.append(f"🕒 {hora(f['ultima'])}")
    return "\n".join(lineas)


# ------------------------------------------------------------------ registro

def anotar(vistas, pid, **cambios):
    for periodo in ("_dia", "_sem"):
        d = vistas.setdefault(periodo, {}).setdefault(pid, dict(nuevas=0, cerradas=0, gan=0, per=0, pnl=0.0))
        for k, v in cambios.items():
            d[k] = d.get(k, 0) + v


def marcar_abierta(vistas, pid, f, abre):
    if f["moneda"] in NO_CRIPTO:
        return
    moneda = vistas.setdefault("_abiertas", {}).setdefault(f["moneda"], {})
    if abre:
        moneda[f"{pid}|{f['lado']}"] = f["ultima"]
    else:
        moneda.pop(f"{pid}|{f['lado']}", None)


class Trader:
    """Lo necesario para procesar un trader en una vuelta."""

    def __init__(self, pid, nombre_trader, vistas, mandar, cambiar, leer_pos, leer_cap):
        self.pid, self.nombre, self.vistas = pid, nombre_trader, vistas
        self.mandar, self.cambiar, self.leer_pos, self.leer_cap = mandar, cambiar, leer_pos, leer_cap
        self.fichas = vistas.setdefault("_pos", {})

    def publicar(self, f, silencio):
        """Crea la ficha o actualiza la que ya está. True si quedó al día en Telegram."""
        texto = texto_ficha(f, self.pid, self.nombre)
        if f["msg"]:
            ok = self.cambiar(f["msg"], texto)
            if ok is None:
                return False
            if ok:
                return True
        f["msg"] = self.mandar(texto, silencio=silencio)
        return f["msg"] is not None

    def cerrar(self, f, pos):
        chica = not f["msg"] and f["cap"] and f["q_ab"] * (entrada(f) or 0) < MIN_PCT_CAPITAL / 100 * f["cap"]
        if not chica:                                      # lo que nunca llegó al mínimo no se avisa
            if not f["msg"]:
                f["msg"] = self.mandar(texto_ficha(f, self.pid, self.nombre), silencio=True)
                if not f["msg"]:
                    return False
            if not self.mandar(texto_cierre(f, self.pid, pos), responder=f["msg"]):
                return False
            self.cambiar(f["msg"], texto_ficha(f, self.pid, self.nombre, cerrada=True))
        pnl = resultado(f, pos)[2]
        anotar(self.vistas, self.pid, cerradas=1, gan=int(pnl > 0), per=int(pnl <= 0), pnl=pnl)
        marcar_abierta(self.vistas, self.pid, f, False)
        return True

    def procesar(self, clave_pos, ordenes, historial):
        """Órdenes nuevas de una misma posición. True si ya se pueden dar por avisadas."""
        symbol, lado = ordenes[0][0]["symbol"], datos(ordenes[0][0])[0]
        cierres = [momento(o) for o, _ in ordenes if datos(o)[1]]
        pos = buscar_posicion(self.pid, symbol, lado, max(cierres), self.leer_pos) if cierres else None
        total = bool(pos) and pos.get("status") == "All Closed"
        despues = []
        if total and pos.get("closed"):
            despues = [(o, q) for o, q in ordenes if momento(o) > pos["closed"] + 10_000]
            ordenes = [(o, q) for o, q in ordenes if momento(o) <= pos["closed"] + 10_000]

        f = dict(self.fichas[clave_pos]) if clave_pos in self.fichas else None
        if f is None:
            desde = min(momento(o) for o, _ in ordenes)
            f = anteriores(historial, symbol, lado, desde) or nueva_ficha(ordenes[0][0], lado)
            if pos and pos.get("opened", desde) < desde - 60_000:
                f["previa"] = True
        sin_avisar = not f["msg"]
        for o, q in ordenes:
            aplicar(f, o, q)
        if pos and pos.get("avgCost"):
            f["entrada"] = float(pos["avgCost"])
        f["cap"] = f["cap"] or self.leer_cap(self.pid)

        if total:
            if not self.cerrar(f, pos):
                return False
            self.fichas.pop(clave_pos, None)
            if despues:                                    # volvió a abrir después de cerrar
                self.procesar(clave_pos, despues, [])
            return True

        f["duda"] = 1 if cierres and not pos else 0
        abre = any(not datos(o)[1] for o, _ in ordenes)
        chica = sin_avisar and f["cap"] and not f["previa"] and valor(f) < MIN_PCT_CAPITAL / 100 * f["cap"]
        completo = puesto(self.pid) <= PUESTOS_CON_DETALLE
        if not chica and (sin_avisar or completo):
            if not self.publicar(f, silencio=f["previa"] or not abre):
                return False
            if sin_avisar and not f["previa"]:
                anotar(self.vistas, self.pid, nuevas=1)
        if abre and not chica:
            marcar_abierta(self.vistas, self.pid, f, True)
        self.fichas[clave_pos] = f
        return True

    def revisar_dudas(self):
        """Cierres que Binance todavía no confirmaba: se vuelve a mirar durante unas vueltas."""
        for clave_pos, f in list(self.fichas.items()):
            if not clave_pos.startswith(self.pid + "|") or not 0 < f["duda"] <= 6:
                continue
            pos = buscar_posicion(self.pid, f["symbol"], f["lado"], f["ultima"], self.leer_pos)
            if pos and pos.get("status") == "All Closed":
                if self.cerrar(f, pos):
                    self.fichas.pop(clave_pos)
            elif pos:
                f["duda"] = 0
                if f["msg"]:
                    self.cambiar(f["msg"], texto_ficha(f, self.pid, self.nombre))
            else:
                f["duda"] += 1


def revisar(pid, trader, vistas, leer=operaciones, mandar=enviar, cambiar=editar, leer_pos=posiciones,
            leer_cap=capital):
    """Avisa lo nuevo. En la primera lectura de un trader solo memoriza, para no mandar todo lo viejo."""
    lista = leer(pid)
    if pid not in vistas:
        vistas[pid] = {clave(pid, o): float(o["executedQty"]) for o in lista}
        print(f"{trader}: listo, {len(lista)} operaciones anteriores memorizadas")
        return
    t = Trader(pid, trader, vistas, mandar, cambiar, leer_pos, leer_cap)
    t.revisar_dudas()
    grupos, marcas = {}, {}
    for o in sorted(lista, key=momento):
        k, qty = clave(pid, o), float(o["executedQty"])
        antes = vistas[pid].get(k, 0)
        if qty <= antes:
            continue
        clave_pos = f"{pid}|{o['symbol']}|{datos(o)[0]}"
        grupos.setdefault(clave_pos, []).append((o, qty - antes))
        marcas.setdefault(clave_pos, {})[k] = qty
    for clave_pos, ordenes in grupos.items():
        if t.procesar(clave_pos, ordenes, lista):          # si no sale, se reintenta en la próxima vuelta
            vistas[pid].update(marcas[clave_pos])
            print(f"Procesado: {trader} {clave_pos.split('|', 1)[1]} ({len(ordenes)} órdenes)")
            time.sleep(1)


# ------------------------------------------------------------------ coincidencias y resúmenes

def sigue_abierta(pid, moneda, lado, t, cache, leer=posiciones):
    """'abierta', 'parcial' (cerró una parte), 'cerrada', o None si ahora no se puede comprobar."""
    try:
        if pid not in cache:
            lista = []
            for pagina in (1, 2, 3):
                tramo = leer(pid, pagina)
                lista += tramo
                if len(tramo) < 50:
                    break
            cache[pid] = lista
    except Exception as e:
        print(f"No pude comprobar si sigue abierta ({type(e).__name__})")
        return None
    simbolos = {moneda + c for c in ("USDT", "USDC", "USD1")}
    propias = [p for p in cache[pid] if p.get("symbol") in simbolos and str(p.get("side", "")).upper() == lado]
    if any(p.get("status") == "All Closed" and (p.get("closed") or 0) >= t - 10_000 for p in propias):
        return "cerrada"
    return "parcial" if any(p.get("status") == "Partially Closed" for p in propias) else "abierta"


def coincidencias(vistas, nombres, mandar, ahora, leer_pos=posiciones):
    abiertas, avisadas = vistas.get("_abiertas", {}), vistas.setdefault("_coinc", {})
    cache = {}
    for moneda in list(abiertas):
        quienes = {k: t for k, t in abiertas[moneda].items() if ahora - t <= VENTANA}
        abiertas[moneda] = quienes
        ya = [k for k in avisadas.get(moneda, []) if k in quienes]
        avisadas[moneda] = ya
        if len({k.split("|")[0] for k in quienes}) < 2 or not set(quienes) - set(ya):
            continue
        estados = {k: sigue_abierta(k.split("|")[0], moneda, k.split("|")[1], t, cache, leer_pos)
                   for k, t in quienes.items()}
        for k, estado in estados.items():
            if estado == "cerrada":
                del quienes[k]                             # es el mismo diccionario guardado: queda borrada
        avisadas[moneda] = ya = [k for k in ya if k in quienes]
        confirmadas = {k: t for k, t in quienes.items() if estados[k]}
        if len({k.split("|")[0] for k in confirmadas}) < 2 or not set(confirmadas) - set(ya):
            continue
        quienes = confirmadas
        lados = {k.split("|")[1] for k in quienes}
        lineas = [f"⚡ <b>COINCIDENCIA en {html.escape(moneda)}</b>",
                  "Sentidos OPUESTOS ⚔️" if len(lados) > 1 else f"Todos en el mismo sentido: <b>{next(iter(lados))}</b>"]
        for lado, icono in (("LONG", "🟢"), ("SHORT", "🔴")):
            for k in sorted((k for k in quienes if k.endswith("|" + lado)), key=lambda k: puesto(k.split("|")[0])):
                horas = (ahora - quienes[k]) / 3_600_000
                cuando = "hace menos de 1 h" if horas < 1 else f"hace {int(horas)} h"
                parte = " · ya cerró una parte" if estados[k] == "parcial" else ""
                lineas.append(f"{icono} {lado}: {apodo(k.split('|')[0], nombres)} · {cuando}{parte}")
        if mandar("\n".join(lineas)):
            avisadas[moneda] = list(quienes)


def resumen(vistas, nombres, mandar, ahora, leer_pos=posiciones):
    """Una vez por día, en la primera revisión desde HORA_RESUMEN."""
    fecha = dt.datetime.fromtimestamp(ahora / 1000)
    hoy = fecha.strftime("%Y-%m-%d")
    if fecha.hour < HORA_RESUMEN or vistas.get("_resumen") == hoy:
        return
    dia, fichas = vistas.get("_dia", {}), vistas.get("_pos", {})
    lineas, quietos, cache = [f"📊 <b>RESUMEN DEL DÍA {fecha:%d-%m}</b>"], [], {}
    for pid in sorted(TRADERS, key=puesto):
        d = dia.get(pid)
        abiertas = [f for k, f in fichas.items() if k.startswith(pid + "|") and f["msg"]
                    and sigue_abierta(pid, f["moneda"], f["lado"], f["ultima"], cache, leer_pos) != "cerrada"]
        if not d and not abiertas:
            quietos.append(apodo(pid, nombres))
            continue
        texto = f"\n<b>{apodo(pid, nombres)}</b>"
        if d:
            texto += f"\nNuevas: {d.get('nuevas', 0)} · Cerradas: {d.get('cerradas', 0)}"
            if d.get("cerradas"):
                texto += (f" ({d.get('gan', 0)} ✅ {d.get('per', 0)} ❌)"
                          f"\nPnL de lo cerrado: <b>{con_signo(d.get('pnl', 0))} USDT</b>")
        if abiertas:
            nombres_ab = ", ".join(f"{f['lado']} {f['moneda']}" for f in abiertas[:6])
            texto += f"\nAbiertas ({len(abiertas)}): {html.escape(nombres_ab)}" + ("…" if len(abiertas) > 6 else "")
        lineas.append(texto)
    if quietos:
        lineas.append("\nSin movimientos: " + ", ".join(quietos))
    lineas.append("\n<i>El PnL es de cada trader, no tuyo. Las abiertas son las que vio el bot.</i>")
    if mandar("\n".join(lineas)):
        vistas["_resumen"], vistas["_dia"] = hoy, {}


def semanal(vistas, nombres, mandar, ahora, leer_roi=rendimiento):
    """El día DIA_SEMANAL, desde HORA_RESUMEN: compara a los traders para decidir a quién sacar."""
    fecha = dt.datetime.fromtimestamp(ahora / 1000)
    hoy = fecha.strftime("%Y-%m-%d")
    if fecha.weekday() != DIA_SEMANAL or fecha.hour < HORA_RESUMEN or vistas.get("_semanal") == hoy:
        return
    sem = vistas.get("_sem", {})
    filas = [(pid, sem.get(pid, {}), leer_roi(pid, nombres.get(pid, pid), "7D"),
              leer_roi(pid, nombres.get(pid, pid), "30D")) for pid in TRADERS]
    filas.sort(key=lambda x: (x[2] is None, -(x[2] or 0)))
    pct = lambda v: "sin dato" if v is None else con_signo(v, 1) + "%"
    lineas = [f"🗓 <b>RESUMEN SEMANAL al {fecha:%d-%m}</b>", "Ordenados por ROI de 7 días"]
    for i, (pid, d, r7, r30) in enumerate(filas, 1):
        lineas.append(f"\n{i}. <b>{apodo(pid, nombres)}</b>\nROI 7d: {pct(r7)} · 30d: {pct(r30)}\n"
                      f"Cerradas: {d.get('cerradas', 0)} ({d.get('gan', 0)} ✅ {d.get('per', 0)} ❌) · "
                      f"PnL {con_signo(d.get('pnl', 0))} USDT")
    lineas.append("\n<i>El ROI lo publica Binance; las cerradas son las que vio el bot.</i>")
    if mandar("\n".join(lineas)):
        vistas["_semanal"], vistas["_sem"] = hoy, {}


def extras(vistas, nombres, mandar=None, ahora=None):
    mandar, ahora = mandar or enviar, ahora or int(time.time() * 1000)
    for paso in (coincidencias, resumen, semanal):
        try:
            paso(vistas, nombres, mandar, ahora)
        except Exception as e:                             # un error acá no debe perder lo ya avisado
            print(f"No pude armar {paso.__name__} ({type(e).__name__}: {str(e)[:120]})")


def cargar():
    try:
        with open(ESTADO, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def guardar(vistas):
    with open(ESTADO, "w", encoding="utf-8") as f:
        json.dump(vistas, f, indent=0, sort_keys=True)


def acceso():
    """Dice si desde esta máquina Binance responde (200 = sí; 451 o 403 = bloqueado)."""
    ahora = int(time.time() * 1000)
    pruebas = [("Copy trading", lambda: requests.post(f"{BASE}/order-history", headers=HEADERS, timeout=20,
                json=dict(portfolioId=TRADERS[0], startTime=ahora - 86_400_000, endTime=ahora, pageSize=5))),
               ("Futuros real", lambda: requests.get("https://fapi.binance.com/fapi/v1/time", timeout=20)),
               ("Futuros demo", lambda: requests.get("https://demo-fapi.binance.com/fapi/v1/time", timeout=20))]
    for nombre_prueba, pedir in pruebas:
        try:
            print(f"{nombre_prueba}: HTTP {pedir().status_code}")
        except Exception as e:
            print(f"{nombre_prueba}: sin respuesta ({type(e).__name__})")


def una_vez(nombres):
    """Una sola revisión y termina (para GitHub Actions)."""
    vistas, fallas = cargar(), 0
    primera = not vistas
    nuevos = [p for p in TRADERS if p not in vistas]
    for pid in TRADERS:
        try:
            revisar(pid, nombres[pid], vistas)
        except Exception as e:
            fallas += 1
            print(f"{nombres[pid]}: no se pudo leer ({type(e).__name__}: {str(e)[:120]})")
    if vistas:
        extras(vistas, nombres)
        guardar(vistas)
    if primera and vistas:
        enviar("🔔 Alertas en la nube encendidas.")
    elif not primera:
        for pid in nuevos:
            if pid in vistas:
                enviar(f"🔔 Ahora también vigilo a {html.escape(nombres[pid])} "
                       f"({len(vistas[pid])} operaciones de los últimos 7 días ya memorizadas).")
    if fallas == len(TRADERS):
        sys.exit("No pude leer a ningún trader.")


def main():
    leer_env()
    if "--acceso" in sys.argv:
        return acceso()
    if not os.environ.get("TELEGRAM_TOKEN") or not os.environ.get("TELEGRAM_CHAT_ID"):
        sys.exit("Faltan TELEGRAM_TOKEN y TELEGRAM_CHAT_ID en el .env")
    nombres = {p: nombre(p) for p in TRADERS}
    if "--probar" in sys.argv:
        for pid in TRADERS:
            try:
                lista = operaciones(pid)
            except Exception as e:
                print(f"{nombres[pid]}: no se pudo leer -> {e}")
                continue
            print(f"\n{nombres[pid]}: {len(lista)} operaciones en los últimos 7 días")
            for o in lista[-3:]:
                print("  ", json.dumps(o))
            if lista:
                print("Mensaje de prueba enviado:", bool(enviar("PRUEBA (operación ya pasada)\n" + texto_ficha(
                    anteriores(lista, lista[-1]["symbol"], datos(lista[-1])[0], momento(lista[-1]) + 1)
                    or nueva_ficha(lista[-1], datos(lista[-1])[0]), pid, nombres[pid]))))
        return
    if "--una-vez" in sys.argv:
        return una_vez(nombres)
    vistas = cargar()
    enviar("🔔 Bot de alertas encendido. Vigilando: " + ", ".join(html.escape(n) for n in nombres.values()))
    fallas = {p: 0 for p in TRADERS}
    while True:
        for pid in TRADERS:
            try:
                revisar(pid, nombres[pid], vistas)
                fallas[pid] = 0
            except Exception as e:
                fallas[pid] += 1
                print(f"{time.strftime('%H:%M:%S')} {nombres[pid]}: no se pudo leer ({type(e).__name__}: {str(e)[:120]})")
                if fallas[pid] == 10:
                    enviar(f"⚠️ Hace varios minutos que no puedo leer a {html.escape(nombres[pid])}.")
        extras(vistas, nombres)
        guardar(vistas)
        time.sleep(CADA)


if __name__ == "__main__":
    main()
