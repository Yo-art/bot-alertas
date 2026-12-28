#!/usr/bin/env python3
"""
Avisos por Telegram de lo que abren y cierran traders de Copy Trading de Binance. SOLO AVISA: no opera.

    python bot_alertas.py --probar   # muestra lo último de cada trader y manda un mensaje de prueba
    python bot_alertas.py            # queda vigilando

Manda un solo mensaje por trader con todo lo nuevo (órdenes del mismo par y sentido, sumadas) y, en los
cierres, dice si la posición quedó cerrada del todo. Además avisa cuando dos o más traders abren la misma
cripto (mismo sentido u opuesto) y manda un resumen por día.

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


def datos(o):
    """Sentido (LONG/SHORT) y si la orden abre o cierra."""
    pnl, compra, lado = float(o.get("totalPnl") or 0), o["side"] == "BUY", o.get("positionSide")
    if lado in ("LONG", "SHORT"):
        return lado, compra == (lado == "SHORT")
    cierre = pnl != 0                                      # modo One-way: un cierre trae PnL
    return (("SHORT" if compra else "LONG") if cierre else ("LONG" if compra else "SHORT")), cierre


def momento(o):
    return o.get("orderUpdateTime") or o["orderTime"]


def agrupar(nuevas):
    """Suma las órdenes nuevas del mismo par, sentido y tipo (apertura o cierre)."""
    grupos = {}
    for o, cantidad in nuevas:                             # cantidad = lo que todavía no se avisó
        lado, cierre = datos(o)
        g = grupos.setdefault((o["symbol"], lado, cierre), dict(
            symbol=o["symbol"], lado=lado, cierre=cierre, qty=0.0, valor=0.0, pnl=0.0, n=0, t=0, desde=momento(o),
            moneda=o.get("baseAsset") or re.sub(r"(USDT|USDC|USD1)$", "", o["symbol"]),
            cotiza=o.get("quoteAsset") or "USDT", claves=[]))
        parte = cantidad / float(o["executedQty"])
        g["qty"] += cantidad
        g["valor"] += cantidad * float(o["avgPrice"])
        g["pnl"] += float(o.get("totalPnl") or 0) * parte
        g["n"] += 1
        g["t"] = max(g["t"], momento(o))
        g["desde"] = min(g["desde"], momento(o))
    return sorted(grupos.values(), key=lambda g: g["desde"])


def posiciones(pid, pagina):
    cuerpo = dict(portfolioId=pid, pageNumber=pagina, pageSize=50, sort="OPENING")
    return respuesta(requests.post(f"{BASE}/position-history", json=cuerpo, headers=HEADERS, timeout=20)).get("list") or []


def buscar_posicion(pid, g, leer=posiciones):
    """La posición del historial a la que pertenece un cierre, o None si no se puede saber."""
    try:
        for pagina in (1, 2, 3):
            lista = leer(pid, pagina)
            for p in lista:
                if (p.get("symbol") == g["symbol"] and str(p.get("side", "")).upper() == g["lado"]
                        and p.get("opened", 0) <= g["t"] + 10_000
                        and (p.get("closed") is None or p["closed"] >= g["t"] - 10_000)):
                    return p
            if len(lista) < 50:
                break
    except Exception as e:
        print(f"No pude ver si la posición quedó cerrada ({type(e).__name__})")
    return None


def bloque(g, pos=None, ahora=None):
    precio = g["valor"] / g["qty"]
    hora = dt.datetime.fromtimestamp(g["t"] / 1000).strftime("%d-%m %H:%M")
    hace = max(0, int(((ahora or time.time()) - g["t"] / 1000) / 60))
    es_accion = g["moneda"] in NO_CRIPTO
    lineas = ["✅ <b>CIERRE</b>" if g["cierre"] else ("🟢 <b>APERTURA</b>" if g["lado"] == "LONG" else "🔴 <b>APERTURA</b>"),
              f"Movimiento: <b>{g['lado']}</b>",
              f"{'Activo' if es_accion else 'Cripto'}: <b>{html.escape(g['moneda'])}</b>"
              + (" ⚠️ no es cripto" if es_accion else ""),
              f"Precio: {num(precio)} {g['cotiza']}",
              f"Cantidad: {num(g['qty'])} {html.escape(g['moneda'])}",
              f"Valor: {num(g['valor'], 2)} {g['cotiza']}"]
    if g["cierre"]:
        signo = "+" if g["pnl"] > 0 else ""
        lineas.append(f"PnL: <b>{signo}{num(g['pnl'], 2)} {g['cotiza']}</b> {'📈' if g['pnl'] > 0 else '📉'}")
        if pos and pos.get("avgCost"):
            lineas.append(f"Entrada promedio: {num(float(pos['avgCost']))} · x{pos.get('leverage', '?')}")
        estado = (pos or {}).get("status")
        if estado == "All Closed":
            lineas.append("🔒 <b>CERRÓ TODA la posición</b>")
        elif estado == "Partially Closed":
            lineas.append("⏳ <b>Cierre parcial</b>: la posición sigue abierta")
        else:
            lineas.append("❔ No pude confirmar si cerró toda la posición")
    ordenes = f" · {g['n']} órdenes sumadas" if g["n"] > 1 else ""
    lineas.append(f"🕒 {hora} (hace {hace} min){ordenes}")
    return "\n".join(lineas)


def cabecera(pid, nombre_trader):
    alias, puesto, palabra = FICHAS.get(pid, ("", None, ""))
    if puesto is None:
        return f"👤 <b>{html.escape(nombre_trader)}</b>"
    medalla = {1: "🥇", 2: "🥈", 3: "🥉"}.get(puesto, "🏅")
    return (f"👤 <b>{alias}</b> ({html.escape(nombre_trader)})\n"
            f"{medalla} Puesto {puesto} de {len(FICHAS)} · {palabra}")


def armar(pid, nombre_trader, grupos, leer_pos=posiciones):
    """Devuelve [(texto, grupos incluidos)], partido si pasa el largo máximo de Telegram."""
    enlace = f'<a href="https://www.binance.com/es-AR/copy-trading/lead-details/{pid}">Ver perfil</a>'
    tope = cabecera(pid, nombre_trader)
    partes, texto, dentro = [], tope, []
    for g in grupos:
        pos = buscar_posicion(pid, g, leer_pos) if g["cierre"] else None
        g["estado"] = (pos or {}).get("status")
        b = bloque(g, pos)
        if dentro and len(texto) + len(b) > 3600:
            partes.append((texto + "\n\n" + enlace, dentro))
            texto, dentro = tope, []
        texto += "\n\n" + b
        dentro.append(g)
    if dentro:
        partes.append((texto + "\n\n" + enlace, dentro))
    return partes


def enviar(texto):
    try:
        r = requests.post(f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}/sendMessage", timeout=20,
                          json=dict(chat_id=os.environ["TELEGRAM_CHAT_ID"], text=texto, parse_mode="HTML",
                                    disable_web_page_preview=True))
        return bool(r.json().get("ok"))
    except Exception as e:                                 # no se imprime el error: trae el token en el link
        print(f"Telegram no respondió ({type(e).__name__})")
        return False


def revisar(pid, trader, vistas, leer=operaciones, mandar=enviar, leer_pos=posiciones):
    """Avisa lo nuevo. En la primera lectura de un trader solo memoriza, para no mandar todo lo viejo."""
    lista = leer(pid)
    if pid not in vistas:
        vistas[pid] = {clave(pid, o): float(o["executedQty"]) for o in lista}
        print(f"{trader}: listo, {len(lista)} operaciones anteriores memorizadas")
        return
    nuevas, marcas = [], {}
    for o in lista:
        k, qty = clave(pid, o), float(o["executedQty"])
        antes = vistas[pid].get(k, 0)
        if qty <= antes:
            continue
        nuevas.append((o, qty - antes))
        lado, cierre = datos(o)
        marcas.setdefault((o["symbol"], lado, cierre), {})[k] = qty
    if not nuevas:
        return
    for texto, grupos in armar(pid, trader, agrupar(nuevas), leer_pos):
        if not mandar(texto):                              # si no sale, se reintenta en la próxima vuelta
            break
        for g in grupos:
            vistas[pid].update(marcas[(g["symbol"], g["lado"], g["cierre"])])
            registrar(vistas, pid, g)
        print(f"Aviso enviado: {trader} ({len(grupos)} movimientos)")
        time.sleep(1)


def registrar(vistas, pid, g):
    """Anota lo avisado, para el resumen del día y para detectar coincidencias."""
    d = vistas.setdefault("_dia", {}).setdefault(pid, dict(ap=0, ci=0, pnl=0.0, monedas=[]))
    d["ci" if g["cierre"] else "ap"] += g["n"]
    if g["cierre"]:
        d["pnl"] += g["pnl"]
    if g["moneda"] not in d["monedas"]:
        d["monedas"].append(g["moneda"])
    if g["moneda"] in NO_CRIPTO:
        return
    moneda = vistas.setdefault("_abiertas", {}).setdefault(g["moneda"], {})
    quien = f"{pid}|{g['lado']}"
    if not g["cierre"]:
        moneda[quien] = g["t"]
    elif g.get("estado") == "All Closed":
        moneda.pop(quien, None)


def apodo(pid, nombres):
    alias, puesto, _ = FICHAS.get(pid, ("", None, ""))
    return f"{alias} (#{puesto})" if puesto else html.escape(nombres.get(pid, pid))


def coincidencias(vistas, nombres, mandar, ahora):
    abiertas, avisadas = vistas.get("_abiertas", {}), vistas.setdefault("_coinc", {})
    for moneda in list(abiertas):
        quienes = {k: t for k, t in abiertas[moneda].items() if ahora - t <= VENTANA}
        abiertas[moneda] = quienes
        ya = [k for k in avisadas.get(moneda, []) if k in quienes]
        avisadas[moneda] = ya
        traders = {k.split("|")[0] for k in quienes}
        if len(traders) < 2 or not set(quienes) - set(ya):
            continue
        lineas = [f"⚡ <b>COINCIDENCIA en {html.escape(moneda)}</b>"]
        lados = {k.split("|")[1] for k in quienes}
        lineas.append("Sentidos OPUESTOS ⚔️" if len(lados) > 1 else f"Todos en el mismo sentido: <b>{next(iter(lados))}</b>")
        for lado, icono in (("LONG", "🟢"), ("SHORT", "🔴")):
            gente = sorted((k for k in quienes if k.endswith("|" + lado)),
                           key=lambda k: FICHAS.get(k.split("|")[0], ("", 99, ""))[1])
            for k in gente:
                horas = (ahora - quienes[k]) / 3_600_000
                cuando = "hace menos de 1 h" if horas < 1 else f"hace {int(horas)} h"
                lineas.append(f"{icono} {lado}: {apodo(k.split('|')[0], nombres)} · abrió {cuando}")
        if mandar("\n".join(lineas)):
            avisadas[moneda] = list(quienes)


def resumen(vistas, nombres, mandar, ahora):
    """Una vez por día, en la primera revisión desde HORA_RESUMEN."""
    fecha = dt.datetime.fromtimestamp(ahora / 1000)
    hoy = fecha.strftime("%Y-%m-%d")
    if fecha.hour < HORA_RESUMEN or vistas.get("_resumen") == hoy:
        return
    dia, lineas, quietos = vistas.get("_dia", {}), [f"📊 <b>RESUMEN DEL DÍA {fecha:%d-%m}</b>"], []
    for pid in sorted(TRADERS, key=lambda p: FICHAS.get(p, ("", 99, ""))[1]):
        d = dia.get(pid)
        if not d:
            quietos.append(apodo(pid, nombres))
            continue
        texto = f"\n<b>{apodo(pid, nombres)}</b>\nÓrdenes: {d['ap']} de apertura, {d['ci']} de cierre"
        if d["ci"]:
            signo = "+" if d["pnl"] > 0 else ""
            texto += f"\nPnL realizado: <b>{signo}{num(d['pnl'], 2)} USDT</b> {'📈' if d['pnl'] > 0 else '📉'}"
        texto += "\nOperó: " + html.escape(", ".join(d["monedas"][:6])) + ("…" if len(d["monedas"]) > 6 else "")
        lineas.append(texto)
    if quietos:
        lineas.append("\nSin movimientos: " + ", ".join(quietos))
    lineas.append("\n<i>El PnL es de la cuenta de cada trader, no una ganancia tuya.</i>")
    if mandar("\n".join(lineas)):
        vistas["_resumen"], vistas["_dia"] = hoy, {}


def extras(vistas, nombres, mandar=None, ahora=None):
    mandar, ahora = mandar or enviar, ahora or int(time.time() * 1000)
    try:
        coincidencias(vistas, nombres, mandar, ahora)
        resumen(vistas, nombres, mandar, ahora)
    except Exception as e:                                 # un error acá no debe perder lo ya avisado
        print(f"No pude armar coincidencias o resumen ({type(e).__name__}: {str(e)[:120]})")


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
                print("Mensaje de prueba enviado:", enviar("PRUEBA (operación ya pasada)\n" + armar(pid, nombres[pid],
                      agrupar([(lista[-1], float(lista[-1]["executedQty"]))]))[0][0]))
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
