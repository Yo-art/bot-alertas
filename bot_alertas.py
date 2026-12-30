#!/usr/bin/env python3
"""
Avisos por Telegram de lo que abren y cierran traders de Copy Trading de Binance. SOLO AVISA: no opera.

    python bot_alertas.py --probar   # muestra lo último de cada trader y manda un mensaje de prueba
    python bot_alertas.py            # queda vigilando

Cada posición queda encadenada en Telegram: apertura, sumas y cierres parciales (sin sonido) y cierre total,
cada uno respondiendo al mensaje anterior. Contesta comandos: /ayuda. Además avisa coincidencias entre traders y manda un resumen
diario y uno semanal.

Usa TELEGRAM_TOKEN y TELEGRAM_CHAT_ID del .env. No usa claves de Binance.
Lee la misma consulta pública que usa la página web (no es una API oficial: Binance puede cambiarla).
"""
import datetime as dt
import hashlib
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
CADA = 30                                                     # segundos entre revisiones
BASE = "https://www.binance.com/bapi/futures/v1/friendly/future/copy-trade/lead-portfolio"
HEADERS = {"User-Agent": "Mozilla/5.0", "Content-Type": "application/json", "clienttype": "web"}
ESTADO = "alertas_vistas.json"
# Datos públicos de mercado de Binance (spot). El precio de futuros casi siempre difiere muy poco.
PRECIOS = "https://data-api.binance.vision/api/v3/ticker/price"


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
    if responder and responder > 0:
        extra.update(reply_to_message_id=responder, allow_sending_without_reply=True)
    r = telegram("sendMessage", text=texto, **extra)
    return r["result"]["message_id"] if r.get("ok") else None


def telegram_api(metodo, **datos_envio):
    try:
        url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}/{metodo}"
        return requests.post(url, json=datos_envio, timeout=20).json()
    except Exception as e:
        print(f"Telegram no respondió ({type(e).__name__})")
        return {}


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


def cabeza(accion, f, pid, nombre_trader):
    return [f"{accion} {titulo(f, pid)}",
            f"<code>{html.escape(nombre_trader)}</code> · {FICHAS.get(pid, ('', 0, ''))[2]}"]


def cola(f, pid):
    return [f"🕒 {hora(f['ultima'])}",
            f'<a href="https://www.binance.com/es-AR/copy-trading/lead-details/{pid}">Ver perfil</a>']


def peso(f, monto):
    return f" ({num(100 * monto / f['cap'], 1)}% de su capital)" if f["cap"] else ""


def parte(ordenes, cierre):
    """(cantidad, precio promedio, valor, PnL) de las órdenes de apertura o de cierre de esta vuelta."""
    propias = [(o, q) for o, q in ordenes if datos(o)[1] == cierre]
    if not propias:
        return None
    q = sum(q for _, q in propias)
    v = sum(q * float(o["avgPrice"]) for o, q in propias)
    pnl = sum(float(o.get("totalPnl") or 0) * q / float(o["executedQty"]) for o, q in propias)
    return q, v / q, v, pnl


def texto_apertura(f, pid, nombre_trader):
    moneda, cotiza = html.escape(f["moneda"]), f["cotiza"]
    lineas = cabeza("🟢 ABRIÓ" if f["lado"] == "LONG" else "🔴 ABRIÓ", f, pid, nombre_trader)
    lineas += [f"Precio: {num(entrada(f))} {cotiza}",
               f"Cantidad: {num(abierta(f))} {moneda}",
               f"Valor: {num(valor(f), 2)} {cotiza}{peso(f, valor(f))}"]
    if f["q_ce"]:
        lineas.append(f"Ya cerró una parte: {num(f['q_ce'])} {moneda} (PnL {con_signo(f['pnl'])} {cotiza})")
    return "\n".join(lineas + cola(f, pid))


def texto_movimiento(f, pid, nombre_trader, ordenes):
    """Suma y/o cierre parcial de una posición que ya estaba abierta."""
    moneda, cotiza = html.escape(f["moneda"]), f["cotiza"]
    suma, cierre = parte(ordenes, False), parte(ordenes, True)
    accion = "🔁 MOVIÓ" if suma and cierre else ("➕ SUMÓ a" if suma else "➖ CERRÓ UNA PARTE de")
    lineas = cabeza(accion, f, pid, nombre_trader)
    if f["previa"]:
        lineas.append("<i>La posición ya estaba abierta antes de que el bot la viera</i>")
    if suma:
        lineas.append(f"Agregó: {num(suma[0])} {moneda} a {num(suma[1])} ({num(suma[2], 2)} {cotiza})")
    if cierre:
        lineas.append(f"Cerró: {num(cierre[0])} {moneda} a {num(cierre[1])} · PnL <b>{con_signo(cierre[3])} {cotiza}</b>")
    lineas.append("<b>Queda así:</b>")
    if abierta(f) > 0:
        lineas.append(f"Cantidad: {num(abierta(f))} {moneda}")
        if entrada(f):
            lineas += [f"Promedio: {num(entrada(f))} {cotiza}",
                       f"Valor: {num(valor(f), 2)} {cotiza}{peso(f, valor(f))}"]
    else:
        lineas.append("Cantidad: sin dato (sigue abierta)")
        if entrada(f):
            lineas.append(f"Promedio: {num(entrada(f))} {cotiza}")
    if f["duda"]:
        lineas.append("❔ Todavía no pude confirmar si cerró todo")
    return "\n".join(lineas + cola(f, pid))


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

    def __init__(self, pid, nombre_trader, vistas, mandar, leer_pos, leer_cap):
        self.pid, self.nombre, self.vistas = pid, nombre_trader, vistas
        self.mandar, self.leer_pos, self.leer_cap = mandar, leer_pos, leer_cap
        self.fichas = vistas.setdefault("_pos", {})

    def publicar(self, f, texto, silencio):
        """Manda el mensaje respondiendo al anterior de esa posición y lo deja como último."""
        nuevo = self.mandar(texto, silencio=silencio, responder=f["msg"])
        if nuevo is None:
            return False
        f["msg"] = nuevo
        return True

    def cerrar(self, f, pos):
        chica = not f["msg"] and f["cap"] and f["q_ab"] * (entrada(f) or 0) < MIN_PCT_CAPITAL / 100 * f["cap"]
        if not chica:                                      # lo que nunca llegó al mínimo no se avisa
            if not f["msg"] and not f["previa"]:           # abrió y cerró entre dos revisiones
                resumen_apertura = dict(f, q_ce=0.0, pnl=0.0, ultima=f["abrio"])
                if not self.publicar(f, texto_apertura(resumen_apertura, self.pid, self.nombre), True):
                    return False
            if self.mandar(texto_cierre(f, self.pid, pos), responder=f["msg"]) is None:
                return False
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
        if not chica:
            nueva = sin_avisar and not f["previa"]
            texto = (texto_apertura(f, self.pid, self.nombre) if nueva and abierta(f) > 0
                     else texto_movimiento(f, self.pid, self.nombre, ordenes))
            if not self.publicar(f, texto, silencio=not nueva):
                return False
            if nueva:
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
            else:
                f["duda"] += 1


def revisar(pid, trader, vistas, leer=operaciones, mandar=enviar, leer_pos=posiciones, leer_cap=capital):
    """Avisa lo nuevo. En la primera lectura de un trader solo memoriza, para no mandar todo lo viejo."""
    lista = leer(pid)
    if pid not in vistas:
        vistas[pid] = {clave(pid, o): float(o["executedQty"]) for o in lista}
        print(f"{trader}: listo, {len(lista)} operaciones anteriores memorizadas")
        return
    if pid in vistas.get("_mudos", []):                    # silenciado: se sigue todo, no se manda nada
        mandar = lambda texto, **_: -1
    t = Trader(pid, trader, vistas, mandar, leer_pos, leer_cap)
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


def texto_resumen(vistas, nombres, ahora, leer_pos=posiciones):
    fecha = dt.datetime.fromtimestamp(ahora / 1000)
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
    return "\n".join(lineas)


def resumen(vistas, nombres, mandar, ahora, leer_pos=posiciones):
    """Una vez por día, en la primera revisión desde HORA_RESUMEN."""
    fecha = dt.datetime.fromtimestamp(ahora / 1000)
    hoy = fecha.strftime("%Y-%m-%d")
    if fecha.hour < HORA_RESUMEN or vistas.get("_resumen") == hoy:
        return
    if mandar(texto_resumen(vistas, nombres, ahora, leer_pos)):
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


# ------------------------------------------------------------------ comandos

AYUDA = """<b>Comandos</b>
/abiertas – posiciones abiertas con precio de entrada y actual (también /abiertas BTC o /abiertas alpha)
/precios – lo mismo que /abiertas (también /precios BTC)
/trader alpha – detalle de un trader
/hoy – resumen del día hasta ahora
/ranking – los 9 ordenados por rendimiento
/silenciar 500u – no avisar sus órdenes
/activar 500u – volver a avisarlas
/ayuda – esta lista

<i>Respondo en la próxima revisión (hasta unos 5 minutos).</i>"""

MENU = [("abiertas", "Posiciones abiertas"), ("precios", "Abiertas con precio actual"), ("trader", "Detalle de un trader"), ("hoy", "Resumen del día"),
        ("ranking", "Los 9 por rendimiento"), ("silenciar", "Apagar avisos de un trader"),
        ("activar", "Prender avisos de un trader"), ("ayuda", "Lista de comandos")]


def buscar_trader(texto, nombres):
    t = texto.strip().lower()
    if not t:
        return None
    hallados = [p for p in TRADERS if t == FICHAS.get(p, ("",))[0].lower()]
    hallados = hallados or [p for p in TRADERS
                            if t in FICHAS.get(p, ("",))[0].lower() or t in nombres.get(p, "").lower()]
    return hallados[0] if len(hallados) == 1 else None


def abiertas_de(pid, vistas, leer, leer_pos):
    """Reconstruye lo abierto de un trader (ocultan sus posiciones): fichas del bot, cierres parciales
    del historial y órdenes de los últimos 7 días."""
    cache, lista = {}, leer(pid)
    sigue_abierta(pid, "", "", 0, cache, leer_pos)
    if pid not in cache:
        raise RuntimeError("sin historial")
    halladas = {}
    for p in cache[pid]:
        if p.get("status") == "Partially Closed":
            lado = str(p.get("side", "")).upper()
            halladas[(p["symbol"], lado)] = (re.sub(r"(USDT|USDC|USD1)$", "", p["symbol"]), lado,
                                             float(p.get("avgCost") or 0) or None, None)
    candidatas = {(o["symbol"], datos(o)[0]) for o in lista}
    candidatas |= {(f["symbol"], f["lado"]) for k, f in vistas.get("_pos", {}).items() if k.startswith(pid + "|")}
    for symbol, lado in candidatas:
        f = vistas.get("_pos", {}).get(f"{pid}|{symbol}|{lado}") or anteriores(lista, symbol, lado, 10 ** 15)
        if not f or sigue_abierta(pid, f["moneda"], lado, f["ultima"], cache, leer_pos) == "cerrada":
            continue
        previo = halladas.get((symbol, lado))
        halladas[(symbol, lado)] = (f["moneda"], lado, (previo and previo[2]) or entrada(f), abierta(f) or None)
    return sorted(halladas.values())


def precios_actuales():
    """Todos los precios spot en una sola consulta. Si falla devuelve {} y se muestra sin precio actual."""
    try:
        r = requests.get(PRECIOS, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
        r.raise_for_status()
        return {x["symbol"]: float(x["price"]) for x in r.json()}
    except Exception as e:
        print(f"No pude leer precios ({type(e).__name__}: {str(e)[:120]})")
        return {}


def precio_de(moneda, precios):
    """Precio actual de una moneda. 1000PEPE y similares son el precio de PEPE multiplicado."""
    moneda = moneda.upper()
    if moneda in NO_CRIPTO:                                # una cripto con el mismo nombre no es lo mismo
        return None
    m = re.match(r"(1000000|1000)(.+)", moneda)
    base, factor = (m.group(2), int(m.group(1))) if m else (moneda, 1)
    for nombre_par, por in ((moneda, 1), (base, factor)):
        for cotizada in ("USDT", "USDC"):
            if precios.get(nombre_par + cotizada):
                return precios[nombre_par + cotizada] * por
    return None


def linea_abierta(moneda, lado, precio, cantidad, actual=None):
    texto = f"{'🟢' if lado == 'LONG' else '🔴'} {lado} {html.escape(moneda)}"
    if precio:
        texto += f" · entrada {num(precio)}"
    if precio and cantidad:
        texto += f" · {num(precio * cantidad, 0)} USDT"
    if actual:
        texto += f"\n      ahora {num(float(f'{actual:.6g}'))}"
        if precio:
            a_favor = (actual / precio - 1) * 100 * (1 if lado == "LONG" else -1)
            texto += f" · {'✅' if a_favor >= 0 else '❌'} {con_signo(round(a_favor, 2))}%"
    return texto


PIE_PRECIOS = ("El % es cuánto se movió el precio a favor o en contra desde la entrada, sin apalancamiento. "
               "Precio actual: mercado spot de Binance.")


def lineas_abiertas(filas, precios):
    return [linea_abierta(*x, actual=precio_de(x[0], precios)) for x in filas]


def cmd_abiertas(arg, vistas, nombres, leer, leer_pos):
    precios, pedido = precios_actuales(), arg.strip().upper()
    pedido = re.sub(r"(?<=.)(USDT|USDC)$", "", pedido)
    # Primero el nombre exacto de un trader; después una cripto ("BTC" no es "BTC Star"); después parte de un nombre.
    exacto = any(pedido == FICHAS.get(p, ("",))[0].upper() for p in TRADERS)
    es_cripto = not exacto and (pedido == "BTC" or precio_de(pedido, precios) is not None)
    uno = None if es_cripto else buscar_trader(arg, nombres)
    moneda = "" if uno else pedido
    lineas, sin_leer = [f"📂 <b>POSICIONES ABIERTAS{' · ' + html.escape(moneda) if moneda else ''}</b>"], []
    actual = precio_de(moneda, precios) if moneda else None
    if actual:
        lineas.append(f"Precio actual: {num(float(f'{actual:.6g}'))}")
    encabezado = len(lineas)
    for pid in [uno] if uno else sorted(TRADERS, key=puesto):
        try:
            filas = abiertas_de(pid, vistas, leer, leer_pos)
        except Exception:
            sin_leer.append(apodo(pid, nombres))
            continue
        filas = [x for x in filas if not moneda or x[0].upper() == moneda]
        if filas:
            lineas.append(f"\n<b>{apodo(pid, nombres)}</b>\n" + "\n".join(lineas_abiertas(filas[:15], precios))
                          + (f"\n…y {len(filas) - 15} más" if len(filas) > 15 else ""))
    if len(lineas) == encabezado:
        lineas.append("No encontré ninguna.")
    if sin_leer:
        lineas.append("\nNo pude leer: " + ", ".join(sin_leer))
    lineas.append("\n<i>Reconstruido a partir de sus órdenes e historial: puede faltar alguna antigua. "
                  f"Los montos son aproximados. {PIE_PRECIOS}</i>")
    return "\n".join(lineas)


def porcentaje(v):
    return "sin dato" if v is None else con_signo(v, 1) + "%"


def cmd_trader(arg, vistas, nombres, leer, leer_pos, leer_roi, leer_cap):
    pid = buscar_trader(arg, nombres)
    if not pid:
        return "¿Cuál? Escribí, por ejemplo, /trader alpha\nApodos: " + ", ".join(
            FICHAS[p][0] for p in sorted(TRADERS, key=puesto) if p in FICHAS)
    nombre_trader, cap = nombres.get(pid, pid), leer_cap(pid)
    d = vistas.get("_dia", {}).get(pid, {})
    lineas = [f"👤 <b>{apodo(pid, nombres)}</b>",
              f"<code>{html.escape(nombre_trader)}</code> · {FICHAS.get(pid, ('', 0, ''))[2]}",
              f"ROI 7d: {porcentaje(leer_roi(pid, nombre_trader, '7D'))} · "
              f"30d: {porcentaje(leer_roi(pid, nombre_trader, '30D'))}"]
    if cap:
        lineas.append(f"Capital propio: {num(cap, 0)} USDT")
    lineas.append(f"Desde el último resumen: {d.get('nuevas', 0)} nuevas, {d.get('cerradas', 0)} cerradas, "
                  f"PnL {con_signo(d.get('pnl', 0))} USDT")
    if pid in vistas.get("_mudos", []):
        lineas.append("🔇 Silenciado")
    try:
        filas = abiertas_de(pid, vistas, leer, leer_pos)
        lineas.append("\n<b>Abiertas</b>" if filas else "\nSin posiciones abiertas a la vista.")
        if filas:
            lineas += lineas_abiertas(filas[:15], precios_actuales()) + [f"<i>{PIE_PRECIOS}</i>"]
    except Exception:
        lineas.append("\nAhora no pude leer sus posiciones.")
    lineas.append(f'\n<a href="https://www.binance.com/es-AR/copy-trading/lead-details/{pid}">Ver perfil</a>')
    return "\n".join(lineas)


def cmd_ranking(nombres, leer_roi):
    filas = [(p, leer_roi(p, nombres.get(p, p), "7D"), leer_roi(p, nombres.get(p, p), "30D")) for p in TRADERS]
    filas.sort(key=lambda x: (x[2] is None, -(x[2] or 0)))
    lineas = ["🏆 <b>RANKING por ROI de 30 días</b>"]
    for i, (pid, r7, r30) in enumerate(filas, 1):
        lineas.append(f"{i}. <b>{apodo(pid, nombres)}</b>\n     30d {porcentaje(r30)} · 7d {porcentaje(r7)}")
    lineas.append("\n<i>El número entre paréntesis es el puesto del ranking fijo.</i>")
    return "\n".join(lineas)


def responder_comando(texto, vistas, nombres, leer=operaciones, leer_pos=posiciones, leer_roi=rendimiento,
                      leer_cap=capital):
    partes = texto.strip().split(maxsplit=1)
    orden, arg = partes[0].lower().split("@")[0], partes[1] if len(partes) > 1 else ""
    if orden in ("/abiertas", "/precios"):
        return cmd_abiertas(arg, vistas, nombres, leer, leer_pos)
    if orden == "/trader":
        return cmd_trader(arg, vistas, nombres, leer, leer_pos, leer_roi, leer_cap)
    if orden == "/hoy":
        return texto_resumen(vistas, nombres, int(time.time() * 1000), leer_pos)
    if orden == "/ranking":
        return cmd_ranking(nombres, leer_roi)
    if orden in ("/silenciar", "/activar"):
        pid = buscar_trader(arg, nombres)
        if not pid:
            return f"¿A quién? Por ejemplo: {orden} 500u"
        mudos = [p for p in vistas.get("_mudos", []) if p != pid]
        vistas["_mudos"] = mudos + [pid] if orden == "/silenciar" else mudos
        if orden == "/silenciar":
            return (f"🔇 {apodo(pid, nombres)} silenciado. Sigue contando en resúmenes y coincidencias. "
                    f"Para volver: /activar {FICHAS.get(pid, ('',))[0]}")
        return f"🔔 {apodo(pid, nombres)} activado."
    if orden in ("/ayuda", "/help", "/start"):
        return AYUDA
    return None                                            # otros comandos pueden ser de otro bot


def partir(texto, largo=3900):
    trozos, actual = [], ""
    for linea in texto.split("\n"):
        if actual and len(actual) + len(linea) + 1 > largo:
            trozos.append(actual)
            actual = ""
        actual += ("\n" if actual else "") + linea
    return trozos + [actual]


def comandos(vistas, nombres, pedir=None, mandar=None, ahora=None, **lectores):
    """Contesta lo que escribiste desde la última revisión. Solo atiende a tu chat."""
    pedir, mandar, ahora = pedir or telegram_api, mandar or enviar, ahora or time.time()
    # El contador de mensajes leídos es propio de cada bot: si cambió el token, se empieza de nuevo.
    huella = hashlib.sha256(os.environ.get("TELEGRAM_TOKEN", "").split(":")[0].encode()).hexdigest()[:10]
    if vistas.get("_bot") != huella:
        vistas["_bot"] = huella
        vistas.pop("_upd", None)
        vistas.pop("_menu", None)
    if vistas.get("_menu") != len(MENU):
        menu = [dict(command=c, description=d) for c, d in MENU]
        if pedir("setMyCommands", commands=menu).get("ok"):
            vistas["_menu"] = len(MENU)
    r = pedir("getUpdates", offset=vistas.get("_upd", 0), timeout=0, allowed_updates=["message"])
    if not r.get("ok"):
        if r:
            print(f"No pude leer comandos: {str(r.get('description'))[:150]}")
        return
    print(f"Comandos: {len(r.get('result', []))} mensajes nuevos")
    for u in r.get("result", []):
        vistas["_upd"] = u["update_id"] + 1
        m = u.get("message") or {}
        texto = m.get("text") or ""
        if str(m.get("chat", {}).get("id")) != str(os.environ.get("TELEGRAM_CHAT_ID")):
            print("Ignoré un mensaje de un chat distinto de TELEGRAM_CHAT_ID")
            continue
        if not texto.startswith("/") or ahora - m.get("date", 0) > 3600:
            continue
        try:
            respuesta_texto = responder_comando(texto, vistas, nombres, **lectores)
        except Exception as e:
            print(f"Falló un comando ({type(e).__name__}: {str(e)[:120]})")
            respuesta_texto = "No pude responder ahora. Probá de nuevo en unos minutos."
        for trozo in partir(respuesta_texto) if respuesta_texto else []:
            mandar(trozo)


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
    comandos(vistas, nombres)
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
                print("Mensaje de prueba enviado:", bool(enviar(f"PRUEBA: {apodo(pid, nombres)} operó {lista[-1]['symbol']}")))
        return
    if "--una-vez" in sys.argv:
        return una_vez(nombres)
    vistas = cargar()
    enviar("🔔 Bot de alertas encendido. Vigilando: " + ", ".join(html.escape(n) for n in nombres.values()))
    fallas = {p: 0 for p in TRADERS}
    while True:
        comandos(vistas, nombres)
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
