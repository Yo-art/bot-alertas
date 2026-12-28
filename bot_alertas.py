#!/usr/bin/env python3
"""
Avisos por Telegram de lo que abren y cierran traders de Copy Trading de Binance. SOLO AVISA: no opera.

    python bot_alertas.py --probar   # muestra lo último de cada trader y manda un mensaje de prueba
    python bot_alertas.py            # queda vigilando

Usa TELEGRAM_TOKEN y TELEGRAM_CHAT_ID del .env. No usa claves de Binance.
Lee la misma consulta pública que usa la página web (no es una API oficial: Binance puede cambiarla).
"""
import datetime as dt
import html
import json
import os
import sys
import time

import requests

TRADERS = ["4751838302089254401", "5170016259600335617",
           "5237550357789132545"]      # el número final del link de cada trader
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


def mensaje(trader, o):
    qty, precio, pnl = float(o["executedQty"]), float(o["avgPrice"]), float(o.get("totalPnl") or 0)
    compra, lado = o["side"] == "BUY", o.get("positionSide")
    if lado in ("LONG", "SHORT"):
        cierre = compra == (lado == "SHORT")
    else:                                                  # modo One-way: un cierre trae PnL
        cierre = pnl != 0
        lado = ("SHORT" if compra else "LONG") if cierre else ("LONG" if compra else "SHORT")
    moneda = o.get("baseAsset") or o["symbol"].replace("USDT", "")
    cotiza = o.get("quoteAsset") or "USDT"
    fecha = dt.datetime.fromtimestamp((o.get("orderUpdateTime") or o["orderTime"]) / 1000).strftime("%d-%m %H:%M:%S")
    cant = f"{qty:,.8f}".rstrip("0").rstrip(".")
    px = f"{precio:,.8f}".rstrip("0").rstrip(".")
    icono = "✅ Cierre" if cierre else ("🟢 Apertura" if lado == "LONG" else "🔴 Apertura")
    texto = (f"<b>{icono} {lado}</b> · {html.escape(trader)}\n{fecha}\n\n"
             f"{'Cierra' if cierre else 'Abre'} posición {lado} de <b>{o['symbol']}</b>\n"
             f"Precio: {px} {cotiza}\nCantidad: {cant} {moneda}\nValor total: {qty * precio:,.2f} {cotiza}")
    if cierre:
        texto += f"\nPnL realizado: <b>{pnl:,.5f} {cotiza}</b> {'📈' if pnl > 0 else '📉'}"
    return texto


def enviar(texto):
    try:
        r = requests.post(f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}/sendMessage", timeout=20,
                          json=dict(chat_id=os.environ["TELEGRAM_CHAT_ID"], text=texto, parse_mode="HTML"))
        return bool(r.json().get("ok"))
    except Exception as e:                                 # no se imprime el error: trae el token en el link
        print(f"Telegram no respondió ({type(e).__name__})")
        return False


def revisar(pid, trader, vistas, leer=operaciones, mandar=enviar):
    """Avisa lo nuevo. En la primera lectura de un trader solo memoriza, para no mandar todo lo viejo."""
    lista = leer(pid)
    if pid not in vistas:
        vistas[pid] = {clave(pid, o): float(o["executedQty"]) for o in lista}
        print(f"{trader}: listo, {len(lista)} operaciones anteriores memorizadas")
        return
    for o in lista:
        k, qty = clave(pid, o), float(o["executedQty"])
        antes = vistas[pid].get(k)
        if qty <= 0 or (antes is not None and qty <= antes):
            continue
        extra = "" if antes is None else "<i>Se actualizó la cantidad de una orden ya avisada</i>\n"
        if mandar(extra + mensaje(trader, o)):             # si no sale, se reintenta en la próxima vuelta
            vistas[pid][k] = qty
            print(f"Aviso enviado: {trader} {o['symbol']} {o['side']}")
            time.sleep(1)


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
                print("Mensaje de prueba enviado:", enviar("PRUEBA (operación ya pasada)\n" + mensaje(nombres[pid], lista[-1])))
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
        guardar(vistas)
        time.sleep(CADA)


if __name__ == "__main__":
    main()
