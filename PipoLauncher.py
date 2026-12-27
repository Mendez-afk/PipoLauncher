import tkinter as tk
from tkinter import ttk, filedialog
import subprocess
import re
import os
import sys
import json
import zipfile
import platform
import hashlib
import ctypes
import threading
import time
import traceback
import shutil
import urllib.request
import urllib.error
import ssl
import urllib.parse
import io
import base64
import shlex
import socket
import struct
import atexit
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from PIL import Image, ImageTk

# ---------------------------------------------------------------------------
# RECURSOS (icono / fondo) -> funcionan en VS Code y dentro del .exe
# ---------------------------------------------------------------------------
def ruta_recurso(relativa):
    if getattr(sys, "frozen", False):  # ejecutando como .exe
        bases = [getattr(sys, "_MEIPASS", ""), os.path.dirname(sys.executable)]
    else:                              # ejecutando como .py (no depende del cwd)
        bases = [os.path.dirname(os.path.abspath(__file__))]
    for base in bases:
        ruta = os.path.join(base, relativa)
        if os.path.exists(ruta):
            return ruta
    return os.path.join(bases[0], relativa)

# ---------------------------------------------------------------------------
# RUTAS
# ---------------------------------------------------------------------------
carpeta_minecraft = os.path.join(os.getenv("APPDATA") or os.path.expanduser("~"), ".minecraft")
carpeta_local = os.getenv("LOCALAPPDATA") or ""
carpeta_versiones = os.path.join(carpeta_minecraft, "versions")
carpeta_libs = os.path.join(carpeta_minecraft, "libraries")
carpeta_assets = os.path.join(carpeta_minecraft, "assets")

carpeta_pipolauncher = os.path.join(carpeta_minecraft, "Pipolauncher")
ruta_config = os.path.join(carpeta_pipolauncher, "config.json")
ruta_args_viejo = os.path.join(carpeta_pipolauncher, "args.txt")   # solo para migrar datos
ruta_args = os.path.join(carpeta_pipolauncher, "launch_args.txt")  # solo si el comando es larguísimo
carpeta_logs = os.path.join(carpeta_pipolauncher, "logs")

# ----- registro de errores que antes se ignoraban -----
_anotados = {}

def anotar_error(contexto, e=None):
    """Deja constancia en logs\\launcher.log de un error que el launcher decide ignorar (no corta nada). Nunca falla;
    un mismo error repetido se anota hasta 3 veces por sesión para no llenar el archivo."""
    try:
        if isinstance(e, FileNotFoundError):   # que falte un archivo opcional es normal, no un fallo
            return
        tipo = type(e).__name__ if e is not None and not isinstance(e, str) else "-"   # un texto suelto es solo una nota
        clave = (contexto, tipo, str(e)[:120])
        n = _anotados.get(clave, 0) + 1
        _anotados[clave] = n
        if n > 3:
            return
        os.makedirs(carpeta_logs, exist_ok=True)
        ruta = os.path.join(carpeta_logs, "launcher.log")
        try:
            if os.path.getsize(ruta) > 1_000_000:
                os.replace(ruta, ruta + ".1")
        except OSError:
            pass
        tb = ""
        if e is not None and e.__traceback__ is not None:
            tb = " | " + " <- ".join(f"{os.path.basename(f.filename)}:{f.lineno}"
                                     for f in reversed(traceback.extract_tb(e.__traceback__)[-3:]))
        with open(ruta, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {contexto}: {tipo}: {str(e)[:300]}{tb}"
                    f"{' (se anotan 3 como máximo)' if n == 3 else ''}\n")
    except Exception:
        pass

ruta_latest = os.path.join(carpeta_logs, "latest.log")
ruta_manifiesto = os.path.join(carpeta_pipolauncher, "version_manifest.json")  # copia local para uso sin internet
ruta_profiles = os.path.join(carpeta_minecraft, "launcher_profiles.json")      # lo exigen Forge, Fabric, NeoForge...
carpeta_java_local = os.path.join(carpeta_pipolauncher, "java")                # Java para la PC (instaladores de mods)
carpeta_perfiles = os.path.join(carpeta_pipolauncher, "profiles")              # un perfil (carpeta de juego) por versión
ruta_loaders = os.path.join(carpeta_pipolauncher, "loaders_cache.json")        # copia local de las versiones de Forge/Fabric

# Memoria que se deja libre para Windows: lo mayor entre RESERVA_MIN_GB y RESERVA_PORC del total.
# Ej: 8 GB -> máx 6 | 16 GB -> máx 12 | 32 GB -> máx 24 | 4 GB -> máx 2
RESERVA_MIN_GB = 2
RESERVA_PORC = 0.25

# Enlace que se abre (en el navegador por defecto) al tocar el logo y el título de la ventana principal
URL_CANAL = "https://www.youtube.com/@UncleJuan67"
# Repositorio de GitHub con la INFORMACIÓN del launcher (botón ⓘ de la ventana principal)
URL_INFO = "https://github.com/Mendez-afk/PipoLauncher"

# Servidores de Mojang y ajustes del instalador
URL_MANIFIESTO = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
URL_JAVA = "https://launchermeta.mojang.com/v1/products/java-runtime/2ec0cc96c44e5a76b9c8b7c39df7210883d12871/all.json"
URL_ASSETS = "https://resources.download.minecraft.net/"
URL_ADOPTIUM = "https://api.adoptium.net/v3"   # Eclipse Temurin: Java para instalar en la PC si no hay ninguno
# Cargadores de mods (se listan al activar «Mods» en el diálogo de perfil)
URL_FORGE_MAVEN = "https://maven.minecraftforge.net/net/minecraftforge/forge"   # maven-metadata.xml + instaladores
URL_FABRIC_META = "https://meta.fabricmc.net/v2"
# Servidor de modpacks (Cloudflare Worker): pegá acá la dirección que te da Cloudflare, sin la barra final.
# Vacío = los modpacks por código quedan desactivados.
URL_MODPACK_API = "https://pipo-modpacks.thmc41.workers.dev"
DISCORD_APP_ID = "1586564302230266020"   # aplicación de Discord (discord.com/developers) de PipoLauncher
DISCORD_IMAGEN_JUEGO = "minecraft"        # bloque de pasto: icono chico, solo mientras el juego está abierto
DISCORD_IMAGEN = "head"                  # clave de la imagen subida en Rich Presence > Art Assets
URL_MODRINTH = "https://api.modrinth.com/v2"
HOSTS_MODS = ("cdn.modrinth.com",)   # los mods de un modpack solo se descargan desde acá

# Actualizaciones del propio launcher (GitHub Releases).
# IMPORTANTE: subí VERSION en cada release, antes de compilar el .exe, y que coincida con el tag de la release
# (ej. VERSION = "1.1.0"  ->  tag "v1.1.0"). Si no coinciden, el launcher se ofrecería actualizar a sí mismo en bucle.
VERSION = "0.1.1.8"
GITHUB_REPO = "Mendez-afk/PipoLauncher"
ASSET_EXE = "PipoLauncher.exe"   # nombre del .exe que se sube como archivo de la release
# Se lee la LISTA de releases (no /releases/latest, que ignora las pre-releases) y se toma la de versión más alta
URL_RELEASES_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases?per_page=30"
URL_RELEASES_WEB = f"https://github.com/{GITHUB_REPO}/releases/latest"
PLATAFORMA_JAVA = "windows-x64"   # carpeta que usa Mojang para los runtimes de Java en Windows 64 bits
HILOS_DESCARGA = 16               # descargas simultáneas
# Java que usa cada runtime oficial (para mostrar un nombre claro en la pantalla de carga)
JAVA_MAYOR = {"jre-legacy": 8, "java-runtime-alpha": 16, "java-runtime-beta": 17,
              "java-runtime-gamma": 17, "java-runtime-gamma-snapshot": 17,
              "java-runtime-delta": 21, "java-runtime-epsilon": 25}
# Java que se instala en la preparación inicial. Poné () para que se baje únicamente cuando
# una versión lo necesite (la descarga por versión siempre se encarga de su propio Java).
JAVA_PRECARGADOS = tuple(JAVA_MAYOR)

# Lista de versiones: solo las releases normales del manifiesto de Mojang (sin snapshots, betas ni alphas).
# Las que no están instaladas se muestran con este prefijo.
PREFIJO_NO_INSTALADA = "[+] "

# ---------------------------------------------------------------------------
# CONFIGURACIÓN (usuario, RAM, última versión elegida, logs)
# ---------------------------------------------------------------------------
def cargar_config():
    cfg = {"usuario": "Invitado", "ram": 4, "version": "", "logs": True, "instalado": False, "java_local": False,
           "perfiles": True, "perfil": "", "perfiles_migrado": False, "discord": True}
    if os.path.exists(ruta_config):
        try:
            with open(ruta_config, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as _err:
            anotar_error("cargar_config", _err)
            pass
    elif os.path.exists(ruta_args_viejo):  # migración desde el args.txt anterior
        try:
            with open(ruta_args_viejo, "r", encoding="utf-8") as f:
                txt = f.read()
            for clave, patron in (("usuario", r"--username (\S+)"),
                                  ("ram", r"-Xmx(\d+)G")):
                m = re.search(patron, txt)
                if m:
                    cfg[clave] = m.group(1)
        except Exception as _err:
            anotar_error("cargar_config", _err)
            pass
    cfg.pop("uuid", None)  # el UUID ya no se guarda: se calcula del nick en cada lanzamiento
    try:
        cfg["ram"] = int(cfg["ram"])
    except (TypeError, ValueError):
        cfg["ram"] = 4
    cfg["logs"] = bool(cfg.get("logs", True))
    cfg["discord"] = bool(cfg.get("discord", True))
    cfg["instalado"] = bool(cfg.get("instalado", False))
    cfg["java_local"] = bool(cfg.get("java_local", False))
    cfg["perfiles"] = bool(cfg.get("perfiles", True))
    cfg["perfil"] = str(cfg.get("perfil") or "")
    cfg["perfiles_migrado"] = bool(cfg.get("perfiles_migrado", False))
    return cfg

def guardar_config(cfg):
    os.makedirs(carpeta_pipolauncher, exist_ok=True)
    with open(ruta_config, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)

# ---------------------------------------------------------------------------
# CUENTA MICROSOFT (Minecraft Java "premium")
# Inicio de sesión por código de dispositivo: el launcher muestra un código, el jugador lo escribe en
# microsoft.com/link y Microsoft entrega un token. Con él se encadena: Xbox Live -> XSTS -> Minecraft.
# No hay contraseñas ni secretos en el launcher (app pública). Solo se guarda el token de renovación, cifrado con
# la cuenta de Windows (DPAPI); el token de Minecraft (24 h) se pide de nuevo en cada lanzamiento. Nunca se imprime.
# ---------------------------------------------------------------------------
MS_CLIENT_ID = "2317a231-d53a-4864-bd89-7ffd916447f8"
MS_BASE = "https://login.microsoftonline.com/consumers/oauth2/v2.0"
MS_SCOPE = "XboxLive.signin offline_access"
ruta_cuentas = os.path.join(carpeta_pipolauncher, "accounts.json")
_UA = {"User-Agent": f"PipoLauncher/{VERSION}", "Accept": "application/json"}

# ---------------------------------------------------------------------------
# RED: todas las consultas y descargas pasan por acá (certificados, User-Agent, reintentos, errores legibles)
# ---------------------------------------------------------------------------
UA_LAUNCHER = f"PipoLauncher/{VERSION}"
UA_MODRINTH = f"PipoLauncher/{VERSION} ({URL_INFO})"   # Modrinth pide identificar la aplicación y dónde contactarla

def _error_certificado(e):
    return isinstance(getattr(e, "reason", e), ssl.SSLCertVerificationError) or isinstance(e, ssl.SSLCertVerificationError)

def abrir_seguro(req, timeout, sin_verificar_ok=False):
    """urlopen que tolera PCs de Windows a las que les falta un certificado raíz (error CERTIFICATE_VERIFY_FAILED, que
    pasa con algunos sitios como cdn.modrinth.com). Orden: 1) certificados de Windows; 2) los de certifi (si está
    incluido en el .exe); 3) solo si 'sin_verificar_ok' (descargas de mods, cuyo contenido se verifica por SHA1 contra
    la lista del modpack y cuyo sitio está en la lista permitida), sin verificar el certificado."""
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except (urllib.error.URLError, ssl.SSLError) as e:
        if not _error_certificado(e):
            raise
        primero = e
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
        return urllib.request.urlopen(req, timeout=timeout, context=ctx)
    except (urllib.error.URLError, ssl.SSLError) as e:
        if not _error_certificado(e):
            raise
    except ImportError as _err:
        anotar_error("abrir_seguro", _err)
        pass
    if sin_verificar_ok:
        return urllib.request.urlopen(req, timeout=timeout, context=ssl._create_unverified_context())
    raise primero

def http_get(url, timeout=20, intentos=1, cancelar=None, tope=None, accept="*/*", log=None):
    """GET que devuelve los bytes de la respuesta. Reintenta 'intentos' veces; si falla, lanza el último error
    (URLError / OSError). 'cancelar' es una función que dice si hay que abandonar (lanza Cancelado)."""
    ultimo = None
    for i in range(intentos):
        if cancelar and cancelar():
            raise Cancelado()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA_LAUNCHER, "Accept": accept})
            with abrir_seguro(req, timeout) as r:
                return r.read(tope) if tope else r.read()
        except (urllib.error.URLError, OSError, ValueError) as e:
            ultimo = e
            if log:
                log(f"Fallo al leer {url}: {e} (intento {i + 1})")
            if i < intentos - 1:
                time.sleep(1)
    raise ultimo

def explicar_error(e):
    """Traduce un error técnico (red, certificados, HTTP, archivos, disco) a una frase que el jugador entienda.
    Lo que no se reconoce se devuelve tal cual (acortado)."""
    t = str(getattr(e, "reason", None) or e)
    bajo = t.lower()
    m = re.search(r"http error (\d{3})", bajo)
    codigo = int(m.group(1)) if m else (getattr(e, "code", None) if isinstance(getattr(e, "code", None), int) else getattr(e, "http", None))
    if _error_certificado(e) or "certificate verify failed" in bajo or "certificate_verify_failed" in bajo:
        return ("Tu PC no reconoce el certificado de seguridad del sitio (pasa con algunos Windows sin actualizar). "
                "Probá ejecutar Windows Update y reintentá.")
    if codigo in (401, 403):
        return f"El sitio rechazó la descarga (error {codigo}). Puede ser un bloqueo temporal de tu red o de un antivirus."
    if codigo in (404, 410):
        return f"El archivo ya no está disponible en el servidor (error {codigo})."
    if codigo == 429:
        return "Hay demasiadas solicitudes seguidas (error 429). Esperá unos minutos y reintentá."
    if isinstance(codigo, int) and codigo >= 500:
        return f"El servidor tiene problemas en este momento (error {codigo}). Probá de nuevo más tarde."
    if "sha1 no coincide" in bajo or "sha256 no coincide" in bajo:
        return "El archivo llegó dañado o distinto del esperado. Se vuelve a intentar la próxima vez."
    if any(x in bajo for x in ("permission denied", "access is denied", "winerror 5]", "winerror 32]", "another process",
                               "acceso denegado")):
        return ("Windows o un antivirus bloqueó el archivo. Cerrá Minecraft y probá de nuevo; si sigue, agregá una "
                "excepción para PipoLauncher en el antivirus.")
    if any(x in bajo for x in ("no space left", "errno 28", "winerror 112", "disk full")):
        return "No hay espacio libre en el disco."
    if any(x in bajo for x in ("timed out", "timeout")):
        return "La conexión tardó demasiado en responder. Revisá tu internet y reintentá."
    if any(x in bajo for x in ("getaddrinfo", "name or service not known", "nodename nor servname", "name resolution",
                               "network is unreachable", "no route to host", "connection refused", "connection reset",
                               "connection aborted", "remote end closed", "winerror 10060", "winerror 10061")):
        return "No se pudo conectar con el sitio. Revisá tu internet (o si un firewall o antivirus bloquea al launcher)."
    return t[:160]


_XSTS_ERRORES = {
    2148916233: "Esa cuenta Microsoft no tiene perfil de Xbox (crealo en xbox.com e intentá de nuevo).",
    2148916235: "Xbox Live no está disponible en el país de esa cuenta.",
    2148916236: "La cuenta necesita verificación de adulto en Xbox.",
    2148916237: "La cuenta necesita verificación de adulto en Xbox.",
    2148916238: "Es una cuenta de menor: debe agregarse a una familia de Microsoft.",
}

class ErrorMicrosoft(Exception):
    """Error del inicio de sesión con un mensaje listo para mostrar. 'renovar' = hay que volver a iniciar sesión."""
    def __init__(self, mensaje, renovar=False):
        super().__init__(mensaje)
        self.renovar = renovar

def _http_json(url, datos=None, como_json=False, token=None, timeout=30):
    """(estado HTTP, dict). No lanza por errores HTTP; los de red se convierten en ErrorMicrosoft."""
    cab = dict(_UA)
    cuerpo = None
    if datos is not None:
        if como_json:
            cuerpo, cab["Content-Type"] = json.dumps(datos).encode(), "application/json"
        else:
            cuerpo = urllib.parse.urlencode(datos).encode()
            cab["Content-Type"] = "application/x-www-form-urlencoded"
    if token:
        cab["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, cuerpo, cab)
    ultimo = None
    for i in range(3):
        try:
            with abrir_seguro(req, timeout) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except ValueError:
                return e.code, {}
        except (OSError, ValueError) as e:
            ultimo = e
            if i < 2:
                time.sleep(2)
    host = urllib.parse.urlsplit(url).hostname
    raise ErrorMicrosoft(f"No se pudo conectar con {host}. {explicar_error(ultimo)}")

def ms_pedir_codigo():
    est, d = _http_json(MS_BASE + "/devicecode", {"client_id": MS_CLIENT_ID, "scope": MS_SCOPE})
    if est != 200 or "user_code" not in d:
        raise ErrorMicrosoft(f"Microsoft rechazó la solicitud: {d.get('error_description') or d.get('error') or est}")
    return d

def ms_esperar_token(d, cancelado):
    """Espera a que el jugador ingrese el código. 'cancelado' es un threading.Event. Devuelve la respuesta de tokens."""
    limite = time.time() + int(d.get("expires_in", 900))
    espera = max(2, int(d.get("interval", 5)))
    while time.time() < limite:
        if cancelado.wait(espera):
            raise ErrorMicrosoft("Inicio de sesión cancelado.")
        est, t = _http_json(MS_BASE + "/token", {"grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                                                 "client_id": MS_CLIENT_ID, "device_code": d["device_code"]})
        if est == 200 and "access_token" in t:
            return t
        err = t.get("error")
        if err == "slow_down":
            espera += 5
        elif err != "authorization_pending":
            raise ErrorMicrosoft("No se pudo iniciar sesión: " + str(t.get("error_description") or err))
    raise ErrorMicrosoft("Se acabó el tiempo sin que se ingresara el código. Probá de nuevo.")

def ms_renovar(refresh):
    est, t = _http_json(MS_BASE + "/token", {"grant_type": "refresh_token", "client_id": MS_CLIENT_ID,
                                             "refresh_token": refresh, "scope": MS_SCOPE})
    if est != 200 or "access_token" not in t:
        raise ErrorMicrosoft("La sesión de Microsoft venció. Iniciá sesión de nuevo.", renovar=True)
    return t

def ms_cadena_minecraft(token_ms):
    """Token de Microsoft -> Xbox Live -> XSTS -> Minecraft. Devuelve {'token', 'expira', 'uuid', 'nombre', 'skin'}."""
    est, x = _http_json("https://user.auth.xboxlive.com/user/authenticate", {
        "Properties": {"AuthMethod": "RPS", "SiteName": "user.auth.xboxlive.com", "RpsTicket": "d=" + token_ms},
        "RelyingParty": "http://auth.xboxlive.com", "TokenType": "JWT"}, como_json=True)
    if est != 200 or "Token" not in x:
        raise ErrorMicrosoft(f"Falló la autenticación con Xbox Live (HTTP {est}).")
    est, xs = _http_json("https://xsts.auth.xboxlive.com/xsts/authorize", {
        "Properties": {"SandboxId": "RETAIL", "UserTokens": [x["Token"]]},
        "RelyingParty": "rp://api.minecraftservices.com/", "TokenType": "JWT"}, como_json=True)
    if est != 200 or "Token" not in xs:
        raise ErrorMicrosoft(_XSTS_ERRORES.get(xs.get("XErr"), f"Xbox rechazó la cuenta (HTTP {est}, XErr {xs.get('XErr')})."))
    uhs = xs["DisplayClaims"]["xui"][0]["uhs"]
    est, m = _http_json("https://api.minecraftservices.com/authentication/login_with_xbox",
                        {"identityToken": f"XBL3.0 x={uhs};{xs['Token']}"}, como_json=True)
    if est == 403:
        raise ErrorMicrosoft("Minecraft rechazó la aplicación del launcher (HTTP 403).")
    if est != 200 or "access_token" not in m:
        raise ErrorMicrosoft(f"Minecraft rechazó el inicio de sesión (HTTP {est}).")
    est, pf = _http_json("https://api.minecraftservices.com/minecraft/profile", token=m["access_token"])
    if est == 404:
        raise ErrorMicrosoft("Esta cuenta Microsoft no tiene Minecraft Java Edition, así que Mojang no le entrega nombre, UUID ni token para jugar. Podés seguir jugando sin cuenta (modo offline).")
    if est != 200 or "id" not in pf:
        raise ErrorMicrosoft(f"No se pudo leer el perfil de Minecraft (HTTP {est}).")
    uid = pf["id"]
    uid = f"{uid[0:8]}-{uid[8:12]}-{uid[12:16]}-{uid[16:20]}-{uid[20:]}" if "-" not in uid else uid
    skin = next((k.get("url") for k in pf.get("skins", []) if k.get("state") == "ACTIVE"), None)
    gamertag, foto = xbox_perfil(x["Token"])
    return {"token": m["access_token"], "expira": time.time() + int(m.get("expires_in", 86400)),
            "uuid": uid, "nombre": pf.get("name") or "Jugador", "skin": skin, "gamertag": gamertag, "foto": foto}

def xbox_perfil(token_xbl):
    """(gamertag, URL de la foto) de Xbox Live. Es solo cosmético: si algo falla devuelve (None, None) y se usa el
    nombre y la skin de Minecraft."""
    try:
        est, xs = _http_json("https://xsts.auth.xboxlive.com/xsts/authorize", {
            "Properties": {"SandboxId": "RETAIL", "UserTokens": [token_xbl]},
            "RelyingParty": "http://xboxlive.com", "TokenType": "JWT"}, como_json=True)
        if est != 200 or "Token" not in xs:
            return None, None
        uhs = xs["DisplayClaims"]["xui"][0]["uhs"]
        req = urllib.request.Request(
            "https://profile.xboxlive.com/users/me/profile/settings?settings=Gamertag,GameDisplayPicRaw",
            headers={**_UA, "Authorization": f"XBL3.0 x={uhs};{xs['Token']}", "x-xbl-contract-version": "2"})
        with abrir_seguro(req, 20) as r:
            ajustes = json.loads(r.read() or b"{}")["profileUsers"][0]["settings"]
        val = {a.get("id"): a.get("value") for a in ajustes}
        return (val.get("Gamertag") or None), (val.get("GameDisplayPicRaw") or None)
    except Exception as _err:
        anotar_error("xbox_perfil", _err)
        return None, None

# ----- almacenamiento cifrado (DPAPI: solo esta cuenta de Windows puede descifrarlo) -----
def _dpapi(datos, cifrar):
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.c_void_p)]
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    f = crypt32.CryptProtectData if cifrar else crypt32.CryptUnprotectData
    f.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob), ctypes.c_void_p,
                  ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    f.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buf = ctypes.create_string_buffer(datos, len(datos))
    entrada = _Blob(len(datos), ctypes.cast(buf, ctypes.c_void_p))
    salida = _Blob()
    if not f(ctypes.byref(entrada), None, None, None, None, 0, ctypes.byref(salida)):
        raise OSError("DPAPI falló")
    try:
        return ctypes.string_at(salida.pbData, salida.cbData)
    finally:
        kernel32.LocalFree(salida.pbData)

def proteger(texto):
    """Cifra un texto para guardarlo en disco (base64). Fuera de Windows (solo pruebas) queda sin cifrar."""
    crudo = texto.encode("utf-8")
    return base64.b64encode(_dpapi(crudo, True) if os.name == "nt" else crudo).decode("ascii")

def desproteger(b64):
    crudo = base64.b64decode(b64)
    return (_dpapi(crudo, False) if os.name == "nt" else crudo).decode("utf-8")

def leer_cuenta():
    """Cuenta guardada (dict con nombre, uuid, skin y 'refresh' descifrado) o None."""
    d = leer_json_dict(ruta_cuentas)
    c = (d or {}).get("cuenta")
    if not isinstance(c, dict) or not c.get("refresh") or not c.get("uuid"):
        return None
    try:
        return {"nombre": c.get("nombre") or "Jugador", "uuid": c["uuid"], "skin": c.get("skin"),
                "gamertag": c.get("gamertag"), "foto": c.get("foto"), "refresh": desproteger(c["refresh"])}
    except Exception as _err:
        anotar_error("leer_cuenta", _err)
        return None  # archivo de otra PC/usuario o dañado: toca iniciar sesión de nuevo

def guardar_cuenta(nombre, uuid_, skin, refresh, gamertag=None, foto=None):
    os.makedirs(carpeta_pipolauncher, exist_ok=True)
    guardar_json_atomico(ruta_cuentas, {"schema": 1, "cuenta": {
        "nombre": nombre, "uuid": uuid_, "skin": skin, "gamertag": gamertag, "foto": foto,
        "refresh": proteger(refresh)}})

def borrar_cuenta():
    for ruta in (ruta_cuentas,):
        try:
            os.remove(ruta)
        except OSError as _err:
            anotar_error("borrar_cuenta", _err)
            pass
    try:
        for f in os.listdir(carpeta_pipolauncher):
            if f.startswith("cara_") and f.endswith(".png"):
                os.remove(os.path.join(carpeta_pipolauncher, f))
    except OSError as _err:
        anotar_error("borrar_cuenta", _err)
        pass

def completar_sesion(tokens_ms):
    """Tokens de Microsoft -> sesión de Minecraft, y guarda la cuenta (con el refresh token nuevo, que rota)."""
    ses = ms_cadena_minecraft(tokens_ms["access_token"])
    guardar_cuenta(ses["nombre"], ses["uuid"], ses["skin"], tokens_ms.get("refresh_token") or "",
                   ses.get("gamertag"), ses.get("foto"))
    return ses

def sesion_guardada():
    """Sesión de Minecraft vigente para la cuenta guardada (renueva los tokens). ErrorMicrosoft si no se puede."""
    c = leer_cuenta()
    if not c:
        raise ErrorMicrosoft("No hay una cuenta guardada. Iniciá sesión.", renovar=True)
    return completar_sesion(ms_renovar(c["refresh"]))

def datos_cuenta(ses):
    """Lo que la interfaz necesita de una sesión (sin tokens)."""
    return {"nombre": ses["nombre"], "uuid": ses["uuid"], "skin": ses.get("skin"),
            "gamertag": ses.get("gamertag"), "foto": ses.get("foto")}

def nombre_visible(c):
    """Lo que se muestra: el gamertag de Xbox (o, si no se pudo leer, el nombre de Minecraft)."""
    return c.get("gamertag") or c["nombre"]

def ruta_cara(c):
    """Archivo de caché de la foto; cambia si cambia la foto o la skin, así se renueva sola."""
    fuente = c.get("foto") or c.get("skin") or ""
    h = hashlib.md5(fuente.encode("utf-8")).hexdigest()[:8]
    return os.path.join(carpeta_pipolauncher, f"cara_{re.sub('[^0-9a-fA-F]', '', c['uuid'])}_{h}.png")

def _bajar_imagen(url, tope=3_000_000):
    return Image.open(io.BytesIO(http_get(url, 15, tope=tope))).convert("RGBA")

def descargar_cara(c):
    """Foto de la cuenta (64x64): la de Xbox y, si no hay o falla, la cara de la skin de Minecraft.
    Se guarda en caché. Devuelve la ruta o None."""
    destino = ruta_cara(c)
    if os.path.isfile(destino):
        return destino
    img = None
    foto = c.get("foto")
    if foto and foto.startswith("https://") and (urllib.parse.urlsplit(foto).hostname or "").endswith("xboxlive.com"):
        try:
            img = _bajar_imagen(foto + ("&" if "?" in foto else "?") + "format=png&w=128&h=128").resize((64, 64), Image.LANCZOS)
        except Exception:
            img = None
    skin_url = c.get("skin")
    if img is None and skin_url and skin_url.startswith("https://textures.minecraft.net/"):
        try:
            skin = _bajar_imagen(skin_url, 2_000_000)
            img = skin.crop((8, 8, 16, 16))
            if skin.height >= 16:
                img.alpha_composite(skin.crop((40, 8, 48, 16)))
            img = img.resize((64, 64), Image.NEAREST)
        except Exception:
            img = None
    if img is None:
        return None
    try:
        prefijo = os.path.basename(destino).rsplit("_", 1)[0] + "_"
        for f in os.listdir(carpeta_pipolauncher):  # fotos viejas de la misma cuenta
            if f.startswith(prefijo) and f.endswith(".png"):
                os.remove(os.path.join(carpeta_pipolauncher, f))
        img.save(destino)
        return destino
    except OSError as _err:
        anotar_error("descargar_cara", _err)
        return None

def ocultar_secretos(texto, *secretos):
    for sec in secretos:
        if sec and len(sec) > 8:
            texto = texto.replace(sec, "***")
    return texto

# ---------------------------------------------------------------------------
# PERFILES
# Un perfil = nombre + versión de Minecraft + parámetros de lanzamiento + su propia carpeta de juego:
#   .minecraft\Pipolauncher\profiles\<id>\game\          options.txt, servers.dat, mods\, config\, saves\ ...
#   .minecraft\Pipolauncher\profiles\<id>\profile.json   nombre, versión, parámetros y metadatos
# Así los mods, la configuración y los mundos de un perfil no se mezclan con los de otro (aunque usen la misma
# versión). Lo pesado y común sigue compartido en .minecraft: versions, libraries, assets, runtime y natives.
# ---------------------------------------------------------------------------
PERFIL_SCHEMA = 2
# Se copian de .minecraft al crear un perfil: datos personales que sirven en cualquier versión. Los mods y la
# config de mods NO se copian (son de un loader/versión concretos y podrían romper otra) y los mundos se preguntan.
IMPORTAR_AL_CREAR = ("options.txt", "optionsof.txt", "servers.dat", "resourcepacks")
LIMITE_IMPORTAR_MB = 300

def ahora_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")

def nombre_carpeta_perfil(texto):
    """Un nombre cualquiera como nombre de carpeta válido en Windows."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', "_", str(texto)).strip(" ._") or "perfil"

def ruta_perfil(pid):
    return os.path.join(carpeta_perfiles, pid)

def leer_json_dict(ruta):
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError) as _err:
        anotar_error("leer_json_dict", _err)
        return None

def guardar_json_atomico(ruta, datos):
    """Escribe a un temporal y lo mueve: un corte de luz a mitad no deja el JSON a medias."""
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(datos, f, indent=2, ensure_ascii=False)
    os.replace(tmp, ruta)

def tam_bytes(ruta, tope=None):
    """Tamaño de un archivo o carpeta; con 'tope' deja de contar al pasarlo (no recorre carpetas enormes)."""
    if os.path.isfile(ruta):
        return os.path.getsize(ruta)
    total = 0
    for base, _dirs, archivos in os.walk(ruta):
        for a in archivos:
            try:
                total += os.path.getsize(os.path.join(base, a))
            except OSError as _err:
                anotar_error("tam_bytes", _err)
                pass
            if tope and total > tope:
                return total
    return total

def copiar_seguro(origen, destino):
    """Copia un archivo o carpeta SIN tocar el original; si falla a medias, no deja restos."""
    try:
        if os.path.isdir(origen):
            shutil.copytree(origen, destino)
        else:
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            shutil.copy2(origen, destino)
        return True
    except (OSError, shutil.Error):
        if os.path.isdir(destino):
            shutil.rmtree(destino, ignore_errors=True)
        elif os.path.exists(destino):
            try:
                os.remove(destino)
            except OSError as _err:
                anotar_error("copiar_seguro", _err)
                pass
        return False

def importar_datos_existentes(juego):
    """Copia al perfil nuevo las opciones, servidores y resource packs que ya había en .minecraft.
    Devuelve (copiados, omitidos); lo que ya exista en el perfil no se pisa."""
    copiados, omitidos = [], []
    tope = LIMITE_IMPORTAR_MB * 1048576
    for nombre in IMPORTAR_AL_CREAR:
        origen, destino = os.path.join(carpeta_minecraft, nombre), os.path.join(juego, nombre)
        if not os.path.exists(origen) or os.path.exists(destino):
            continue
        if tam_bytes(origen, tope) > tope or not copiar_seguro(origen, destino):
            omitidos.append(nombre)
        else:
            copiados.append(nombre)
    return copiados, omitidos

def mundos_existentes():
    """(ruta, MB) de los mundos guardados en .minecraft\\saves, o None si no hay ninguno."""
    ruta = os.path.join(carpeta_minecraft, "saves")
    try:
        if not os.listdir(ruta):
            return None
    except OSError as _err:
        anotar_error("mundos_existentes", _err)
        return None
    return ruta, tam_bytes(ruta) / 1048576

def es_version_legacy(vid):
    """Versiones anteriores a 1.6 (índice de assets 'pre-1.6'): leen sus sonidos de <gameDir>\\resources, que el
    instalador deja en .minecraft. Para ellas no se separa la carpeta de juego."""
    try:
        data = cargar_version(vid)
        return ((data.get("assetIndex") or {}).get("id") or data.get("assets")) == "pre-1.6"
    except Exception as _err:
        anotar_error("es_version_legacy", _err)
        return False

def leer_perfil(pid):
    d = leer_json_dict(os.path.join(ruta_perfil(pid), "profile.json"))
    if d is None or not str(d.get("version") or "").strip():
        return None
    d["id"] = pid
    d["nombre"] = str(d.get("nombre") or d["version"]).strip() or d["version"]
    d["args"] = str(d.get("args") or "")
    # Cargador de mods que todavía hay que instalar (Forge/Fabric elegidos de la lista en línea); None si es vanilla
    d["loader"] = d["loader"] if isinstance(d.get("loader"), dict) else None
    return d

def listar_perfiles():
    """Perfiles existentes, ordenados por nombre."""
    try:
        carpetas = os.listdir(carpeta_perfiles)
    except OSError as _err:
        anotar_error("listar_perfiles", _err)
        return []
    res = [p for p in (leer_perfil(c) for c in carpetas) if p]
    res.sort(key=lambda p: (p["nombre"].lower(), p["id"]))
    return res

def guardar_perfil(datos):
    guardar_json_atomico(os.path.join(ruta_perfil(datos["id"]), "profile.json"), datos)

def crear_perfil(nombre, version, args="", loader=None):
    """Crea la carpeta y el profile.json de un perfil nuevo y lo devuelve. 'loader' = {'tipo','mc','version'} si la
    versión es de un cargador de mods que aún no está instalado (se instala al darle a «Descargar y jugar»)."""
    nombre = " ".join(str(nombre).split())
    if not nombre or not version:
        raise ValueError("Falta el nombre o la versión.")
    pid = f"{nombre_carpeta_perfil(nombre)[:40]}-{os.urandom(3).hex()}"
    os.makedirs(os.path.join(ruta_perfil(pid), "game"), exist_ok=True)
    datos = {"schema": PERFIL_SCHEMA, "nombre": nombre, "version": version, "args": args.strip(), "loader": loader,
             "creado": ahora_iso(), "ultimo_uso": None, "veces_jugado": 0, "importado": [], "omitidos": [],
             "mundos": None, "preparado": False}
    guardar_json_atomico(os.path.join(ruta_perfil(pid), "profile.json"), datos)
    datos["id"] = pid
    return datos

def eliminar_perfil(pid):
    """Borra la carpeta del perfil (con sus mods y mundos). Solo si está dentro de la carpeta de perfiles."""
    raiz = os.path.realpath(ruta_perfil(pid))
    base = os.path.realpath(carpeta_perfiles)
    if not pid or os.path.dirname(raiz) != base:
        raise ValueError("Ruta de perfil no válida.")
    shutil.rmtree(raiz)

def migrar_perfiles_antiguos(cfg):
    """Perfiles del sistema anterior (una carpeta por versión, sin nombre): se conservan tal cual como perfiles
    con el nombre de su versión. Si no hay ninguno y ya se había elegido una versión instalada, se crea uno con ella."""
    try:
        carpetas = os.listdir(carpeta_perfiles)
    except OSError:
        carpetas = []
    for c in carpetas:
        d = leer_json_dict(os.path.join(carpeta_perfiles, c, "profile.json"))
        if d is None or "nombre" in d or not d.get("version"):
            continue
        d.update({"schema": PERFIL_SCHEMA, "nombre": d["version"], "args": "", "preparado": True})
        try:
            guardar_json_atomico(os.path.join(carpeta_perfiles, c, "profile.json"), d)
        except OSError as _err:
            anotar_error("migrar_perfiles_antiguos", _err)
            pass
    if not cfg.get("perfiles_migrado"):
        cfg["perfiles_migrado"] = True
        v = cfg.get("version")
        if v and not listar_perfiles() and esta_instalada(v):
            try:
                p = crear_perfil(v, v)
                cfg["perfil"] = p["id"]
            except OSError as _err:
                anotar_error("migrar_perfiles_antiguos", _err)
                pass
        guardar_config(cfg)

def asegurar_perfil(pid):
    """Prepara un perfil: (datos, carpeta de juego, es_nuevo). Es idempotente. La primera vez copia a su carpeta las
    opciones/servidores/resource packs que ya había en .minecraft (sin tocar los originales)."""
    datos = leer_perfil(pid)
    if datos is None:
        raise OSError("El perfil no existe o está dañado.")
    juego = os.path.join(ruta_perfil(pid), "game")
    os.makedirs(juego, exist_ok=True)
    nuevo = not datos.get("preparado")
    if nuevo:
        datos["importado"], datos["omitidos"] = importar_datos_existentes(juego)
        datos["preparado"] = True
    for sub in ("mods", "resourcepacks", "saves"):  # carpetas que el jugador va a querer encontrar
        os.makedirs(os.path.join(juego, sub), exist_ok=True)
    if nuevo:
        guardar_perfil(datos)
    return datos, juego, nuevo

def actualizar_perfil(pid, **cambios):
    datos = leer_perfil(pid)
    if datos is not None:
        datos.update(cambios)
        guardar_perfil(datos)

def registrar_uso(pid):
    """Anota que el perfil se acaba de jugar (fecha y contador)."""
    datos = leer_perfil(pid)
    if datos is not None:
        actualizar_perfil(pid, ultimo_uso=ahora_iso(), veces_jugado=int(datos.get("veces_jugado") or 0) + 1)

# ----- parámetros de lanzamiento del perfil -----
_JVM_PREFIJOS = ("-X", "-D", "-javaagent", "-agentlib", "-agentpath", "-verbose", "-ea", "-da", "-esa", "-dsa",
                 "--add-opens", "--add-exports", "--add-modules", "--add-reads", "--enable-native-access",
                 "--illegal-access", "--patch-module", "--limit-modules")
_JVM_CON_VALOR = ("--add-opens", "--add-exports", "--add-modules", "--add-reads", "--patch-module",
                  "--limit-modules", "--enable-native-access")
_PROHIBIDOS = ("-cp", "-classpath", "--class-path", "-jar", "-p", "--module-path", "-m", "--module")
_AUTH_JUEGO = ("--username", "--uuid", "--accesstoken", "--session", "--usertype", "--xuid", "--clientid")

def parsear_args(texto):
    """Separa los parámetros de lanzamiento en (jvm, juego, error). Los de Java (-Xmx, -D..., --add-opens...) van
    antes de la clase principal; el resto (--width, --server...) va al final. Se rechazan los que romperían el
    arranque o la sesión (classpath, --accessToken...)."""
    texto = (texto or "").strip()
    if not texto:
        return [], [], None
    try:
        toks = shlex.split(texto, posix=False)
    except ValueError as e:
        return [], [], f"Comillas sin cerrar ({e})."
    toks = [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'" else t for t in toks]
    jvm, juego, i = [], [], 0
    while i < len(toks):
        t, bajo = toks[i], toks[i].lower()
        if bajo in _PROHIBIDOS:
            return [], [], f"«{t}» no se puede usar: el launcher lo define solo."
        if bajo in _AUTH_JUEGO:
            return [], [], f"«{t}» lo define el launcher según tu cuenta."
        if t.startswith(_JVM_PREFIJOS) and not bajo.startswith("-djava.library.path"):
            jvm.append(t)
            if t in _JVM_CON_VALOR and i + 1 < len(toks):
                i += 1
                jvm.append(toks[i])
        elif bajo.startswith("-djava.library.path"):
            return [], [], "«-Djava.library.path» lo define el launcher."
        elif t.startswith("-") and not t.startswith("--"):
            return [], [], f"«{t}» no parece un parámetro válido (los del juego empiezan con --)."
        else:
            juego.append(t)
        i += 1
    return jvm, juego, None

# ---------------------------------------------------------------------------
# MODS DEL PERFIL (lista, activar/desactivar, agregar, eliminar)
# Un mod desactivado se renombra a '.jar.disabled': Fabric y Forge solo cargan los '.jar', así que el archivo queda
# en la carpeta pero el juego lo ignora. Los datos (nombre, versión) se leen del propio .jar.
# ---------------------------------------------------------------------------
_RE_JAR = re.compile(r"\.jar(\.disabled)?$", re.I)

def carpeta_mods(perfil):
    """Carpeta de mods del perfil (la de .minecraft si su versión es anterior a 1.6, igual que al lanzar)."""
    base = carpeta_minecraft if es_version_legacy(perfil["version"]) else os.path.join(ruta_perfil(perfil["id"]), "game")
    return os.path.join(base, "mods")

class _Mensajes:
    """Misma interfaz que tkinter.messagebox, pero los mensajes se muestran dentro de la ventana del launcher
    (main() lo instala en la variable global 'messagebox'). Se aceptan y ignoran parent= e icon=."""
    def __init__(self, f):
        self._f = f

    def showinfo(self, title=None, message=None, **kw):
        self._f(title, message, [("Aceptar", True)], "info", 0, True)
        return "ok"

    def showwarning(self, title=None, message=None, **kw):
        self._f(title, message, [("Aceptar", True)], "warning", 0, True)
        return "ok"

    def showerror(self, title=None, message=None, **kw):
        self._f(title, message, [("Aceptar", True)], "error", 0, True)
        return "ok"

    def askyesno(self, title=None, message=None, **kw):
        return bool(self._f(title, message, [("Sí", True), ("No", False)], "question",
                            1 if kw.get("default") == "no" else 0, False))

    def askyesnocancel(self, title=None, message=None, **kw):
        return self._f(title, message, [("Sí", True), ("No", False), ("Cancelar", None)], "question",
                       {"no": 1, "cancel": 2}.get(kw.get("default"), 0), None)

    def askretrycancel(self, title=None, message=None, **kw):
        return bool(self._f(title, message, [("Reintentar", True), ("Cancelar", False)], "warning", 0, False))


messagebox = None   # lo define main() con la versión en pantalla


def fmt_tiempo(seg):
    """Tiempo restante legible: 'falta 25 s', 'faltan 3 min 10 s'."""
    seg = int(round(seg))
    if seg < 5:
        return "casi listo"
    if seg < 60:
        return f"faltan {seg} s"
    if seg < 3600:
        return f"faltan {seg // 60} min {seg % 60:02d} s"
    return f"faltan {seg // 3600} h {(seg % 3600) // 60:02d} min"

def fmt_tam(n):
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, round(n / 1024))} KB"

def _leer_zip(z, nombre):
    try:
        with z.open(nombre) as f:
            return f.read(1_000_000).decode("utf-8", "replace").lstrip("\ufeff")
    except KeyError:   # el archivo no está en el .jar: se prueban varios nombres posibles, es lo esperado
        return None
    except Exception as _err:
        anotar_error("_leer_zip", _err)
        return None

def _mod_de_toml(texto):
    """(nombre, versión, id) del primer mod de un mods.toml (Forge/NeoForge)."""
    try:
        import tomllib
        m = (tomllib.loads(texto).get("mods") or [{}])[0]
        return str(m.get("displayName") or ""), str(m.get("version") or ""), str(m.get("modId") or "")
    except Exception as _err:
        anotar_error("_mod_de_toml", _err)
        pass

    def campo(k):
        r = re.search(r'^\s*' + k + r'\s*=\s*["\']([^"\']*)["\']', texto, re.M)
        return r.group(1) if r else ""
    return campo("displayName"), campo("version"), campo("modId")

def info_mod(ruta):
    """{'nombre', 'version', 'id'} leídos del .jar (Fabric, Quilt, Forge/NeoForge, Forge viejo). Si no se puede
    leer, el nombre del archivo."""
    base = _RE_JAR.sub("", os.path.basename(ruta))
    res = {"nombre": base, "version": "", "id": ""}
    try:
        with zipfile.ZipFile(ruta) as z:
            nombre = version = ident = ""
            t = _leer_zip(z, "fabric.mod.json")
            if t:
                d = json.loads(t)
                nombre, version, ident = d.get("name"), d.get("version"), d.get("id")
            elif _leer_zip(z, "quilt.mod.json"):
                q = json.loads(_leer_zip(z, "quilt.mod.json")).get("quilt_loader") or {}
                nombre, version, ident = (q.get("metadata") or {}).get("name"), q.get("version"), q.get("id")
            else:
                t = _leer_zip(z, "META-INF/neoforge.mods.toml") or _leer_zip(z, "META-INF/mods.toml")
                if t:
                    nombre, version, ident = _mod_de_toml(t)
                else:
                    t = _leer_zip(z, "mcmod.info")
                    if t:
                        d = json.loads(t)
                        if isinstance(d, dict):
                            d = d.get("modList") or []
                        m = d[0] if d and isinstance(d[0], dict) else {}
                        nombre, version, ident = m.get("name"), m.get("version"), m.get("modid")
            version = str(version or "")
            if version.startswith("${"):  # versión sin resolver: se usa la del MANIFEST.MF
                r = re.search(r"^Implementation-Version:\s*(\S+)", _leer_zip(z, "META-INF/MANIFEST.MF") or "", re.M)
                version = r.group(1) if r else ""
            res.update(nombre=str(nombre or ident or base).strip() or base, version=version.strip(), id=str(ident or ""))
    except Exception as _err:
        anotar_error("info_mod", _err)
        pass
    return res

def listar_mods(carpeta, cache=None):
    """Mods de la carpeta: [{'archivo','ruta','activo','tam','nombre','version','id'}] ordenados por nombre.
    'cache' (dict) evita volver a abrir los .jar que no cambiaron."""
    cache = {} if cache is None else cache
    try:
        nombres = os.listdir(carpeta)
    except OSError as _err:
        anotar_error("listar_mods", _err)
        return []
    res = []
    for n in nombres:
        if not _RE_JAR.search(n):
            continue
        ruta = os.path.join(carpeta, n)
        try:
            st = os.stat(ruta)
        except OSError as _err:
            anotar_error("listar_mods", _err)
            continue
        if not os.path.isfile(ruta):
            continue
        clave = (_RE_JAR.sub("", n), st.st_size, st.st_mtime)   # activar/desactivar no obliga a releer el .jar
        info = cache.get(clave)
        if info is None:
            info = cache[clave] = info_mod(ruta)
        res.append({"archivo": n, "ruta": ruta, "activo": not n.lower().endswith(".disabled"), "tam": st.st_size, **info})
    res.sort(key=lambda m: (m["nombre"].lower(), m["archivo"].lower()))
    return res

def alternar_mod(ruta):
    """Activa o desactiva un mod renombrándolo (x.jar <-> x.jar.disabled). Devuelve la ruta nueva."""
    nueva = ruta[:-len(".disabled")] if ruta.lower().endswith(".disabled") else ruta + ".disabled"
    if os.path.exists(nueva):
        raise OSError(f"ya existe {os.path.basename(nueva)}")
    os.rename(ruta, nueva)
    return nueva

def eliminar_mod(ruta):
    if not _RE_JAR.search(ruta):
        raise ValueError("No es un mod.")
    os.remove(ruta)

def agregar_mods(carpeta, rutas):
    """Copia .jar a la carpeta de mods sin pisar nada. Devuelve (copiados, [(nombre, motivo), ...])."""
    os.makedirs(carpeta, exist_ok=True)
    copiados, omitidos = [], []
    for r in rutas:
        n = os.path.basename(r)
        destino = os.path.join(carpeta, n)
        if not n.lower().endswith(".jar"):
            omitidos.append((n, "no es un archivo .jar"))
        elif os.path.exists(destino) or os.path.exists(destino + ".disabled"):
            omitidos.append((n, "ya existe en la carpeta"))
        elif copiar_seguro(r, destino):
            copiados.append(n)
        else:
            omitidos.append((n, "no se pudo copiar"))
    return copiados, omitidos

# ---------------------------------------------------------------------------
# MODPACKS: la lista de mods de un modpack vive en el servidor de modpacks (Cloudflare Worker, ver URL_MODPACK_API)
# bajo un código; los archivos se descargan de Modrinth y siempre se verifican por SHA1.
#
# Perfil con modpack (profile.json -> "modpack"):
#   creador: {"rol":"creador", "codigo", "clave" (cifrada), "nombre", "rev", "publicado": {"mods": {archivo: sha1}, "version"}}
#   usuario: {"rol":"usuario", "codigo", "nombre", "rev", "archivos": {archivo: {"sha1","size"}}}
#            'archivos' es lo que el modpack puso en la carpeta de mods: es lo ÚNICO que el modpack puede borrar.
# ---------------------------------------------------------------------------
class ErrorModpack(Exception):
    """Problema con el servidor de modpacks o con Modrinth; el mensaje se le muestra al usuario. 'http' = código."""
    def __init__(self, mensaje, http=None, servidor=False):
        super().__init__(mensaje)
        self.http = http
        self.servidor = servidor   # True si el mensaje lo escribió nuestro servidor de modpacks (y no otro sitio)

_RE_ARCHIVO_MOD = re.compile(r"^[A-Za-z0-9_.+\-() \[\]]{1,150}\.jar$")
_RE_SHA1 = re.compile(r"^[0-9a-f]{40}$")
_RE_CODIGO = re.compile(r"^PIPO-[A-Z2-9]{4}-[A-Z2-9]{4}$")
_RE_ID_SEGURO = re.compile(r"^[A-Za-z0-9_.+\-]{1,120}$")   # versiones y cargadores: se usan como nombre de carpeta

def normalizar_codigo(texto):
    """'pipo-abcd-2345' / 'ABCD2345' / ' PIPO ABCD 2345 ' -> 'PIPO-ABCD-2345'; '' si no es un código válido."""
    t = re.sub(r"[\s\-]+", "", str(texto or "")).upper()
    if t.startswith("PIPO"):
        t = t[4:]
    t = f"PIPO-{t[:4]}-{t[4:]}"
    return t if _RE_CODIGO.match(t) else ""

def archivo_mod_valido(nombre):
    return isinstance(nombre, str) and bool(_RE_ARCHIVO_MOD.match(nombre)) and ".." not in nombre

def url_mod_valida(url):
    try:
        p = urllib.parse.urlparse(str(url))
        return p.scheme == "https" and (p.hostname or "").lower() in HOSTS_MODS
    except ValueError as _err:
        anotar_error("url_mod_valida", _err)
        return False

def validar_manifiesto(m):
    """Revisa un manifiesto que llegó de internet (no se confía en el servidor ni en el creador) y devuelve una copia
    limpia. Lanza ErrorModpack si algo no es válido: nombres de archivo fuera de la carpeta de mods, descargas desde
    sitios que no sean Modrinth, hashes mal formados..."""
    feo = ErrorModpack("El modpack tiene datos que este launcher no acepta (¿hay una versión nueva de PipoLauncher?).")
    if not isinstance(m, dict) or m.get("v") != 1 or not isinstance(m.get("mods"), list) or len(m["mods"]) > 600:
        raise feo
    version = m.get("version")
    if not isinstance(version, str) or not _RE_ID_SEGURO.match(version):
        raise feo
    loader = m.get("loader")
    if loader is not None:
        if (not isinstance(loader, dict) or loader.get("tipo") not in ("forge", "fabric")
                or not all(isinstance(loader.get(k), str) and _RE_ID_SEGURO.match(loader[k]) for k in ("mc", "version"))):
            raise feo
        loader = {k: loader[k] for k in ("tipo", "mc", "version")}
    vistos, mods = set(), []
    for x in m["mods"]:
        if not isinstance(x, dict):
            raise feo
        arch, sha1, url, size = x.get("archivo"), str(x.get("sha1", "")).lower(), x.get("url"), x.get("size")
        if (not archivo_mod_valido(arch) or arch.lower() in vistos or not _RE_SHA1.match(sha1)
                or not url_mod_valida(url) or not isinstance(size, int) or isinstance(size, bool) or size < 0):
            raise feo
        vistos.add(arch.lower())
        mods.append({"archivo": arch, "sha1": sha1, "url": url, "size": size,
                     "nombre": str(x.get("nombre") or arch)[:80]})
    omitidos = [str(s)[:150] for s in (m.get("omitidos") or []) if isinstance(s, str)][:600]
    return {"v": 1, "nombre": str(m.get("nombre") or "Modpack")[:80], "version": version, "loader": loader,
            "mods": mods, "omitidos": omitidos}

_cache_sha1 = {}   # (ruta, tamaño, fecha) -> sha1: los mods casi nunca cambian y hashear cientos de MB cuesta

def sha1_archivo(ruta):
    try:
        st = os.stat(ruta)
    except OSError as _err:
        anotar_error("sha1_archivo", _err)
        return None
    clave = (ruta, st.st_size, st.st_mtime_ns)
    h = _cache_sha1.get(clave)
    if h is None:
        h = hashlib.sha1()
        try:
            with open(ruta, "rb") as f:
                for bloque in iter(lambda: f.read(1 << 20), b""):
                    h.update(bloque)
        except OSError as _err:
            anotar_error("sha1_archivo", _err)
            return None
        h = _cache_sha1[clave] = h.hexdigest()
    return h

def api_modpack(metodo, ruta, datos=None, clave=None, timeout=25):
    """Llama al servidor de modpacks. Devuelve el JSON de la respuesta o lanza ErrorModpack."""
    if not URL_MODPACK_API:
        raise ErrorModpack("Todavía no está configurada la dirección del servidor de modpacks "
                           "(URL_MODPACK_API al principio de PipoLauncher.py).")
    cab = {"User-Agent": UA_LAUNCHER, "Accept": "application/json"}
    cuerpo = None
    if datos is not None:
        cuerpo = json.dumps(datos).encode("utf-8")
        cab["Content-Type"] = "application/json"
    if clave:
        cab["X-Clave"] = clave
    req = urllib.request.Request(URL_MODPACK_API.rstrip("/") + ruta, data=cuerpo, headers=cab, method=metodo)
    try:
        with abrir_seguro(req, timeout) as r:
            return json.loads(r.read(2_000_000).decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read(20000).decode("utf-8")).get("error")
        except Exception:
            msg = None
        raise ErrorModpack(msg or f"El servidor de modpacks respondió con un error ({e.code}).", http=e.code,
                           servidor=bool(msg))
    except (urllib.error.URLError, OSError, ValueError):
        raise ErrorModpack("No se pudo conectar con el servidor de modpacks. Revisá tu conexión a internet.")

def modrinth_por_hashes(hashes, timeout=30):
    """{sha1: {'url','archivo'}} de los archivos que Modrinth reconoce por su hash (los demás no aparecen)."""
    res = {}
    hashes = sorted(set(hashes))
    for i in range(0, len(hashes), 200):
        cuerpo = json.dumps({"hashes": hashes[i:i + 200], "algorithm": "sha1"}).encode("utf-8")
        req = urllib.request.Request(URL_MODRINTH + "/version_files", data=cuerpo, method="POST", headers={
            "User-Agent": UA_MODRINTH, "Content-Type": "application/json",
            "Accept": "application/json"})
        try:
            with abrir_seguro(req, timeout) as r:
                data = json.loads(r.read(20_000_000).decode("utf-8"))
        except (urllib.error.URLError, OSError, ValueError):
            raise ErrorModpack("No se pudo consultar Modrinth para identificar los mods. Revisá tu conexión.")
        for h, ver in (data or {}).items():
            for f in (ver or {}).get("files", []):
                if str((f.get("hashes") or {}).get("sha1", "")).lower() == str(h).lower() and f.get("url"):
                    res[str(h).lower()] = {"url": f["url"], "archivo": str(f.get("filename") or "")}
                    break
    return res

def loader_de_perfil(perfil):
    """{'tipo','mc','version'} del cargador de mods del perfil, o None si es vanilla o no se reconoce."""
    l = perfil.get("loader")
    if isinstance(l, dict) and l.get("tipo") in ("forge", "fabric") and l.get("mc") and l.get("version"):
        return {k: str(l[k]) for k in ("tipo", "mc", "version")}
    vid = perfil["version"]
    m = re.match(r"^fabric-loader-(\d+(?:\.\d+)*)-(.+)$", vid)
    if m:
        return {"tipo": "fabric", "mc": m.group(2), "version": m.group(1)}
    m = re.match(r"^(.+?)-forge-(\d+(?:\.\d+)+)$", vid)
    if m:
        return {"tipo": "forge", "mc": m.group(1), "version": f"{m.group(1)}-{m.group(2)}"}
    return None

def armar_manifiesto(perfil, mods, nombre, cancelado=None, progreso=None):
    """Manifiesto del modpack con los mods ACTIVOS de la lista (listar_mods). Cada mod se identifica por su hash en
    Modrinth; los que Modrinth no conoce no se incluyen y quedan en 'omitidos'.
    Devuelve (manifiesto, 'publicado' = {'mods': {archivo: sha1}, 'version', 'omitidos': [archivos no incluidos]})."""
    activos = [m for m in mods if m["activo"]]
    hashes = {}
    for m in activos:
        if cancelado and cancelado():
            raise Cancelado()
        hashes[m["archivo"]] = sha1_archivo(m["ruta"])
        if progreso:
            progreso(m)
    remotos = modrinth_por_hashes([h for h in hashes.values() if h])
    lista, omitidos, publicado, sin_archivo = [], [], {}, []
    for m in activos:
        h = hashes.get(m["archivo"])
        r = remotos.get(h) if h else None
        etiqueta = m["archivo"] if m["nombre"] in (m["archivo"], _RE_JAR.sub("", m["archivo"])) \
            else f"{m['nombre']}  ({m['archivo']})"
        archivo = m["archivo"] if archivo_mod_valido(m["archivo"]) else (r or {}).get("archivo")
        if not r or not url_mod_valida(r["url"]) or not archivo_mod_valido(archivo):
            omitidos.append(etiqueta)
            sin_archivo.append(m["archivo"])
            continue
        lista.append({"archivo": archivo, "sha1": h, "url": r["url"], "size": m["tam"], "nombre": m["nombre"][:80]})
        publicado[archivo] = h
    manifiesto = {"v": 1, "nombre": str(nombre)[:80], "version": perfil["version"],
                  "loader": loader_de_perfil(perfil), "mods": lista, "omitidos": omitidos}
    return manifiesto, {"mods": publicado, "version": perfil["version"], "omitidos": sin_archivo}

def cambios_sin_publicar(publicado, mods, version):
    """Compara lo publicado ({'mods': {archivo: sha1}, 'version'}) con los mods activos de la carpeta.
    Devuelve {'agregados', 'quitados', 'cambiados', 'version'} (listas de nombres de archivo); todo vacío = sin cambios."""
    antes = dict((publicado or {}).get("mods") or {})
    ahora = {m["archivo"]: sha1_archivo(m["ruta"]) for m in mods if m["activo"]}
    return {"agregados": sorted(a for a in ahora if a not in antes and a not in _omitidos_de(publicado)),
            "quitados": sorted(a for a in antes if a not in ahora),
            "cambiados": sorted(a for a in ahora if a in antes and ahora[a] != antes[a]),
            "version": version != (publicado or {}).get("version")}

def _omitidos_de(publicado):
    return set((publicado or {}).get("omitidos") or ())

def hay_cambios(c):
    return bool(c["agregados"] or c["quitados"] or c["cambiados"] or c["version"])

def _variantes(carpeta, nombre):
    ruta = os.path.join(carpeta, nombre)
    return ruta, ruta + ".disabled"

def lock_integro(carpeta, lock):
    """True si todos los archivos que puso el modpack siguen en la carpeta (activos o desactivados) con su tamaño."""
    for nombre, d in lock.items():
        if not archivo_mod_valido(nombre):
            continue
        for ruta in _variantes(carpeta, nombre):
            try:
                if os.path.getsize(ruta) == d.get("size"):
                    break
            except OSError as _err:
                anotar_error("lock_integro", _err)
                pass
        else:
            return False
    return True

def plan_modpack(manifiesto, carpeta, lock, verificar_hash=True):
    """Qué hay que hacer para que la carpeta de mods quede como el modpack.
    {'bajar': [(mod, destino)], 'borrar': [nombres], 'iguales': n}. Solo se borra lo que está en 'lock' (lo que el
    modpack puso antes) y ya no figura en el manifiesto: los mods propios del jugador no se tocan.
    Un mod que el jugador desactivó (.disabled) se conserva desactivado."""
    en_pack = {m["archivo"]: m for m in manifiesto["mods"]}
    bajar, iguales = [], 0
    for nombre, m in en_pack.items():
        activo, apagado = _variantes(carpeta, nombre)
        existente = activo if os.path.isfile(activo) else apagado if os.path.isfile(apagado) else None
        if existente:
            try:
                bien = os.path.getsize(existente) == m["size"] and (not verificar_hash or sha1_archivo(existente) == m["sha1"])
            except OSError:
                bien = False
            if bien:
                iguales += 1
                continue
        bajar.append((m, apagado if existente == apagado else activo))
    borrar = sorted(n for n in lock if n not in en_pack and archivo_mod_valido(n))
    return {"bajar": bajar, "borrar": borrar, "iguales": iguales}

# ---------------------------------------------------------------------------
# VERSIONES PARA ELEGIR AL CREAR UN PERFIL (con filtros como el launcher original)
# ---------------------------------------------------------------------------
TIPOS_FILTRO = (("release", "Releases"), ("snapshot", "Snapshots"), ("old_beta", "Betas"),
                ("old_alpha", "Alphas"), ("mods", "Mods"))
# Segunda fila de filtros: aparece al activar «Mods». Cada cargador se prende/apaga como los demás botones.
# De cada uno se lista, por versión de Minecraft, UNA sola versión de internet (la más nueva) más las que ya
# estén instaladas en .minecraft\versions. Forge y Fabric se instalan solos.
LOADERS_FILTRO = (("forge", "Forge"), ("fabric", "Fabric"))
ORDEN_LOADERS = tuple(k for k, _n in LOADERS_FILTRO)

def tipo_loader(vid):
    """'forge' | 'fabric' | 'otros' (NeoForge, Quilt, OptiFine: no se ofrecen en la lista) según el nombre de la
    versión; None si el nombre no parece de un cargador de mods."""
    n = str(vid).lower()
    if "optifine" in n or "neoforge" in n or "quilt" in n:
        return "otros"
    if "forge" in n:
        return "forge"
    if "fabric" in n:
        return "fabric"
    return None

def _entrada(vid, loader=None, instalada=True):
    """Una fila de la lista de versiones del diálogo de perfil."""
    return {"id": vid, "loader": loader, "instalada": instalada}

# ----- versiones de Forge y Fabric disponibles en internet (con copia en disco para verlas sin conexión) -----
_RE_FORGE = re.compile(r"^([^-]+)-(\d+(?:\.\d+)+)(?:-[^-]+)?$")   # '1.20.1-47.4.10' | '1.7.10-10.13.4.1614-1.7.10'

def _clave_build(texto):
    return tuple(int(n) for n in re.findall(r"\d+", texto.split("-", 1)[-1]))

def leer_loaders_cache():
    d = leer_json_dict(ruta_loaders)
    return d if d and isinstance(d.get("forge", {}), dict) and isinstance(d.get("fabric", {}), dict) else {}

def guardar_loaders_cache(d):
    try:
        os.makedirs(carpeta_pipolauncher, exist_ok=True)
        guardar_json_atomico(ruta_loaders, d)
    except OSError as _err:
        anotar_error("guardar_loaders_cache", _err)
        pass

def _pedir(url, timeout):
    return http_get(url, timeout)

def parsear_forge_xml(xml_bytes):
    """maven-metadata.xml de Forge -> {versión de Minecraft: ['1.20.1-47.4.10', ...]} con lo más nuevo primero.
    Solo builds con forma de versión real (se descartan los '_mapped_snapshot' y similares)."""
    import xml.etree.ElementTree as ET
    por_mc = {}
    for el in ET.fromstring(xml_bytes).iter("version"):
        full = (el.text or "").strip()
        m = _RE_FORGE.match(full)
        if m:
            por_mc.setdefault(m.group(1), []).append(full)
    for lista in por_mc.values():
        lista.sort(key=_clave_build, reverse=True)
    return por_mc

def pedir_loaders(previo=None, timeout=15):
    """Versiones de Forge (todas las builds; el listado usa la más nueva de cada versión), Fabric (versiones de
    Minecraft soportadas + loader estable más nuevo).
    Lo que falle conserva lo de 'previo'. Guarda la copia en disco. None si no se pudo traer nada."""
    res = dict(previo or {})
    traido = False
    try:
        forge = parsear_forge_xml(_pedir(URL_FORGE_MAVEN + "/maven-metadata.xml", timeout))
        if forge:
            res["forge"], traido = forge, True
    except Exception as _err:
        anotar_error("pedir_loaders", _err)
        pass
    try:
        juegos = json.loads(_pedir(URL_FABRIC_META + "/versions/game", timeout).decode("utf-8"))
        loaders = json.loads(_pedir(URL_FABRIC_META + "/versions/loader", timeout).decode("utf-8"))
        lv = next((l["version"] for l in loaders if l.get("stable")), None) or (loaders[0]["version"] if loaders else None)
        ids = [g["version"] for g in juegos if g.get("version")]
        if lv and ids:
            res["fabric"], traido = {"juegos": ids, "loader": lv}, True
    except Exception as _err:
        anotar_error("pedir_loaders", _err)
        pass
    if not traido:
        return None
    guardar_loaders_cache(res)
    return res

def versiones_para_perfil(manifiesto, tipos, loaders=(), remotos=None):
    """Lista de versiones del diálogo de perfil, de la más nueva a la más vieja: [{'id', 'loader', 'instalada'}].
    - Vanilla: solo los tipos marcados (release, snapshot, old_beta, old_alpha).
    - Con 'mods' marcado, por cada versión de Minecraft de un tipo marcado (p. ej. Releases) se agregan los
      cargadores marcados en 'loaders':
      los ya instalados en .minecraft y la versión más nueva que ofrece internet ('remotos', ver pedir_loaders),
      con 'loader' = {'tipo','mc','version'} para poder instalarla después.
    Sin manifiesto (sin internet la primera vez) solo se ven las versiones ya instaladas."""
    remotos = remotos or {}
    con_mods = "mods" in tipos
    locales = listar_versiones()
    if not manifiesto:
        return [_entrada(n) for n in locales
                if tipo_loader(n) is None or (con_mods and tipo_loader(n) in loaders)]
    todas = manifiesto.get("versions", [])
    conocidas = {v["id"] for v in todas}
    hijas, sueltas = {}, []   # locales de cargadores: por versión base / sin base conocida
    for nombre in locales:
        if nombre in conocidas:
            continue
        t = tipo_loader(nombre) or "otros"
        raiz = raiz_de(nombre)
        (hijas.setdefault(raiz, []) if raiz in conocidas else sueltas).append((t, nombre))
    res = [_entrada(n) for t, n in sueltas if con_mods and t in loaders]
    forge = remotos.get("forge") or {}
    fab = remotos.get("fabric") or {}
    fab_juegos, fab_loader = set(fab.get("juegos") or ()), fab.get("loader")
    for v in todas:
        mc = v["id"]
        if v.get("type") in tipos:
            res.append(_entrada(mc, None, esta_instalada(mc)))
        if not con_mods or v.get("type") not in tipos:   # los cargadores siguen a los filtros de versión (Releases...)
            continue
        propios = hijas.get(mc, [])
        for t in ORDEN_LOADERS:
            if t not in loaders:
                continue
            locales_t = [n for tt, n in propios if tt == t]
            res.extend(_entrada(n) for n in locales_t)
            if t == "forge":
                for full in forge.get(mc, ())[:1]:   # solo la build más nueva (la lista viene ordenada)
                    build = full.split("-", 1)[1]
                    if not any(build.split("-")[0] in n for n in locales_t):   # ya instalada => no se repite
                        res.append(_entrada(f"{mc}-forge-{build}", {"tipo": "forge", "mc": mc, "version": full}, False))
            elif t == "fabric" and fab_loader and mc in fab_juegos:
                if not any(fab_loader in n for n in locales_t):
                    res.append(_entrada(f"fabric-loader-{fab_loader}-{mc}",
                                        {"tipo": "fabric", "mc": mc, "version": fab_loader}, False))
    return res

def importar_mundos(juego):
    """Copia .minecraft\\saves al perfil (los originales quedan intactos). Devuelve True si salió bien."""
    origen, destino = os.path.join(carpeta_minecraft, "saves"), os.path.join(juego, "saves")
    try:
        os.makedirs(destino, exist_ok=True)
        for nombre in os.listdir(origen):
            if os.path.exists(os.path.join(destino, nombre)):
                continue
            if not copiar_seguro(os.path.join(origen, nombre), os.path.join(destino, nombre)):
                return False
        return True
    except OSError as _err:
        anotar_error("importar_mundos", _err)
        return False

def uuid_offline(nombre):
    """UUID de modo offline: el mismo algoritmo que usan los servidores offline
    (UUID.nameUUIDFromBytes("OfflinePlayer:<nick>")). Depende del nick exacto: otro nick => otro UUID."""
    h = bytearray(hashlib.md5(("OfflinePlayer:" + nombre).encode("utf-8")).digest())
    h[6] = (h[6] & 0x0F) | 0x30
    h[8] = (h[8] & 0x3F) | 0x80
    return h.hex()

def ram_total_gb():
    try:
        class MEM(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MEM()
        m.dwLength = ctypes.sizeof(MEM)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return max(2, round(m.ullTotalPhys / 1024 ** 3))
    except Exception as _err:
        anotar_error("ram_total_gb", _err)
        return 16

def ram_maxima_gb(total):
    """RAM máxima que se le permite usar al juego, dejando margen para el sistema operativo."""
    return max(1, total - max(RESERVA_MIN_GB, round(total * RESERVA_PORC)))

# ---------------------------------------------------------------------------
# LOGS: latest.log = sesión actual/última; las anteriores quedan como FECHA-HORA.log
# ---------------------------------------------------------------------------
class Registro:
    def __init__(self):
        os.makedirs(carpeta_logs, exist_ok=True)
        self._rotar()
        self._lock = threading.Lock()
        self._f = open(ruta_latest, "w", encoding="utf-8", errors="replace", buffering=1)

    @staticmethod
    def _rotar():
        if not os.path.isfile(ruta_latest):
            return
        try:
            marca = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(os.path.getmtime(ruta_latest)))
            destino, n = os.path.join(carpeta_logs, marca + ".log"), 1
            while os.path.exists(destino):
                destino = os.path.join(carpeta_logs, f"{marca}_{n}.log")
                n += 1
            os.replace(ruta_latest, destino)
        except OSError as _err:
            anotar_error("Registro._rotar", _err)
            pass  # si no se puede renombrar, latest.log simplemente se sobrescribe

    def escribir(self, texto):
        with self._lock:
            try:
                self._f.write(texto)
            except Exception as _err:
                anotar_error("Registro.escribir", _err)
                pass

    def info(self, msg, nivel="INFO"):
        self.escribir(f"[{time.strftime('%H:%M:%S')}] [Launcher/{nivel}]: {msg}\n")

    def cerrar(self):
        with self._lock:
            try:
                self._f.close()
            except Exception as _err:
                anotar_error("Registro.cerrar", _err)
                pass

# ---------------------------------------------------------------------------
# VERSIONES INSTALADAS
# ---------------------------------------------------------------------------
def listar_versiones():
    """Todas las versiones de .minecraft\\versions, de la más nueva a la más vieja.
    Se ordena por la fecha de salida de la versión base (la del .json), así que funciona igual
    con releases, snapshots y versiones nuevas o viejas. Forge/Fabric/etc. quedan justo debajo
    de su versión vanilla. Para orden inverso (vieja -> nueva) cambiá REVERSE a False."""
    REVERSE = True
    if not os.path.isdir(carpeta_versiones):
        return []

    def leer(nombre):
        try:
            with open(os.path.join(carpeta_versiones, nombre, nombre + ".json"), "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as _err:
            anotar_error("listar_versiones.leer", _err)
            return None

    items = []
    for nombre in os.listdir(carpeta_versiones):
        data = leer(nombre)
        if data is None:
            continue
        base = data.get("inheritsFrom")
        data_base = (leer(base) if base else data) or data
        fecha = (data_base.get("releaseTime") or data_base.get("time") or "")[:19]
        nums = tuple(int(n) for n in re.findall(r"\d+", base or nombre)[:4])
        items.append((fecha, nums, (base is None) == REVERSE, nombre))

    items.sort(key=lambda t: t[3].lower())  # desempate estable por nombre
    items.sort(key=lambda t: t[:3], reverse=REVERSE)
    return [t[3] for t in items]

# ---------------------------------------------------------------------------
# CONSTRUCCIÓN DEL COMANDO A PARTIR DEL .json DE LA VERSIÓN
# ---------------------------------------------------------------------------
def cargar_version(vid):
    """Lee el json de la versión y lo fusiona con el de 'inheritsFrom' (Forge, Fabric...)."""
    ruta = os.path.join(carpeta_versiones, vid, vid + ".json")
    with open(ruta, "r", encoding="utf-8") as f:
        data = json.load(f)
    padre = data.get("inheritsFrom")
    if not padre:
        data["_cadena"] = [vid]
        return data
    base = cargar_version(padre)
    res = dict(base)
    for k, v in data.items():
        if k == "libraries":
            res[k] = v + base.get(k, [])
        elif k == "arguments":
            ba = base.get("arguments", {})
            res[k] = {t: ba.get(t, []) + v.get(t, []) for t in ("jvm", "game")}
        else:
            res[k] = v
    res["_cadena"] = [vid] + base["_cadena"]
    return res

def arch_actual():
    m = platform.machine().lower()
    if m in ("amd64", "x86_64"):
        return "x86_64"
    if m in ("arm64", "aarch64"):
        return "arm64"
    return "x86"

def permitido(reglas):
    if not reglas:
        return True
    ok = False
    for r in reglas:
        coincide = True
        o = r.get("os")
        if o:
            if "name" in o and o["name"] != "windows":
                coincide = False
            if "arch" in o and o["arch"] != arch_actual():
                coincide = False
            if "version" in o and not re.match(o["version"], platform.version()):
                coincide = False
        for feat, valor in (r.get("features") or {}).items():
            if valor:  # no usamos demo, resolución custom, quickplay, etc.
                coincide = False
        if coincide:
            ok = (r.get("action") == "allow")
    return ok

def ruta_lib(lib, clasificador=None):
    dl = lib.get("downloads", {})
    art = dl.get("classifiers", {}).get(clasificador) if clasificador else dl.get("artifact")
    if art and art.get("path"):
        return os.path.join(carpeta_libs, *art["path"].split("/"))
    nombre, ext = lib["name"], "jar"
    if "@" in nombre:
        nombre, ext = nombre.split("@")
    partes = nombre.split(":")
    g, a, v = partes[:3]
    cl = partes[3] if len(partes) > 3 else clasificador
    archivo = f"{a}-{v}" + (f"-{cl}" if cl else "") + f".{ext}"
    return os.path.join(carpeta_libs, *g.split("."), a, v, archivo)

def extraer_natives(jar, destino):
    with zipfile.ZipFile(jar) as z:
        for n in z.namelist():
            if n.startswith("META-INF") or n.endswith("/"):
                continue
            if not os.path.exists(os.path.join(destino, n)):
                z.extract(n, destino)

def lista_args(items):
    salida = []
    for it in items:
        if isinstance(it, str):
            salida.append(it)
        elif permitido(it.get("rules")):
            v = it["value"]
            salida += v if isinstance(v, list) else [v]
    return salida

def sustituir(texto, variables):
    return re.sub(r"\$\{(\w+)\}", lambda m: variables.get(m.group(1), m.group(0)), texto)

def limpiar(args):
    """Quita argumentos con variables sin resolver (junto con su flag)."""
    salida = []
    for a in args:
        if "${" in a:
            if salida and salida[-1].startswith("--"):
                salida.pop()
            continue
        salida.append(a)
    return salida

def java_requerido(data):
    """(carpeta del runtime, versión mayor de Java) que pide la versión. Sin dato => Java 8 (jre-legacy)."""
    jv = data.get("javaVersion") or {}
    return jv.get("component", "jre-legacy"), jv.get("majorVersion", 8)

def rutas_java(comp):
    """Dónde puede estar el runtime: [launcher oficial de Microsoft Store, carpeta .minecraft\\runtime]."""
    return [
        os.path.join(carpeta_local, "Packages", "Microsoft.4297127D64EC6_8wekyb3d8bbwe", "LocalCache",
                     "Local", "runtime", comp, PLATAFORMA_JAVA, comp, "bin", "javaw.exe"),
        os.path.join(carpeta_minecraft, "runtime", comp, PLATAFORMA_JAVA, comp, "bin", "javaw.exe"),
    ]

class JavaNoEncontrado(RuntimeError):
    def __init__(self, comp, mayor, candidatos):
        super().__init__(
            f"No se encontró el Java '{comp}' que necesita esta versión.\n\n"
            "Descargá la versión de nuevo (o usá ⚙ → Verificar archivos) para que el launcher lo instale.\n\n"
            "Rutas probadas:\n" + "\n".join(candidatos))
        self.mayor = mayor

def buscar_java(data):
    comp, mayor = java_requerido(data)
    candidatos = rutas_java(comp)
    for c in candidatos:
        if os.path.isfile(c):
            return c
    raise JavaNoEncontrado(comp, mayor, candidatos)

def construir_comando(vid, usuario, ram, uuid_jugador, con_logs=False, dir_juego=None, args_extra="", sesion=None):
    """dir_juego: carpeta de juego del perfil (--gameDir). Sin ella se usa .minecraft como antes.
    args_extra: parámetros de lanzamiento del perfil (texto). sesion: {'token'} de una cuenta Microsoft; sin ella
    se juega en modo offline con el nick y UUID dados."""
    data = cargar_version(vid)
    java = buscar_java(data)
    extra_jvm, extra_juego, err_args = parsear_args(args_extra)
    if err_args:
        raise ValueError("Parámetros de lanzamiento del perfil: " + err_args)

    natives_dir = os.path.join(carpeta_minecraft, "bin", "pipolauncher", vid)
    os.makedirs(natives_dir, exist_ok=True)

    cp, vistos, faltan = [], set(), []
    for lib in data.get("libraries", []):
        if not permitido(lib.get("rules")):
            continue
        nat = lib.get("natives")
        if nat:  # formato viejo (<=1.18): natives en jar aparte que hay que extraer
            clasif = nat.get("windows")
            if not clasif:
                continue
            p = ruta_lib(lib, clasif.replace("${arch}", "64"))
            if os.path.isfile(p):
                extraer_natives(p, natives_dir)
            else:
                faltan.append(p)
            continue
        partes = lib["name"].split(":")
        clave = tuple(partes[:2]) + tuple(partes[3:4])
        if clave in vistos:  # si hay duplicados gana el de la versión hija (Forge/Fabric)
            continue
        vistos.add(clave)
        p = ruta_lib(lib)
        (cp if os.path.isfile(p) else faltan).append(p)

    # .jar del juego: el de la propia versión si existe, si no el de la versión base
    candidatos_jar = []
    if data.get("jar"):
        candidatos_jar.append(os.path.join(carpeta_versiones, data["jar"], data["jar"] + ".jar"))
    candidatos_jar += [os.path.join(carpeta_versiones, v, v + ".jar") for v in data["_cadena"]]
    jar = next((p for p in candidatos_jar if os.path.isfile(p)), None)
    # Forge/NeoForge modernos (1.17+) arrancan con BootstrapLauncher y arman el módulo 'minecraft' ellos mismos
    # (libraries\net\minecraft\client\...-srg.jar). Si el .jar vanilla también va en el classpath, Java lo toma como
    # un segundo módulo ("_1._20._1") y falla con ResolutionException: dos módulos exportan net.minecraft.client.main.
    arranque_modular = "bootstraplauncher" in str(data.get("mainClass", "")).lower()
    if jar:
        if not arranque_modular:
            cp.append(jar)
    else:
        faltan.append(candidatos_jar[0])

    sep = ";"
    variables = {
        "auth_player_name": usuario, "version_name": vid, "game_directory": dir_juego or carpeta_minecraft,
        "assets_root": carpeta_assets,
        "assets_index_name": (data.get("assetIndex") or {}).get("id") or data.get("assets", "legacy"),
        "auth_uuid": uuid_jugador, "auth_access_token": "0", "auth_session": "0",
        "clientid": "0", "auth_xuid": "0", "user_type": "legacy", "user_properties": "{}",
        "version_type": data.get("type", "release"), "natives_directory": natives_dir,
        "launcher_name": "PipoLauncher", "launcher_version": VERSION,
        "classpath": sep.join(cp), "classpath_separator": sep, "library_directory": carpeta_libs,
        "game_assets": os.path.join(carpeta_assets, "virtual", (data.get("assetIndex") or {}).get("id") or "legacy"),
    }

    if sesion:  # cuenta Microsoft: datos reales (los de <=1.6 leen auth_session; los nuevos, access_token)
        variables.update({"auth_access_token": sesion["token"], "auth_session": f"token:{sesion['token']}:{uuid_jugador.replace('-', '')}",
                          "user_type": "msa"})

    # JVM
    if data.get("arguments", {}).get("jvm"):
        jvm = lista_args(data["arguments"]["jvm"])
    else:
        jvm = []
    if not any("java.library.path" in a for a in jvm):
        jvm.append("-Djava.library.path=${natives_directory}")
    if not any("${classpath}" in a for a in jvm):
        jvm += ["-cp", "${classpath}"]

    # Juego
    if "arguments" in data and data["arguments"].get("game"):
        juego = lista_args(data["arguments"]["game"])
    else:
        juego = data.get("minecraftArguments", "").split()

    memoria = [f"-Xmx{ram}G", "-Xss1M", "-XX:+UnlockExperimentalVMOptions", "-XX:+UseG1GC",
               "-XX:G1NewSizePercent=20", "-XX:G1ReservePercent=20",
               "-XX:MaxGCPauseMillis=50", "-XX:G1HeapRegionSize=32M"]
    if con_logs:  # que la salida del juego llegue en UTF-8 al log (Java 19+; las anteriores lo ignoran)
        memoria += ["-Dstdout.encoding=UTF-8", "-Dstderr.encoding=UTF-8"]

    jvm = limpiar([sustituir(a, variables) for a in jvm])
    juego = limpiar([sustituir(a, variables) for a in juego])
    return [java] + memoria + jvm + extra_jvm + [data["mainClass"]] + juego + extra_juego, faltan

# ---------------------------------------------------------------------------
# DIAGNÓSTICO Y AVISO DE CRASH
# ---------------------------------------------------------------------------
def cola_de_archivo(ruta, lineas=60, max_bytes=120_000):
    """Las últimas 'lineas' líneas de un archivo de texto ('' si no existe)."""
    try:
        with open(ruta, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - max_bytes))
            datos = f.read().decode("utf-8", errors="replace")
    except OSError as _err:
        anotar_error("cola_de_archivo", _err)
        return ""
    return "\n".join(datos.splitlines()[-lineas:])

# (fragmentos que aparecen en el registro, pista para el jugador); gana la primera que coincide
_PISTAS_CRASH = (
    (("could not reserve enough space", "error occurred during initialization of vm"),
     "Java no pudo reservar esa cantidad de memoria. Bajá la RAM en Configuración."),
    (("outofmemoryerror", "java heap space", "gc overhead limit"),
     "Se quedó sin memoria. Subí la RAM en Configuración; con muchos mods suele hacer falta 6 GB o más."),
    (("unsupportedclassversionerror", "more recent version of the java runtime"),
     "El Java usado no es el que pide esta versión. Probá «Verificar archivos» en Configuración."),
    (("missing or unsupported mandatory dependencies", "incompatible mod set", "incompatible mods found",
      "modresolutionexception", "duplicatemodsfoundexception", "duplicate mod", "mixin apply failed",
      "mixintransformererror", "could not execute entrypoint", "mod resolution"),
     "Hay un mod incompatible, repetido o al que le falta otro mod. Probá desactivar los últimos mods que agregaste "
     "(Gestión de mods)."),
    (("pixel format not accelerated", "couldn't set pixel format", "glfw error", "opengl"),
     "Parece un problema con la placa de video: actualizá los drivers gráficos."),
    (("could not find or load main class", "noclassdeffounderror", "classnotfoundexception"),
     "Faltan archivos de esta versión. Probá «Verificar archivos» en Configuración."),
)

def pista_de_crash(texto):
    bajo = str(texto).lower()
    for claves, pista in _PISTAS_CRASH:
        if any(c in bajo for c in claves):
            return pista
    return ""

def limpiar_diagnostico(texto):
    """Quita lo que no debe compartirse: tokens y el nombre de usuario de Windows (en las rutas)."""
    texto = re.sub(r"(--(?:accessToken|xuid|clientId|uuid)\s+)\S+", r"\1***", texto)
    texto = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{20,}", r"\1***", texto)
    for home in {os.path.expanduser("~"), os.path.expanduser("~").replace("\\", "/")}:
        if len(home) > 3:
            texto = texto.replace(home, "%USERPROFILE%")
    return texto

def armar_diagnostico(perfil, cfg, ram_pc, ram_max, codigo_salida=None):
    """Texto para pegar en un mensaje de soporte: versión, sistema, perfil y el final de los registros."""
    L = ["=== Diagnóstico de PipoLauncher ===",
         f"Launcher {VERSION} | Windows {platform.version()} | Python {platform.python_version()} ({platform.machine()})",
         f"RAM configurada: {cfg.get('ram')} GB (PC: {ram_pc} GB, máximo permitido: {ram_max} GB) | "
         f"Logs: {'sí' if cfg.get('logs') else 'no'}"]
    if codigo_salida is not None:
        L.append(f"Código de salida de Minecraft: {codigo_salida}")
    if perfil:
        l = loader_de_perfil(perfil)
        try:
            n_mods = sum(1 for m in listar_mods(carpeta_mods(perfil)) if m["activo"])
        except Exception:
            n_mods = "?"
        L.append(f"Perfil: {perfil['nombre']} | versión {perfil['version']} | "
                 f"cargador {(l['tipo'] + ' ' + l['version']) if l else 'ninguno'} | mods activos: {n_mods}")
        mp = perfil.get("modpack") or {}
        if mp:
            L.append(f"Modpack: {mp.get('rol')} | {mp.get('codigo')} | revisión {mp.get('rev')}")
    L += ["", "--- Registro del juego (latest.log, últimas líneas) ---", cola_de_archivo(ruta_latest, 80) or "(vacío)",
          "", "--- instalador.log (últimas líneas) ---",
          cola_de_archivo(os.path.join(carpeta_logs, "instalador.log"), 25) or "(vacío)",
          "", "--- launcher.log (errores ignorados, últimas líneas) ---",
          cola_de_archivo(os.path.join(carpeta_logs, "launcher.log"), 25) or "(vacío)"]
    return limpiar_diagnostico("\n".join(L))

def iniciar(cmd, registro=None, cwd=None):
    """Sin logs: lanza el juego y se olvida de él. Con logs: captura su salida hacia el registro.
    'cwd' es la carpeta de juego del perfil (por defecto .minecraft). Devuelve (proceso, hilo_lector)."""
    cwd = cwd or carpeta_minecraft
    if len(subprocess.list2cmdline(cmd)) > 30000:  # límite de Windows ~32k: usar @argfile
        os.makedirs(carpeta_pipolauncher, exist_ok=True)
        with open(ruta_args, "w", encoding="utf-8") as f:
            f.write("\n".join('"' + a.replace("\\", "\\\\").replace('"', '\\"') + '"' for a in cmd[1:]))
        cmd = [cmd[0], "@" + ruta_args]
        if registro:
            registro.info(f"Comando demasiado largo, se usa @argfile: {ruta_args}")

        def borrar_argfile():  # Java lo lee al arrancar; después no debe quedar un token en disco
            try:
                os.remove(ruta_args)
            except OSError as _err:
                anotar_error("iniciar.borrar_argfile", _err)
                pass
        t = threading.Timer(40, borrar_argfile)
        t.daemon = True
        t.start()
    nt = os.name == "nt"
    if registro is None:
        flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if nt else 0
        proc = subprocess.Popen(cmd, cwd=cwd, creationflags=flags, close_fds=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return proc, None
    flags = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if nt else 0
    proc = subprocess.Popen(cmd, cwd=cwd, creationflags=flags, close_fds=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding="utf-8", errors="replace")

    def leer():
        for linea in proc.stdout:
            registro.escribir(linea if linea.endswith("\n") else linea + "\n")
    hilo = threading.Thread(target=leer, daemon=True)
    hilo.start()
    return proc, hilo

# ---------------------------------------------------------------------------
# ACTUALIZACIONES DEL LAUNCHER (GitHub Releases)
# ---------------------------------------------------------------------------
def version_a_tupla(s):
    """'v1.2.10' -> (1, 2, 10, 0). Se compara como números, no como texto ('1.10' > '1.9')."""
    nums = [int(n) for n in re.findall(r"\d+", str(s))[:4]]
    return tuple((nums + [0] * 4)[:4])

def limpiar_notas(md, maximo=700):
    """Notas de la release (Markdown) -> texto simple y corto para mostrar en la ventana."""
    t = re.sub(r"[#*`>]+", "", md or "").replace("\r", "")
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    return t if len(t) <= maximo else t[:maximo].rstrip() + "…"

def buscar_actualizacion(timeout=6):
    """Revisa el repositorio: entre TODAS las releases publicadas (pre-releases incluidas, borradores no) toma la
    de versión más alta y devuelve un dict si es MÁS NUEVA que VERSION, si no None.
    Cualquier fallo (sin internet, límite de la API, JSON raro) se ignora: el launcher abre igual."""
    # el parámetro t evita que GitHub/proxies sirvan una copia guardada de hace un rato
    req = urllib.request.Request(f"{URL_RELEASES_API}&t={int(time.time())}", headers={
        "User-Agent": UA_LAUNCHER, "Accept": "application/vnd.github+json",
        "Cache-Control": "no-cache"})
    try:
        with abrir_seguro(req, timeout) as r:
            lista = json.loads(r.read().decode("utf-8"))
        if not isinstance(lista, list):
            return None
        mejor = None
        for r_ in lista:
            if not isinstance(r_, dict) or r_.get("draft"):
                continue
            tag_ = str(r_.get("tag_name") or "")
            if not re.search(r"\d", tag_):
                continue
            v = version_a_tupla(tag_)
            if mejor is None or v > mejor[0]:
                mejor = (v, r_)
        if mejor is None or mejor[0] <= version_a_tupla(VERSION):
            return None
        rel = mejor[1]
        tag = str(rel.get("tag_name"))
        asset = next((a for a in rel.get("assets") or []
                      if str(a.get("name", "")).lower() == ASSET_EXE.lower()), None)
        digest = str((asset or {}).get("digest") or "").lower()
        return {
            "tag": tag,
            "pre": bool(rel.get("prerelease")),
            "titulo": str(rel.get("name") or tag),
            "notas": limpiar_notas(rel.get("body")),
            "pagina": str(rel.get("html_url") or URL_RELEASES_WEB),
            "url": (asset or {}).get("browser_download_url"),
            "size": int((asset or {}).get("size") or 0),
            "sha256": digest.split(":", 1)[1] if digest.startswith("sha256:") else "",
        }
    except Exception as _err:
        anotar_error("buscar_actualizacion", _err)
        return None

def puede_autoactualizar(info):
    """Solo se reemplaza a sí mismo el .exe compilado, con asset en la release y carpeta con permiso de escritura."""
    return bool(getattr(sys, "frozen", False) and os.name == "nt" and info.get("url")
                and os.access(os.path.dirname(sys.executable), os.W_OK))

def descargar_actualizacion(info, progreso, cancelar):
    """Baja el .exe nuevo a .minecraft\\Pipolauncher\\PipoLauncher.exe.nuevo y lo valida (tamaño, SHA-256 si la
    release lo publica, y que sea un ejecutable). Devuelve la ruta. Lanza InterruptedError si se cancela."""
    os.makedirs(carpeta_pipolauncher, exist_ok=True)
    nuevo = os.path.join(carpeta_pipolauncher, ASSET_EXE + ".nuevo")
    parcial = nuevo + ".part"
    req = urllib.request.Request(info["url"], headers={"User-Agent": UA_LAUNCHER})
    h = hashlib.sha256()
    hecho = 0
    try:
        with abrir_seguro(req, 30) as r, open(parcial, "wb") as f:
            total = int(r.headers.get("Content-Length") or info.get("size") or 0)
            while True:
                if cancelar.is_set():
                    raise InterruptedError()
                bloque = r.read(65536)
                if not bloque:
                    break
                f.write(bloque)
                h.update(bloque)
                hecho += len(bloque)
                progreso(hecho, total)
        if total and hecho != total:
            raise OSError("La descarga quedó incompleta.")
        if info.get("sha256") and h.hexdigest().lower() != info["sha256"]:
            raise OSError("El archivo descargado no coincide con el publicado (SHA-256).")
        with open(parcial, "rb") as f:
            if f.read(2) != b"MZ":
                raise OSError("El archivo descargado no es un ejecutable válido.")
        os.replace(parcial, nuevo)
    except BaseException:
        try:
            os.remove(parcial)
        except OSError as _err:
            anotar_error("descargar_actualizacion", _err)
            pass
        raise
    return nuevo

def aplicar_actualizacion(nuevo):
    """Un .exe no puede pisarse mientras corre: se lanza un .bat que espera a que el launcher cierre, reemplaza
    el .exe y lo vuelve a abrir. Después de llamar a esto hay que cerrar el launcher."""
    viejo = sys.executable
    bat = os.path.join(carpeta_pipolauncher, "actualizar.bat")
    esc = lambda p: p.replace("%", "%%")
    script = (
        "@echo off\r\nchcp 65001 >nul\r\n"
        f'set "VIEJO={esc(viejo)}"\r\nset "NUEVO={esc(nuevo)}"\r\n'
        "for /l %%i in (1,1,90) do (\r\n"
        '  move /y "%NUEVO%" "%VIEJO%" >nul 2>&1\r\n'
        '  if not exist "%NUEVO%" goto listo\r\n'
        "  ping -n 2 127.0.0.1 >nul\r\n"   # 'timeout' falla con la entrada redirigida
        ")\r\nexit /b 1\r\n"
        ':listo\r\nstart "" "%VIEJO%"\r\n'
        '(goto) 2>nul & del "%~f0"\r\n'
    )
    with open(bat, "w", encoding="utf-8", newline="") as f:
        f.write(script)
    # El .exe nuevo no debe heredar las variables internas de PyInstaller del proceso viejo (apuntan a una
    # carpeta temporal que se borra al cerrar): sin esto, a veces arranca roto.
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI") and k != "_MEIPASS2"}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    # Ventana oculta: CREATE_NO_WINDOW se ignora si se combina con DETACHED_PROCESS (cmd abría una consola visible),
    # así que se usa solo y, por las dudas, también SW_HIDE.
    oculto = subprocess.STARTUPINFO()
    oculto.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    oculto.wShowWindow = 0  # SW_HIDE
    subprocess.Popen(["cmd.exe", "/c", bat], env=env, close_fds=True, startupinfo=oculto,
                     creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

# ---------------------------------------------------------------------------
# INSTALADOR / ACTUALIZADOR (.minecraft: versiones, librerías, assets y Java)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# MANIFIESTO DE MOJANG + LISTA COMPLETA DE VERSIONES
# ---------------------------------------------------------------------------
def _leer_json_version(vid):
    with open(os.path.join(carpeta_versiones, vid, vid + ".json"), "r", encoding="utf-8") as f:
        return json.load(f)

def leer_manifiesto_cache():
    """Última copia guardada del manifiesto (para mostrar la lista sin internet)."""
    try:
        with open(ruta_manifiesto, "r", encoding="utf-8") as f:
            m = json.load(f)
        return m if isinstance(m.get("versions"), list) else None
    except Exception as _err:
        anotar_error("leer_manifiesto_cache", _err)
        return None

def guardar_manifiesto_cache(m):
    try:
        os.makedirs(carpeta_pipolauncher, exist_ok=True)
        tmp = ruta_manifiesto + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(m, f)
        os.replace(tmp, ruta_manifiesto)
    except OSError as _err:
        anotar_error("guardar_manifiesto_cache", _err)
        pass

def pedir_manifiesto(timeout=8):
    """Una consulta rápida a Mojang (para la ventana principal). None si no hay conexión."""
    try:
        m = json.loads(http_get(URL_MANIFIESTO, timeout, accept="application/json").decode("utf-8"))
        if not isinstance(m.get("versions"), list):
            return None
        guardar_manifiesto_cache(m)
        return m
    except Exception as _err:
        anotar_error("pedir_manifiesto", _err)
        return None

def esta_instalada(vid):
    """Una versión vanilla cuenta como instalada cuando están su .json y su .jar.
    El instalador baja el .jar AL FINAL, así que si el .jar existe es porque todo lo demás ya llegó."""
    return (os.path.isfile(os.path.join(carpeta_versiones, vid, vid + ".json"))
            and os.path.isfile(os.path.join(carpeta_versiones, vid, vid + ".jar")))

def raiz_de(vid):
    """Sigue 'inheritsFrom' hasta la versión vanilla de la que parte (Forge, Fabric...)."""
    for _ in range(5):
        try:
            padre = _leer_json_version(vid).get("inheritsFrom")
        except Exception:
            return vid
        if not padre:
            return vid
        vid = padre
    return vid

# ---------------------------------------------------------------------------
# INSTALADOR (.minecraft: versiones, librerías, assets y Java)
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# launcher_profiles.json: los instaladores de Forge, Fabric, NeoForge... se niegan a instalar si no existe
# ---------------------------------------------------------------------------
def asegurar_launcher_profiles():
    """Crea .minecraft\\launcher_profiles.json si falta (o lo repara si está dañado). Si ya existe y es válido
    no se toca nada de lo que tenga (perfiles de otros launchers incluidos): solo se completan claves que falten."""
    por_defecto = {
        "profiles": {},
        "settings": {"crashAssistance": False, "enableAdvanced": False, "enableAnalytics": False,
                     "enableHistorical": False, "enableReleases": True, "enableSnapshots": False,
                     "keepLauncherOpen": False, "profileSorting": "ByLastPlayed", "showGameLog": False,
                     "showMenu": False, "soundOn": False},
        "launcherVersion": {"format": 21, "name": "PipoLauncher", "profilesFormat": 2},
        "authenticationDatabase": {},
        "version": 3,
    }
    try:
        os.makedirs(carpeta_minecraft, exist_ok=True)
        existe = os.path.isfile(ruta_profiles)
        data = {}
        if existe:
            try:
                with open(ruta_profiles, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                data = None
            if not isinstance(data, dict):  # dañado: se guarda una copia y se rehace
                try:
                    os.replace(ruta_profiles, ruta_profiles + ".bak")
                except OSError as _err:
                    anotar_error("asegurar_launcher_profiles", _err)
                    pass
                data = {}
        cambio = not existe
        for clave, valor in por_defecto.items():
            if not isinstance(data.get(clave), type(valor)):
                data[clave] = valor
                cambio = True
        if cambio:
            tmp = ruta_profiles + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, ruta_profiles)
        return True
    except OSError as _err:
        anotar_error("asegurar_launcher_profiles", _err)
        return False

# ---------------------------------------------------------------------------
# JAVA LOCAL (el de la PC, no el de los runtimes de Mojang): lo necesitan los instaladores de mods
# ---------------------------------------------------------------------------
# Versiones de Temurin (Adoptium) disponibles para Windows según arquitectura, de la más nueva a la más vieja.
JAVA_PC_DISPONIBLE = {"x64": (25, 21, 17, 11, 8), "aarch64": (25, 21, 17), "x32": (21, 17, 11, 8)}

def version_java_de(exe):
    """Versión mayor de un java.exe, ejecutándolo de verdad. None si no existe o no funciona."""
    try:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        r = subprocess.run([exe, "-version"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=20, creationflags=flags, stdin=subprocess.DEVNULL)
    except Exception as _err:
        anotar_error("version_java_de", _err)
        return None
    m = re.search(r'version "(\d+)(?:\.(\d+))?', (r.stderr or "") + (r.stdout or ""))
    if r.returncode != 0 or not m:
        return None
    mayor = int(m.group(1))
    return int(m.group(2) or 0) if mayor == 1 else mayor  # "1.8.0_x" => Java 8

def buscar_java_sistema():
    """Busca un Java que ya funcione en la PC (JAVA_HOME, PATH, registro, carpetas habituales y el que instala
    el propio launcher). Devuelve (ruta de java.exe, versión mayor) o None. Sirve cualquier Java 8 o superior."""
    cand = []
    jh = os.getenv("JAVA_HOME")
    if jh:
        cand.append(os.path.join(jh, "bin", "java.exe"))
    en_path = shutil.which("java")
    if en_path:
        cand.append(en_path)
    try:
        import winreg
        for clave in (r"SOFTWARE\JavaSoft\JDK", r"SOFTWARE\JavaSoft\Java Runtime Environment", r"SOFTWARE\JavaSoft\JRE"):
            for vista in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, clave, 0, winreg.KEY_READ | vista) as k:
                        ver = winreg.QueryValueEx(k, "CurrentVersion")[0]
                        with winreg.OpenKey(k, ver) as kv:
                            cand.append(os.path.join(winreg.QueryValueEx(kv, "JavaHome")[0], "bin", "java.exe"))
                except OSError as _err:
                    anotar_error("buscar_java_sistema", _err)
                    continue
    except ImportError as _err:
        anotar_error("buscar_java_sistema", _err)
        pass
    raices = [os.getenv("ProgramFiles"), os.getenv("ProgramW6432"), os.getenv("ProgramFiles(x86)"),
              os.path.join(carpeta_local, "Programs") if carpeta_local else None]
    marcas = ("java", "jdk", "jre", "temurin", "adoptium", "zulu", "corretto", "semeru", "microsoft",
              "openjdk", "bellsoft", "liberica")
    for raiz in filter(None, raices):
        try:
            nivel1 = os.listdir(raiz)
        except OSError as _err:
            anotar_error("buscar_java_sistema", _err)
            continue
        for n1 in nivel1:
            if not any(m in n1.lower() for m in marcas):
                continue
            p1 = os.path.join(raiz, n1)
            cand.append(os.path.join(p1, "bin", "java.exe"))
            try:
                for n2 in os.listdir(p1):
                    cand.append(os.path.join(p1, n2, "bin", "java.exe"))
            except OSError as _err:
                anotar_error("buscar_java_sistema", _err)
                pass
    try:  # el que instala el propio PipoLauncher
        for n in os.listdir(carpeta_java_local):
            cand.append(os.path.join(carpeta_java_local, n, "bin", "java.exe"))
    except OSError as _err:
        anotar_error("buscar_java_sistema", _err)
        pass

    vistos = set()
    for exe in cand:
        clave = os.path.normcase(os.path.abspath(exe))
        if clave in vistos or not os.path.isfile(exe):
            continue
        vistos.add(clave)
        mayor = version_java_de(exe)
        if mayor and mayor >= 8:
            return exe, mayor
    return None

def arch_windows():
    """Arquitectura REAL del equipo en el vocabulario de Adoptium (x64 / aarch64 / x32), aunque Python sea de 32 bits."""
    a = (os.getenv("PROCESSOR_ARCHITEW6432") or os.getenv("PROCESSOR_ARCHITECTURE") or platform.machine()).lower()
    if a in ("amd64", "x86_64"):
        return "x64"
    if a in ("arm64", "aarch64"):
        return "aarch64"
    return "x32"

def java_candidatos():
    """(arquitectura, [versiones de Java a probar, de la mejor a la más conservadora]) según el hardware y la
    versión de Windows: Java 25/21 piden Windows 10+, Java 17 Windows 8.1+, Java 11 Windows 7+."""
    arch = arch_windows()
    try:
        w = sys.getwindowsversion()
        ver = (w.major, w.minor)
    except AttributeError:
        ver = (10, 0)
    tope = 99 if ver >= (10, 0) else 17 if ver >= (6, 3) else 11 if ver >= (6, 1) else 8
    return arch, [v for v in JAVA_PC_DISPONIBLE.get(arch, (17, 11, 8)) if v <= tope] or [8]

def registrar_java_usuario(java_exe):
    """Deja el Java instalado por el launcher usable desde Windows SIN permisos de administrador (solo el usuario
    actual): JAVA_HOME y PATH, y la apertura de archivos .jar (doble clic al instalador de Forge) si ningún otro
    programa la tiene. Es 'mejor esfuerzo': si algo falla, el Java queda instalado igual."""
    try:
        import winreg
    except ImportError as _err:
        anotar_error("registrar_java_usuario", _err)
        return
    try:
        bin_dir = os.path.dirname(java_exe)
        home = os.path.dirname(bin_dir)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0,
                            winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            try:
                path_actual = winreg.QueryValueEx(k, "Path")[0]
            except OSError:
                path_actual = ""
            if os.path.normcase(bin_dir) not in [os.path.normcase(p.strip()) for p in path_actual.split(";")]:
                nuevo = (path_actual.rstrip(";") + ";" if path_actual else "") + bin_dir
                winreg.SetValueEx(k, "Path", 0, winreg.REG_EXPAND_SZ, nuevo)
            try:
                winreg.QueryValueEx(k, "JAVA_HOME")
            except OSError:
                winreg.SetValueEx(k, "JAVA_HOME", 0, winreg.REG_SZ, home)
        try:  # avisar a Windows para que las ventanas nuevas lean las variables
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, "Environment", 2, 5000, None)
        except Exception as _err:
            anotar_error("registrar_java_usuario", _err)
            pass
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, ".jar"))
        except OSError:  # nadie abre .jar todavía: se asocia al Java del launcher
            javaw = os.path.join(bin_dir, "javaw.exe")
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\.jar") as k:
                winreg.SetValue(k, "", winreg.REG_SZ, "jarfile")
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\jarfile\shell\open\command") as k:
                winreg.SetValue(k, "", winreg.REG_SZ, f'"{javaw}" -jar "%1" %*')
            try:
                ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
            except Exception as _err:
                anotar_error("registrar_java_usuario", _err)
                pass
    except OSError as _err:
        anotar_error("registrar_java_usuario", _err)
        pass

class Cancelado(Exception):
    pass

class ErrorRed(Exception):
    def __init__(self, url="", causa=None):
        super().__init__(url)
        self.causa = causa   # el error técnico original (para explicarlo con explicar_error)

class ErrorVersion(Exception):
    pass

def marca_java(comp):
    """Archivo que el launcher deja cuando termina de instalar un runtime (así no vuelve a revisarlo por red)."""
    return os.path.join(carpeta_minecraft, "runtime", comp, PLATAFORMA_JAVA, comp + ".pipolauncher")

def java_completo(comp):
    return os.path.isfile(rutas_java(comp)[0]) or os.path.isfile(marca_java(comp))

def _marcar_java(comp):
    try:
        os.makedirs(os.path.dirname(marca_java(comp)), exist_ok=True)
        open(marca_java(comp), "w").close()
    except OSError as _err:
        anotar_error("_marcar_java", _err)
        pass

class Instalador:
    """Descarga lo que falta desde los servidores de Mojang. Corre en un hilo: la interfaz consulta
    snapshot() para mostrar el avance. Los archivos que ya existen (librerías, assets y Java
    compartidos entre versiones) se saltean solos."""

    def __init__(self):
        self._cancelar = threading.Event()
        self._lock = threading.Lock()
        self._titulo = ""
        self._detalle = ""
        self._total_archivos = 0
        self._total_bytes = 0
        self._hechos = 0
        self._exitos = 0
        self._bytes = 0
        self._muestras = []   # (momento, bytes) para calcular velocidad y tiempo restante
        self._fallidos = []
        self._motivos = {}   # destino -> por qué falló la descarga (para mostrárselo al jugador)
        self._log_limpio = False

    # ----- estado para la interfaz -----
    def cancelar(self):
        self._cancelar.set()

    def _fase(self, titulo, detalle=""):
        with self._lock:
            self._titulo, self._detalle = titulo, detalle

    def snapshot(self):
        with self._lock:
            s = {"titulo": self._titulo, "detalle": self._detalle, "frac": None}
            if self._total_archivos:
                s["frac"] = min(1.0, self._bytes / self._total_bytes) if self._total_bytes else 0.0
                det = (f"{self._hechos} de {self._total_archivos} archivos  ·  "
                       f"{self._bytes / 1048576:.0f} de {self._total_bytes / 1048576:.0f} MB")
                # velocidad: promedio de los últimos ~4 s (muestras tomadas en cada consulta de la interfaz)
                ahora = time.monotonic()
                m = self._muestras
                if m and self._bytes < m[-1][1]:   # empezó otra fase: se reinicia la medición
                    m.clear()
                if not m or m[-1][1] != self._bytes or ahora - m[-1][0] >= 0.5:
                    m.append((ahora, self._bytes))
                while len(m) > 2 and ahora - m[0][0] > 4:
                    m.pop(0)
                vel = eta = None
                if len(m) >= 2 and m[-1][0] - m[0][0] >= 0.5:
                    vel = max(0.0, (m[-1][1] - m[0][1]) / (m[-1][0] - m[0][0]))
                if vel and vel > 1024 and self._total_bytes > self._bytes:
                    eta = (self._total_bytes - self._bytes) / vel
                if vel and vel > 1024:
                    det += f"  ·  {vel / 1048576:.1f} MB/s".replace(".", ",")
                    if eta is not None:
                        det += f"  ·  {fmt_tiempo(eta)}"
                s["vel"], s["eta"] = vel, eta
                s["detalle"] = det
            return s

    def _log(self, msg):
        try:
            os.makedirs(carpeta_logs, exist_ok=True)
            with open(os.path.join(carpeta_logs, "instalador.log"), "a", encoding="utf-8") as f:
                f.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")
        except OSError as _err:
            anotar_error("Instalador._log", _err)
            pass

    # ----- red -----
    def _json(self, url):
        try:
            return json.loads(http_get(url, 20, 3, self._cancelar.is_set, accept="application/json",
                                       log=self._log).decode("utf-8"))
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise ErrorRed(url, causa=e)

    def obtener_manifiesto(self):
        """Manifiesto actual de Mojang; si no hay internet, la última copia guardada."""
        try:
            m = self._json(URL_MANIFIESTO)
            guardar_manifiesto_cache(m)
            return m
        except ErrorRed:
            m = leer_manifiesto_cache()
            if m:
                self._log("Sin conexión: se usa la copia guardada del manifiesto")
                return m
            raise

    def _descargar(self, url, destino, sha1=None, size=0, contar=False, algo="sha1", ua=None):
        """Descarga a un .part, verifica el hash (SHA1 por defecto) y recién ahí lo mueve a su lugar definitivo."""
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        tmp = destino + ".part"
        ultimo_error = None
        for intento in range(3):
            local = 0
            try:
                h = hashlib.new(algo)
                req = urllib.request.Request(url, headers={"User-Agent": ua or UA_LAUNCHER})
                with abrir_seguro(req, 30, sin_verificar_ok=bool(sha1) and url_mod_valida(url)) as r, open(tmp, "wb") as f:
                    while True:
                        if self._cancelar.is_set():
                            raise Cancelado()
                        bloque = r.read(65536)
                        if not bloque:
                            break
                        f.write(bloque)
                        h.update(bloque)
                        local += len(bloque)
                        if contar:
                            with self._lock:
                                self._bytes += len(bloque)
                if sha1 and h.hexdigest().lower() != sha1.lower():
                    raise OSError("el SHA1 no coincide")
                os.replace(tmp, destino)
                return
            except Cancelado:
                self._borrar(tmp)
                raise
            except Exception as e:
                ultimo_error = e
                self._borrar(tmp)
                if contar:
                    with self._lock:
                        self._bytes -= local
                time.sleep(1)
        self._motivos[destino] = str(ultimo_error)[:120]
        raise OSError(f"{url}: {ultimo_error}")

    @staticmethod
    def _borrar(ruta):
        try:
            os.remove(ruta)
        except OSError as _err:
            anotar_error("Instalador._borrar", _err)
            pass

    def _bajar(self, tarea):
        url, destino, sha1, size = tarea
        try:
            ua = UA_MODRINTH if url_mod_valida(url) else UA_LAUNCHER
            self._descargar(url, destino, sha1, size, contar=True, ua=ua)
            with self._lock:
                self._hechos += 1
                self._exitos += 1
        except Cancelado:
            raise
        except Exception as e:
            self._log(f"No se pudo descargar {destino}: {e}")
            with self._lock:
                self._hechos += 1
                self._fallidos.append(destino)

    def _descargar_grupo(self, titulo, tareas):
        self._fase(titulo)
        ex = ThreadPoolExecutor(max_workers=HILOS_DESCARGA)
        try:
            futuros = [ex.submit(self._bajar, t) for t in tareas]
            for fut in as_completed(futuros):
                fut.result()  # re-lanza Cancelado si corresponde
        except BaseException:
            self._cancelar.set()
            ex.shutdown(wait=False, cancel_futures=True)
            raise
        ex.shutdown(wait=True)

    # ----- análisis -----
    @staticmethod
    def _ok(destino, size):
        try:
            return os.path.getsize(destino) == size if size else os.path.isfile(destino)
        except OSError as _err:
            anotar_error("Instalador._ok", _err)
            return False

    def _agregar(self, tareas, url, destino, sha1, size):
        if destino not in tareas and not self._ok(destino, size):
            tareas[destino] = (url, destino, sha1, size)

    def _asegurar_json(self, vid, en_manifiesto, nivel=0):
        """Garantiza que exista el .json de la versión (y el de su versión base, si hereda)."""
        ruta = os.path.join(carpeta_versiones, vid, vid + ".json")
        try:
            data = _leer_json_version(vid)
        except (OSError, ValueError):
            data = None
        if data is None:
            info = en_manifiesto.get(vid)
            if not info:
                return False  # versión modificada/desconocida: no hay de dónde bajarla
            try:
                self._descargar(info["url"], ruta, info.get("sha1"))
                data = _leer_json_version(vid)
            except Cancelado:
                raise
            except Exception as e:
                self._log(f"No se pudo obtener el json de {vid}: {e}")
                return False
        padre = data.get("inheritsFrom")
        if padre and nivel < 5:
            self._asegurar_json(padre, en_manifiesto, nivel + 1)
        return True

    def _plan_version(self, data, libs, jars, assets, copias, indices_vistos, java_necesario):
        # .jar del cliente (de la versión y de su base). Se baja AL FINAL: es la marca de "instalada".
        for v in data["_cadena"]:
            try:
                raw = _leer_json_version(v)
            except Exception as _err:
                anotar_error("Instalador._plan_version", _err)
                continue
            cl = (raw.get("downloads") or {}).get("client")
            if cl and cl.get("url"):
                self._agregar(jars, cl["url"], os.path.join(carpeta_versiones, v, v + ".jar"),
                              cl.get("sha1"), cl.get("size", 0))

        # librerías
        for lib in data.get("libraries", []):
            if not permitido(lib.get("rules")):
                continue
            dl = lib.get("downloads") or {}
            nat = lib.get("natives")
            if nat:  # formato viejo: jar de natives aparte
                clasif = nat.get("windows")
                if not clasif:
                    continue
                clasif = clasif.replace("${arch}", "64")
                info = (dl.get("classifiers") or {}).get(clasif)
                destino = ruta_lib(lib, clasif)
            else:
                info = dl.get("artifact")
                destino = ruta_lib(lib)
            if info and info.get("url"):
                self._agregar(libs, info["url"], destino, info.get("sha1"), info.get("size", 0))
            elif not info and lib.get("url"):  # estilo Maven (Fabric, Quilt...)
                rel = os.path.relpath(destino, carpeta_libs).replace(os.sep, "/")
                self._agregar(libs, lib["url"].rstrip("/") + "/" + rel, destino,
                              lib.get("sha1"), lib.get("size", 0))

        # índice de assets y sus objetos
        ai = data.get("assetIndex")
        if ai and ai.get("id") and ai["id"] not in indices_vistos:
            indices_vistos.add(ai["id"])
            ruta_idx = os.path.join(carpeta_assets, "indexes", ai["id"] + ".json")
            idx = None
            if self._ok(ruta_idx, ai.get("size", 0)):
                try:
                    with open(ruta_idx, "r", encoding="utf-8") as f:
                        idx = json.load(f)
                except (OSError, ValueError):
                    idx = None
            if idx is None:
                self._descargar(ai["url"], ruta_idx, ai.get("sha1"))
                with open(ruta_idx, "r", encoding="utf-8") as f:
                    idx = json.load(f)
            objetos = idx.get("objects", {})
            for obj in objetos.values():
                h = obj["hash"]
                self._agregar(assets, URL_ASSETS + h[:2] + "/" + h,
                              os.path.join(carpeta_assets, "objects", h[:2], h), h, obj.get("size", 0))
            if idx.get("map_to_resources"):
                copias.append((os.path.join(carpeta_minecraft, "resources"), objetos))
            elif idx.get("virtual"):
                copias.append((os.path.join(carpeta_assets, "virtual", ai["id"]), objetos))

        comp, mayor = java_requerido(data)
        java_necesario[comp] = mayor

    def _copiar_virtuales(self, copias):
        """Versiones viejas (<=1.7) leen los sonidos con su nombre real, no por hash."""
        for base, objetos in copias:
            for nombre, obj in objetos.items():
                if self._cancelar.is_set():
                    raise Cancelado()
                h = obj["hash"]
                origen = os.path.join(carpeta_assets, "objects", h[:2], h)
                destino = os.path.join(base, *nombre.split("/"))
                if os.path.isfile(origen) and not self._ok(destino, obj.get("size", 0)):
                    os.makedirs(os.path.dirname(destino), exist_ok=True)
                    shutil.copyfile(origen, destino)

    def _plan_java(self, comp, catalogo):
        """Tareas para instalar un runtime de Java; None si el catálogo de Mojang no lo ofrece."""
        if not catalogo.get(comp):
            return None
        man = self._json(catalogo[comp][0]["manifest"]["url"])
        base = os.path.join(carpeta_minecraft, "runtime", comp, PLATAFORMA_JAVA, comp)
        tareas = {}
        for ruta, f in (man.get("files") or {}).items():
            raw = (f.get("downloads") or {}).get("raw")
            if f.get("type") == "file" and raw:
                self._agregar(tareas, raw["url"], os.path.join(base, *ruta.split("/")),
                              raw.get("sha1"), raw.get("size", 0))
        return list(tareas.values())

    # ----- Java de la PC (para instaladores de Forge, etc.) -----
    def _instalar_java_local(self, mayor, arch):
        """Baja Temurin 'mayor' (JRE; si no hay, JDK) y lo deja en .minecraft\\Pipolauncher\\java\\java-<mayor>.
        Devuelve la ruta de java.exe, ya probado. Lanza excepción si no se puede (el llamador baja de versión)."""
        self._fase(f"Preparando Java {mayor}", "Consultando Eclipse Temurin…")
        paquete = None
        for tipo in ("jre", "jdk"):
            lista = self._json(f"{URL_ADOPTIUM}/assets/latest/{mayor}/hotspot?architecture={arch}"
                               f"&image_type={tipo}&os=windows&vendor=eclipse")
            if isinstance(lista, list) and lista:
                pkg = lista[0]["binary"]["package"]
                if str(pkg.get("name", "")).lower().endswith(".zip"):
                    paquete = pkg
                    break
        if not paquete:
            raise ErrorVersion(f"No hay un paquete de Java {mayor} para {arch}")

        destino = os.path.join(carpeta_java_local, f"java-{mayor}")
        tmp = destino + ".tmp"
        zip_ruta = os.path.join(carpeta_java_local, f"temurin-{mayor}.zip")
        with self._lock:
            self._total_archivos, self._total_bytes = 1, max(paquete.get("size", 0), 1)
            self._hechos = self._bytes = 0
        try:
            self._fase(f"Descargando Java {mayor}")
            self._descargar(paquete["link"], zip_ruta, paquete.get("checksum"), paquete.get("size", 0),
                            contar=True, algo="sha256")
            self._fase(f"Instalando Java {mayor}", "Extrayendo archivos…")
            shutil.rmtree(tmp, ignore_errors=True)
            shutil.rmtree(destino, ignore_errors=True)
            with zipfile.ZipFile(zip_ruta) as z:
                z.extractall(tmp)
            raiz = next((os.path.join(tmp, n) for n in os.listdir(tmp)
                         if os.path.isfile(os.path.join(tmp, n, "bin", "java.exe"))), None)
            if raiz is None:
                raise ErrorVersion("El paquete de Java descargado no tiene java.exe")
            os.replace(raiz, destino)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            self._borrar(zip_ruta)
        exe = os.path.join(destino, "bin", "java.exe")
        if version_java_de(exe) is None:  # bajó bien pero no corre en este equipo => se prueba una versión menor
            shutil.rmtree(destino, ignore_errors=True)
            raise ErrorVersion(f"Java {mayor} no funciona en este equipo")
        return exe

    def asegurar_java_local(self):
        """Si la PC ya tiene un Java que funciona, no hace nada más. Si no, instala el mejor Java disponible para
        su hardware y su Windows (empezando por el más nuevo, p. ej. 25) y baja de versión si algo falla.
        Devuelve {'ruta', 'mayor', 'origen': 'sistema' | 'instalado'} o None si no se pudo instalar ninguno."""
        self._fase("Revisando Java del sistema", "Buscando Java en tu PC…")
        hallado = buscar_java_sistema()
        if self._cancelar.is_set():
            raise Cancelado()
        if hallado:
            self._log(f"Java local detectado: {hallado[0]} (Java {hallado[1]})")
            return {"ruta": hallado[0], "mayor": hallado[1], "origen": "sistema"}
        arch, versiones = java_candidatos()
        self._log(f"La PC no tiene Java. Arquitectura {arch}; se probará: {', '.join(map(str, versiones))}")
        for mayor in versiones:
            try:
                exe = self._instalar_java_local(mayor, arch)
            except Cancelado:
                raise
            except Exception as e:
                self._log(f"No se pudo instalar Java {mayor}: {e}. Se prueba con una versión anterior.")
                continue
            registrar_java_usuario(exe)
            self._log(f"Java {mayor} instalado en {exe}")
            return {"ruta": exe, "mayor": mayor, "origen": "instalado"}
        self._log("No se pudo instalar ninguna versión de Java en la PC")
        return None

    # ----- cargadores de mods (Forge / Fabric) -----
    def _instalar_fabric(self, loader):
        """Fabric no necesita instalador: Fabric Meta entrega el .json de la versión ya armado. Las librerías las
        baja después ejecutar() (están en formato Maven). Devuelve el id de la versión instalada."""
        self._fase("Instalando Fabric", f"Fabric Loader {loader['version']} para Minecraft {loader['mc']}…")
        url = (f"{URL_FABRIC_META}/versions/loader/{urllib.parse.quote(loader['mc'])}/"
               f"{urllib.parse.quote(loader['version'])}/profile/json")
        data = self._json(url)
        vid = str(data.get("id") or "")
        if not vid or not data.get("mainClass"):
            raise ErrorVersion("Fabric devolvió una versión incompleta.")
        os.makedirs(os.path.join(carpeta_versiones, vid), exist_ok=True)
        guardar_json_atomico(os.path.join(carpeta_versiones, vid, vid + ".json"), data)
        self._log(f"Fabric instalado: {vid}")
        return vid

    def _java_para_instalador(self, mc):
        """java.exe con el que correr el instalador de Forge: el de la PC si es suficientemente nuevo para ese
        Minecraft; si no, el runtime que Mojang usa para esa versión (ya instalado por ejecutar)."""
        java = self.asegurar_java_local()
        try:
            comp, mayor = java_requerido(cargar_version(mc))
        except Exception:
            comp, mayor = "jre-legacy", 8
        if java and java["mayor"] >= mayor:
            return java["ruta"]
        for p in rutas_java(comp):
            exe = os.path.join(os.path.dirname(p), "java.exe")
            if os.path.isfile(exe):
                return exe
        return java["ruta"] if java else None

    def _instalar_forge(self, loader):
        """Baja el instalador oficial de Forge y lo corre en modo cliente sobre .minecraft (sin ventana).
        Necesita el Minecraft base ya instalado. Devuelve el id de la versión que creó."""
        full, mc = loader["version"], loader["mc"]
        self._fase("Instalando Forge", "Buscando Java…")
        exe = self._java_para_instalador(mc)
        if not exe:
            raise ErrorVersion("Forge necesita Java para instalarse y no se encontró ninguno.")
        base = f"{URL_FORGE_MAVEN}/{urllib.parse.quote(full)}/forge-{urllib.parse.quote(full)}-installer.jar"
        tmp = os.path.join(carpeta_pipolauncher, "tmp_forge")
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp, exist_ok=True)
        jar = os.path.join(tmp, f"forge-{full}-installer.jar")
        antes = set(os.listdir(carpeta_versiones))
        try:
            sha1 = None
            try:  # el maven publica el SHA1 junto al archivo: si se puede leer, se verifica la descarga
                sha1 = _pedir(base + ".sha1", 15).decode("ascii", "replace").split()[0]
            except Exception as _err:
                anotar_error("Instalador._instalar_forge", _err)
                pass
            self._fase(f"Descargando Forge {full}", "Instalador oficial…")
            self._descargar(base, jar, sha1=sha1)
            self._fase(f"Instalando Forge {full}", "Esto puede tardar un par de minutos…")
            cmd = [exe, "-Djava.awt.headless=true", "-jar", jar, "--installClient", carpeta_minecraft]
            self._log("Instalador de Forge: " + subprocess.list2cmdline(cmd))
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            proc = subprocess.Popen(cmd, cwd=tmp, creationflags=flags, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
            cola = []

            def leer():
                for linea in proc.stdout:
                    linea = linea.rstrip()
                    if linea:
                        cola.append(linea)
                        self._log("[forge] " + linea)
                        self._fase(f"Instalando Forge {full}", linea[:70])
            hilo = threading.Thread(target=leer, daemon=True)
            hilo.start()
            limite = time.time() + 1500
            while True:
                try:
                    codigo = proc.wait(timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    if self._cancelar.is_set():
                        proc.kill()
                        raise Cancelado()
                    if time.time() > limite:
                        proc.kill()
                        raise ErrorVersion("El instalador de Forge tardó demasiado y se detuvo.")
            hilo.join(timeout=5)
            if codigo != 0:
                raise ErrorVersion("El instalador de Forge falló (código %s).\n%s" % (codigo, "\n".join(cola[-4:])))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        corto = full.split("-", 1)[1].split("-")[0]   # '47.4.10': el número de build, para reconocer la carpeta creada

        def listo(d):
            return os.path.isfile(os.path.join(carpeta_versiones, d, d + ".json"))
        nuevos = [d for d in os.listdir(carpeta_versiones) if d not in antes and listo(d)]
        candidatos = nuevos or [d for d in os.listdir(carpeta_versiones)
                                if listo(d) and corto in d and "forge" in d.lower()]
        if not candidatos:
            raise ErrorVersion("El instalador de Forge terminó, pero no se encontró la versión instalada.")
        vid = next((d for d in candidatos if corto in d), candidatos[0])
        self._log(f"Forge instalado: {vid}")
        return vid

    def instalar_version(self, vid, loader=None):
        """Deja lista una versión para jugar (como ejecutar(vids=[vid], estricto=True)). Si es de un cargador de
        mods que todavía no está instalado ('loader' = {'tipo','mc','version'}), lo instala primero.
        Devuelve el mismo dict que ejecutar() más 'id_final' (el id real de la versión: Forge a veces nombra distinto)."""
        if not loader or os.path.isfile(os.path.join(carpeta_versiones, vid, vid + ".json")):
            res = self.ejecutar(vids=[vid], estricto=True)
            res["id_final"] = vid
            return res
        tipo = loader.get("tipo")
        instaladores = {"forge": self._instalar_forge, "fabric": self._instalar_fabric}
        if tipo not in instaladores:
            raise ErrorVersion(f"Cargador de mods desconocido: {tipo}")
        if tipo == "forge":  # el instalador de Forge exige el Minecraft base completo (json + jar + Java)
            res = self.ejecutar(vids=[loader["mc"]], estricto=True)
            if res["errores"]:
                res["id_final"] = vid
                return res
        with self._lock:  # barra indeterminada mientras se instala el cargador (ejecutar() reinicia el conteo solo)
            self._total_archivos = self._total_bytes = self._hechos = self._exitos = self._bytes = 0
        id_final = instaladores[tipo](loader)
        res = self.ejecutar(vids=[id_final], estricto=True)
        res["id_final"] = id_final
        return res

    # ----- modpacks -----
    def publicar_modpack(self, pid, nombre=None, nuevo=False):
        """Lee los mods del perfil, los identifica en Modrinth y publica la lista en el servidor de modpacks
        (nuevo=True crea el modpack y su código; si no, actualiza el que ya es del perfil). Guarda el resultado en el
        perfil. Devuelve {'codigo', 'rev', 'omitidos': [mods que Modrinth no conoce], 'incluidos': n}."""
        perfil = leer_perfil(pid)
        if not perfil:
            raise ErrorModpack("El perfil no existe o está dañado.")
        mp = perfil.get("modpack") or {}
        if not nuevo and mp.get("rol") != "creador":
            raise ErrorModpack("Este perfil no es el creador de un modpack.")
        self._fase("Modpack", "Leyendo los mods del perfil…")
        mods = [m for m in listar_mods(carpeta_mods(perfil)) if m["activo"]]
        with self._lock:
            self._total_archivos, self._hechos = len(mods), 0
            self._total_bytes, self._bytes = max(sum(m["tam"] for m in mods), 1), 0
            self._fallidos = []

        def avance(m):
            with self._lock:
                self._hechos += 1
                self._bytes += m["tam"]
            self._fase("Analizando mods", m["nombre"])
        nombre = " ".join(str(nombre or mp.get("nombre") or perfil["nombre"]).split())[:80] or "Modpack"
        self._fase("Analizando mods", "")
        manifiesto, publicado = armar_manifiesto(perfil, mods, nombre, self._cancelar.is_set, avance)
        with self._lock:   # barra indeterminada para el resto
            self._total_archivos = self._total_bytes = self._hechos = self._bytes = 0
        if self._cancelar.is_set():
            raise Cancelado()
        self._fase("Modpack", "Publicando el modpack…")
        if nuevo:
            r = api_modpack("POST", "/pack", {"manifiesto": manifiesto})
            codigo, clave = normalizar_codigo(r.get("codigo")), str(r.get("clave") or "")
            if not codigo or not re.fullmatch(r"[0-9a-f]{32}", clave):
                raise ErrorModpack("El servidor de modpacks devolvió una respuesta inesperada.")
            rev = int(r.get("rev") or 1)
        else:
            codigo = mp["codigo"]
            r = api_modpack("PUT", f"/pack/{codigo}", {"manifiesto": manifiesto}, clave=desproteger(mp["clave"]))
            clave, rev = None, int(r.get("rev") or (mp.get("rev") or 0) + 1)
        nuevo_mp = {"rol": "creador", "codigo": codigo, "nombre": nombre, "rev": rev, "publicado": publicado,
                    "clave": proteger(clave) if clave else mp["clave"]}
        actualizar_perfil(pid, modpack=nuevo_mp)
        self._log(f"Modpack publicado: {codigo} rev {rev} ({len(manifiesto['mods'])} mods, {len(manifiesto['omitidos'])} omitidos)")
        return {"codigo": codigo, "rev": rev, "omitidos": manifiesto["omitidos"], "incluidos": len(manifiesto["mods"])}

    def sincronizar_perfil(self, pid, forzar=False):
        """Deja la carpeta de mods de un perfil conectado a un modpack igual a la versión actual del modpack:
        baja los mods nuevos o actualizados y borra SOLO los que el modpack había puesto y ya no están.
        Devuelve {'estado': 'nada'|'sin_conexion'|'inexistente'|'al_dia'|'actualizado', ...}."""
        perfil = leer_perfil(pid)
        mp = (perfil or {}).get("modpack") or {}
        if mp.get("rol") != "usuario":
            return {"estado": "nada"}
        codigo = mp["codigo"]
        self._fase("Modpack", "Buscando cambios…")
        try:
            info = api_modpack("GET", f"/pack/{codigo}/rev")
            rev, inactivo = int(info.get("rev") or 0), int(info.get("inactivo_dias") or 0)
            carpeta = carpeta_mods(perfil)
            lock = {n: d for n, d in (mp.get("archivos") or {}).items() if archivo_mod_valido(n) and isinstance(d, dict)}
            if not forzar and rev == int(mp.get("rev") or 0) and lock_integro(carpeta, lock):
                return {"estado": "al_dia", "inactivo_dias": inactivo}
            manifiesto = validar_manifiesto(api_modpack("GET", f"/pack/{codigo}").get("manifiesto"))
        except ErrorModpack as e:
            return {"estado": "inexistente" if (e.http == 404 and e.servidor) else "sin_conexion", "mensaje": str(e)}
        os.makedirs(carpeta, exist_ok=True)
        self._fase("Modpack", f"Comparando mods de «{manifiesto['nombre']}»…")
        plan = plan_modpack(manifiesto, carpeta, lock, verificar_hash=True)
        tareas = [(m["url"], destino, m["sha1"], m["size"]) for m, destino in plan["bajar"]]
        with self._lock:
            self._total_archivos, self._hechos, self._exitos, self._bytes = len(tareas), 0, 0, 0
            self._total_bytes = sum(max(t[3], 1) for t in tareas)
            self._fallidos = []
        if tareas:
            self._descargar_grupo("Descargando mods del modpack", tareas)
        def nombre_de(d):
            return os.path.basename(d)[:-len(".disabled")] if d.endswith(".disabled") else os.path.basename(d)
        fallidos = {nombre_de(d) for d in self._fallidos}
        motivos = {nombre_de(d): m for d, m in self._motivos.items() if nombre_de(d) in fallidos}
        borrados = []
        for n in plan["borrar"]:
            self._fase("Quitando mods que ya no están en el modpack", n)
            quitado = False
            for ruta in _variantes(carpeta, n):
                if os.path.isfile(ruta):
                    try:
                        os.remove(ruta)
                        quitado = True
                    except OSError as e:
                        self._log(f"No se pudo borrar {ruta}: {e}")
            if quitado:
                borrados.append(n)
        nuevo_lock = {}
        for m in manifiesto["mods"]:
            if any(os.path.isfile(r) for r in _variantes(carpeta, m["archivo"])):
                nuevo_lock[m["archivo"]] = {"sha1": m["sha1"], "size": m["size"]}
        # lo que no se pudo borrar sigue siendo del modpack: se reintenta la próxima vez
        for n in plan["borrar"]:
            if n not in borrados and n in lock:
                nuevo_lock[n] = lock[n]
        return {"estado": "actualizado", "rev": rev, "manifiesto": manifiesto, "descargados": len(tareas) - len(fallidos),
                "borrados": borrados, "errores": sorted(fallidos), "motivos": motivos, "archivos": nuevo_lock, "iguales": plan["iguales"],
                "inactivo_dias": inactivo}

    # ----- proceso completo -----
    def ejecutar(self, vids=(), java_extra=(), estricto=False, java_local=False):
        """Completa .minecraft para las versiones 'vids' (.json, librerías, assets, Java y .jar) más los
        runtimes de 'java_extra'. Con vids=() solo prepara Java (primer inicio). Con estricto=True
        (descarga de una versión puntual) cualquier problema con la versión lanza una excepción.
        Devuelve {'descargados', 'mb', 'errores', 'java', 'manifiesto'}."""
        try:
            os.makedirs(carpeta_logs, exist_ok=True)
            if not self._log_limpio:  # una instalación con cargador de mods llama a ejecutar() dos veces: un solo log
                open(os.path.join(carpeta_logs, "instalador.log"), "w").close()
                self._log_limpio = True
        except OSError as _err:
            anotar_error("Instalador.ejecutar", _err)
            pass
        with self._lock:  # contadores desde cero en cada pasada
            self._total_archivos = self._total_bytes = self._hechos = self._exitos = self._bytes = 0
            self._fallidos = []
        res = {"descargados": 0, "mb": 0, "errores": [], "java": [], "manifiesto": None, "java_local": None}
        asegurar_launcher_profiles()
        if java_local:  # primero, antes de tocar la red de Mojang: si la PC ya tiene Java no se descarga nada
            try:
                res["java_local"] = self.asegurar_java_local()
            except Cancelado:
                raise
            except Exception:
                self._log("Error al preparar el Java de la PC:\n" + traceback.format_exc())
            finally:
                with self._lock:  # el contador de progreso vuelve a cero para las descargas siguientes
                    self._total_archivos = self._total_bytes = self._hechos = self._exitos = self._bytes = 0
        self._fase("Analizando", "Conectando con los servidores de Mojang…")
        for d in (carpeta_versiones, carpeta_libs, carpeta_assets):
            os.makedirs(d, exist_ok=True)

        manifiesto = self.obtener_manifiesto()
        res["manifiesto"] = manifiesto
        en_manifiesto = {v["id"]: v for v in manifiesto["versions"]}

        # 1) qué le falta a cada versión (json, librerías, assets) y qué Java necesita
        libs, jars, assets, copias, indices, java_necesario = {}, {}, {}, [], set(), {}
        for vid in vids:
            self._fase("Analizando", f"Revisando Minecraft {vid}…")
            if not self._asegurar_json(vid, en_manifiesto):
                if estricto:
                    raise ErrorVersion(f"No se pudo obtener la información de la versión {vid}.")
                self._log(f"Se omite {vid}: no hay json y Mojang no la conoce")
                continue
            try:
                data = cargar_version(vid)
            except Exception as e:
                if estricto:
                    raise ErrorVersion(f"La versión {vid} está dañada o incompleta: {e}")
                self._log(f"Se omite {vid}: {e}")
                continue
            self._plan_version(data, libs, jars, assets, copias, indices, java_necesario)

        # 2) Java: los que pidan las versiones + los precargados. Solo se consulta la red si falta alguno.
        comps = {c: JAVA_MAYOR.get(c) for c in java_extra}
        comps.update(java_necesario)
        grupos_java, catalogo = [], None
        for comp in sorted(comps, key=lambda c: (comps[c] or 99, c)):
            res["java"].append(comps[comp] or comp)
            if java_completo(comp):
                continue
            self._fase("Analizando", f"Revisando Java {comps[comp] or comp}…")
            if catalogo is None:
                catalogo = self._json(URL_JAVA).get(PLATAFORMA_JAVA, {})
            tareas = self._plan_java(comp, catalogo)
            if tareas is None:
                if comp in java_necesario and estricto:
                    raise ErrorVersion(f"Mojang no ofrece Java {comps[comp] or comp} para esta plataforma.")
                res["java"].remove(comps[comp] or comp)
                continue
            if tareas:
                grupos_java.append((f"Instalando Java {comps[comp] or comp}", tareas,
                                    lambda c=comp: _marcar_java(c)))
            else:
                _marcar_java(comp)  # ya estaba todo

        # 3) descargas. El .jar va último y solo si todo lo anterior salió bien.
        grupos = []
        if libs:
            grupos.append(("Descargando librerías", list(libs.values()), None))
        grupos += grupos_java
        if assets:
            grupos.append(("Descargando sonidos, idiomas y recursos", list(assets.values()), None))
        grupo_jar = ("Descargando el juego", list(jars.values()), None) if jars else None
        todos = grupos + ([grupo_jar] if grupo_jar else [])
        with self._lock:
            self._total_archivos = sum(len(g[1]) for g in todos)
            self._total_bytes = sum(max(t[3], 1) for g in todos for t in g[1])

        for titulo, tareas, al_completar in grupos:
            antes = len(self._fallidos)
            self._descargar_grupo(titulo, tareas)
            if al_completar and len(self._fallidos) == antes:
                al_completar()

        if copias:
            self._fase("Preparando recursos del juego", "Ordenando archivos…")
            self._copiar_virtuales(copias)

        if grupo_jar and not self._fallidos:
            self._descargar_grupo(*grupo_jar[:2])

        res["descargados"] = self._exitos
        res["mb"] = round(self._bytes / 1048576)
        res["errores"] = list(self._fallidos)
        res["motivo"] = next(iter(self._motivos.values()), "")   # por qué falló (el primero), para explicárselo al jugador
        return res

# ---------------------------------------------------------------------------
# DISCORD RICH PRESENCE (sin librerías: se habla directo con el Discord de la PC por su canal local)
# ---------------------------------------------------------------------------
def _varint(n):
    out = b""
    while True:
        b = n & 0x7F
        n >>= 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out

def _leer_exacto(s, n):
    datos = b""
    while len(datos) < n:
        t = s.recv(n - len(datos))
        if not t:
            raise ConnectionError("el servidor cerró la conexión")
        datos += t
    return datos

def _leer_varint(s):
    n = 0
    for i in range(5):
        b = _leer_exacto(s, 1)[0]
        n |= (b & 0x7F) << (7 * i)
        if not b & 0x80:
            return n
    raise ValueError("varint demasiado largo")

def _texto_motd(d):
    """El MOTD puede ser texto o un objeto con 'text' y 'extra': se aplana y se sacan los códigos de color (§x)."""
    if isinstance(d, str):
        t = d
    elif isinstance(d, dict):
        t = str(d.get("text", "")) + "".join(_texto_motd(x) for x in d.get("extra", []) if x)
    elif isinstance(d, list):
        t = "".join(_texto_motd(x) for x in d)
    else:
        t = ""
    return re.sub(r"§.", "", t)

def ping_servidor(host, puerto, timeout=3):
    """Server List Ping de Minecraft (el mismo que usa la lista de servidores del juego).
    Devuelve {'online','max','motd'} o lanza OSError/ValueError si el servidor no responde."""
    with socket.create_connection((host, puerto), timeout) as s:
        s.settimeout(timeout)
        hb = host.encode("utf-8")
        h = b"\x00" + _varint(767) + _varint(len(hb)) + hb + struct.pack(">H", puerto) + _varint(1)
        s.sendall(_varint(len(h)) + h + b"\x01\x00")
        total = _leer_varint(s)
        if not 0 < total <= 2_000_000:
            raise ValueError("respuesta inválida")
        datos = _leer_exacto(s, total)
    pos = 0
    while datos[pos] & 0x80:   # id del paquete
        pos += 1
    pos += 1
    n, i = 0, 0
    while True:                # largo del texto JSON
        b = datos[pos]
        pos += 1
        n |= (b & 0x7F) << (7 * i)
        i += 7
        if not b & 0x80:
            break
    info = json.loads(datos[pos:pos + n].decode("utf-8", "replace"))
    jug = info.get("players") or {}
    return {"online": int(jug.get("online", 0)), "max": int(jug.get("max", 0)),
            "motd": _texto_motd(info.get("description")).strip()}

def _nbt_leer(b, pos, tipo):
    """Lector mínimo de NBT (alcanza para servers.dat). Devuelve (valor, nueva_posición)."""
    if tipo == 1:
        return b[pos], pos + 1
    if tipo == 2:
        return struct.unpack(">h", b[pos:pos + 2])[0], pos + 2
    if tipo == 3:
        return struct.unpack(">i", b[pos:pos + 4])[0], pos + 4
    if tipo == 4:
        return struct.unpack(">q", b[pos:pos + 8])[0], pos + 8
    if tipo == 5:
        return struct.unpack(">f", b[pos:pos + 4])[0], pos + 4
    if tipo == 6:
        return struct.unpack(">d", b[pos:pos + 8])[0], pos + 8
    if tipo == 7:
        n = struct.unpack(">i", b[pos:pos + 4])[0]
        return b[pos + 4:pos + 4 + n], pos + 4 + n
    if tipo == 8:
        n = struct.unpack(">H", b[pos:pos + 2])[0]
        return b[pos + 2:pos + 2 + n].decode("utf-8", "replace"), pos + 2 + n
    if tipo == 9:
        t = b[pos]
        n = struct.unpack(">i", b[pos + 1:pos + 5])[0]
        pos += 5
        out = []
        for _ in range(n):
            v, pos = _nbt_leer(b, pos, t)
            out.append(v)
        return out, pos
    if tipo == 10:
        out = {}
        while b[pos] != 0:
            t = b[pos]
            ln = struct.unpack(">H", b[pos + 1:pos + 3])[0]
            nombre = b[pos + 3:pos + 3 + ln].decode("utf-8", "replace")
            out[nombre], pos = _nbt_leer(b, pos + 3 + ln, t)
        return out, pos + 1
    if tipo == 11:
        n = struct.unpack(">i", b[pos:pos + 4])[0]
        return None, pos + 4 + 4 * n
    if tipo == 12:
        n = struct.unpack(">i", b[pos:pos + 4])[0]
        return None, pos + 4 + 8 * n
    raise ValueError(f"tag NBT desconocido: {tipo}")

def servidores_guardados(ruta):
    """[(nombre, ip)] de la lista de servidores del juego (servers.dat). Vacío si no existe o no se puede leer."""
    try:
        with open(ruta, "rb") as f:
            b = f.read(2_000_000)
        if b[:2] == b"\x1f\x8b":
            import gzip
            b = gzip.decompress(b)
        if not b or b[0] != 10:
            return []
        ln = struct.unpack(">H", b[1:3])[0]
        raiz, _ = _nbt_leer(b, 3 + ln, 10)
        return [(str(s.get("name", "")), str(s.get("ip", ""))) for s in raiz.get("servers", []) if isinstance(s, dict)]
    except FileNotFoundError:
        return []
    except Exception as _err:
        anotar_error("servidores_guardados", _err)
        return []

def _norm_dir(ip, puerto_defecto=25565):
    ip = ip.strip().lower()
    m = re.match(r"^(.*?)(?::(\d+))?$", ip)
    return m.group(1), int(m.group(2) or puerto_defecto)

def nombre_de_servidor(guardados, host, puerto):
    """Nombre con el que el jugador guardó ese servidor en el juego (nunca la IP)."""
    h, p = host.lower(), puerto
    for nombre, ip in guardados:
        if nombre.strip() and _norm_dir(ip) == (h, p):
            return re.sub(r"§.", "", nombre).strip()
    return None


def titulo_ventana_juego(pid):
    """Título de la ventana de Minecraft del proceso 'pid' (solo Windows; en otros sistemas, None).
    Minecraft lo cambia según donde estés: «Minecraft 1.20.1» en el menú, «Minecraft 1.20.1 - Un jugador /
    Multijugador (…)» dentro de un mundo. No depende del idioma ni del formato del registro."""
    if os.name != "nt" or not pid:
        return None
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u.IsWindowVisible.argtypes = [wintypes.HWND]
        u.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        hallados = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def cb(hwnd, _lp):
            p = wintypes.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
            if p.value == pid and u.IsWindowVisible(hwnd):
                n = u.GetWindowTextLengthW(hwnd)
                if n:
                    buf = ctypes.create_unicode_buffer(n + 1)
                    u.GetWindowTextW(hwnd, buf, n + 1)
                    hallados.append(buf.value)
            return True
        u.EnumWindows(cb, 0)
        for t in hallados:
            if t.startswith("Minecraft"):
                return t
        return None
    except Exception as _err:
        anotar_error("titulo_ventana_juego", _err)
        return None


class VigiaJuego:
    """Mira el registro propio del juego (logs\\latest.log de la carpeta de juego) para saber si el jugador está en
    el menú, en un mundo individual o en un servidor, y cada ~30 s le pregunta al servidor cuántos jugadores hay.
    Limitación: al salir de un servidor al menú el juego no deja nada escrito, así que se sigue mostrando el último
    servidor hasta que se entra a otro mundo o se cierra el juego."""
    # Formatos reales del registro (las líneas de chat llevan «[CHAT]» y se descartan: nadie puede engañar al detector):
    # vanilla: "[12:00:00] [Render thread/INFO]: Connecting to host, 25565"
    # Forge:   "[27Dec2026 12:00:00.123] [Render thread/INFO] [minecraft/ConnectScreen]: Connecting to host, 25565"
    #          (o con el nombre completo de la clase en vez de «minecraft/…»)
    # Fabric:  "[12:00:00] [Render thread/INFO] (ConnectScreen) Connecting to host, 25565"
    RE_CONECTA = re.compile(r"^\[[^\]]+\]\s*\[(?:Render thread|Client thread)/INFO\](?:\s*\[[^\]]*\]|\s*\([^)]*\))*"
                            r":?\s*Connecting to ([^,\s]+), (\d+)\s*$")
    RE_PARA_SOLO = re.compile(r"\[Server thread/INFO\][^\n]*?Stopping server\s*$")

    def __init__(self, ruta_log, ruta_servers, desde):
        self.ruta_log, self.ruta_servers, self.desde = ruta_log, ruta_servers, desde
        self._modo_log = "menu"     # lo que dice el registro: menu | solo | servidor
        self._modo_titulo = None    # lo que dice el título de la ventana: solo | servidor
        self._en_mundo = None       # título: True (hay mundo) / False (menú) / None (no se puede saber)
        self._vio_sufijo = False
        self._t_log = 0.0           # cuándo cambió por última vez el estado según el registro
        self.host = self.puerto = None
        self.nombre = None
        self.jugadores = None       # (en línea, máximo)
        self._pos = 0
        self._ping_t = 0.0
        self._ping_ocupado = False
        self._gen = 0               # para descartar respuestas de un servidor anterior
        self._anotado = None

    @property
    def modo(self):
        """menu | solo | servidor, combinando el registro con el título de la ventana (el título tiene la última palabra)."""
        if self._en_mundo is False and time.time() - self._t_log > 25:
            return "menu"           # el título volvió a «Minecraft x.y.z»: se salió del mundo o del servidor
        if self._en_mundo and self._modo_log == "menu":
            return self._modo_titulo or "solo"   # hay un mundo abierto pero el registro no lo mostró
        return self._modo_log

    def _linea(self, l):
        if "[CHAT]" in l:
            return
        m = self.RE_CONECTA.match(l)
        if m:
            self._modo_log, self.host, self.puerto = "servidor", m.group(1), int(m.group(2))
            self.nombre, self.jugadores, self._ping_t = None, None, 0.0
            self._gen += 1
            self._t_log = time.time()
            self.nombre = nombre_de_servidor(servidores_guardados(self.ruta_servers), self.host, self.puerto)
        elif "Starting integrated minecraft server" in l:
            self._modo_log, self.jugadores, self.host = "solo", None, None
            self._gen += 1
            self._t_log = time.time()
        elif self._modo_log == "solo" and self.RE_PARA_SOLO.search(l):
            self._modo_log = "menu"
            self._t_log = time.time()

    def _mirar_titulo(self, pid):
        t = titulo_ventana_juego(pid)
        if t is None:
            return None
        if " - " in t:
            self._vio_sufijo = True
            self._en_mundo = True
            self._modo_titulo = "servidor" if "multi" in t.lower() else "solo"
            if self._modo_titulo == "servidor" and self._modo_log == "solo":
                self._modo_log = "servidor"   # el título manda: el registro quedó viejo
        elif self._vio_sufijo:   # las versiones muy viejas no muestran sufijo: solo se usa si alguna vez apareció
            self._en_mundo = False
        return t

    def leer(self):
        try:
            st = os.stat(self.ruta_log)
            if st.st_mtime < self.desde - 2:   # es el registro de una sesión anterior
                return
            if st.st_size < self._pos:
                self._pos = 0
            if st.st_size == self._pos:
                return
            with open(self.ruta_log, "rb") as f:
                f.seek(self._pos)
                datos = f.read(min(st.st_size - self._pos, 4_000_000))
        except OSError:
            return
        i = datos.rfind(b"\n")
        if i < 0:
            return
        self._pos += i + 1
        for l in datos[:i].decode("utf-8", "replace").splitlines():
            self._linea(l)

    def _pingear(self, gen, host, puerto):
        try:
            r = ping_servidor(host, puerto)
            if gen == self._gen:
                self.jugadores = (r["online"], r["max"])
                if not self.nombre and r["motd"]:
                    self.nombre = r["motd"].splitlines()[0].strip()[:32] or None
        except (OSError, ValueError) as _err:
            anotar_error("VigiaJuego.ping", _err)   # servidor sin respuesta: se muestra sin cantidad
        finally:
            self._ping_ocupado = False

    def tick(self, pid=None):
        self.leer()
        t = self._mirar_titulo(pid)
        marca = (self.modo, t, self.host and self.nombre)
        if marca != self._anotado:   # queda en launcher.log para poder revisar qué vio el launcher (sin IP)
            self._anotado = marca
            anotar_error("Discord", f"estado={self.modo}, título={t!r}, nombre={self.nombre!r}")
        if self.modo == "servidor" and self.host and not self._ping_ocupado and time.time() - self._ping_t > 30:
            self._ping_t, self._ping_ocupado = time.time(), True
            threading.Thread(target=self._pingear, args=(self._gen, self.host, self.puerto), daemon=True).start()

    def texto(self):
        """Segunda línea de la presencia."""
        if self.modo == "solo":
            return "Mundo singleplayer"
        if self.modo == "servidor":
            t = self.nombre or "Servidor multijugador"
            if self.jugadores and self.host:
                t += f" · {self.jugadores[0]}/{self.jugadores[1]}"
            return t
        return "En el menú del juego"


class PresenciaDiscord:
    """Rich Presence por el canal local de Discord (IPC). Corre en un hilo propio: si Discord no está abierto no pasa
    nada y se reintenta solo. 'activo' decide en cada momento si se muestra (casilla de la configuración)."""
    def __init__(self, app_id, activo=lambda: True):
        self.app_id, self._activo = str(app_id), activo
        self._act = None          # lo que se quiere mostrar
        self._enviado = None      # lo que Discord tiene ahora
        self._ultimo = 0.0
        self._ev = threading.Event()
        self._hilo = None
        self._fin = False
        self._canal = None

    # ----- uso desde la interfaz -----
    def poner(self, details, state=None, inicio=None, icono=None):
        self._act = {"details": details, "state": state, "start": inicio, "icono": icono}
        self.despertar()

    def despertar(self):
        if self._hilo is None and not self._fin:
            self._hilo = threading.Thread(target=self._bucle, daemon=True)
            self._hilo.start()
        self._ev.set()

    def cerrar(self):
        self._fin = True
        self._ev.set()
        try:
            if self._canal and self._enviado is not None:
                self._enviar(None)
        except Exception as _err:
            anotar_error("PresenciaDiscord.cerrar", _err)
        self._desconectar()

    # ----- conexión -----
    def _rutas(self):
        if os.name == "nt":
            return [rf"\\?\pipe\discord-ipc-{i}" for i in range(10)]
        bases = [os.environ.get(k) for k in ("XDG_RUNTIME_DIR", "TMPDIR", "TMP", "TEMP")] + ["/tmp"]
        out = []
        for b in filter(None, bases):
            out += [os.path.join(b, f"discord-ipc-{i}") for i in range(10)]
            out += [os.path.join(b, "app", "com.discordapp.Discord", f"discord-ipc-{i}") for i in range(10)]
            out += [os.path.join(b, "snap.discord", f"discord-ipc-{i}") for i in range(10)]
        return out

    def _conectar(self):
        ultimo = None
        for ruta in self._rutas():
            try:
                if os.name == "nt":
                    f = open(ruta, "r+b", buffering=0)
                    self._canal = ("pipe", f)
                else:
                    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    s.settimeout(5)
                    s.connect(ruta)
                    self._canal = ("sock", s)
                self._marco(0, {"v": 1, "client_id": self.app_id})
                self._leer_marco()   # READY
                return
            except OSError as e:
                ultimo = e
                self._desconectar()
        raise ConnectionError(f"Discord no está abierto ({ultimo})")

    def _desconectar(self):
        try:
            if self._canal:
                self._canal[1].close()
        except OSError as _err:
            anotar_error("PresenciaDiscord._desconectar", _err)
        self._canal = None
        self._enviado = None

    # ----- protocolo: [código int32][largo int32][JSON] -----
    def _marco(self, codigo, datos):
        cuerpo = json.dumps(datos).encode("utf-8")
        paquete = struct.pack("<ii", codigo, len(cuerpo)) + cuerpo
        tipo, c = self._canal
        if tipo == "pipe":
            c.write(paquete)
        else:
            c.sendall(paquete)

    def _leer_n(self, n):
        tipo, c = self._canal
        datos = b""
        while len(datos) < n:
            t = c.read(n - len(datos)) if tipo == "pipe" else c.recv(n - len(datos))
            if not t:
                raise ConnectionError("Discord cerró la conexión")
            datos += t
        return datos

    def _leer_marco(self):
        codigo, largo = struct.unpack("<ii", self._leer_n(8))
        if not 0 <= largo <= 65536:
            raise ConnectionError("respuesta inválida de Discord")
        return codigo, json.loads(self._leer_n(largo).decode("utf-8", "replace"))

    def _enviar(self, act):
        actividad = None
        if act:
            actividad = {"details": str(act["details"])[:128],
                         "assets": {"large_image": DISCORD_IMAGEN, "large_text": "PipoLauncher"}}
            if act.get("icono"):
                actividad["assets"]["small_image"] = act["icono"]
                actividad["assets"]["small_text"] = "Minecraft"
            if act.get("state"):
                actividad["state"] = str(act["state"])[:128]
            if act.get("start"):
                actividad["timestamps"] = {"start": int(act["start"])}
        self._marco(1, {"cmd": "SET_ACTIVITY", "args": {"pid": os.getpid(), "activity": actividad},
                        "nonce": os.urandom(8).hex()})
        _c, resp = self._leer_marco()
        if resp.get("evt") == "ERROR":
            raise ConnectionError(f"Discord rechazó la presencia: {resp.get('data')}")

    def _bucle(self):
        while not self._fin:
            self._ev.wait(10)
            self._ev.clear()
            if self._fin:
                break
            deseada = self._act if self._activo() else None
            if deseada == self._enviado and (self._canal or deseada is None):
                continue
            if deseada is None and self._enviado is None:
                continue
            falta = 4 - (time.time() - self._ultimo)   # Discord limita la cantidad de cambios por segundo
            if falta > 0:
                time.sleep(falta)
            try:
                if not self._canal:
                    self._conectar()
                self._enviar(deseada)
                self._enviado, self._ultimo = deseada, time.time()
            except OSError:   # Discord cerrado o sin responder: se reintenta en el próximo ciclo
                self._desconectar()
            except Exception as _err:
                anotar_error("PresenciaDiscord", _err)
                self._desconectar()


# ---------------------------------------------------------------------------
# INTERFAZ
# ---------------------------------------------------------------------------
# Logo de la ventana (head.png de 96x96 en base64): aparece aunque no esté head.png junto al launcher.
LOGO_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAGAAAABgCAYAAADimHc4AAABPUlEQVR42u3csU3DQACG0bvIMkGhAtF6AnrmYJ+U2SclMyDRmQnS"
    "RqTCinCTzPAXFjZ5X33KOX66Kyz76nG/u5SkzWM0vNxtyqL7HbLxwykavir60wAAACAAAAQAgAAAEAAAAgBAAAAIAAABACAAAATg"
    "f1b7vo/eCxrHMZqg+/la9A06PLxE49u2tQJsQQIAQAAACAAAAQAgAHOtllIuboMVAEAAAAgAAAEAIAAABOAmauZ2Qcf9btLff37b"
    "WgECAEAAAAgAAAACAEAAbrU69dnRh6fXaHz6jVVa/I3b90c2gbOjbUECAEAAAAgAAAEAIADzLX4vKH22s/TS/9sN71aALUgAAAgA"
    "AAEAIAAABGCuNWWVPQ7qTp/ZDOv7bPyQHl9Up71D4zm7mmZtBdiCBACAAAAQAAACAEAA5toVG1IqeOz6PacAAAAASUVORK5CYII="
)


def cargar_logo(lado):
    """head.png junto al launcher si existe (así se puede cambiar); si no, el logo embebido."""
    import base64, io
    try:
        im = Image.open(ruta_recurso("head.png"))
        im.load()
    except Exception:
        im = Image.open(io.BytesIO(base64.b64decode(LOGO_B64)))
    # NEAREST: es pixel art, así los píxeles quedan nítidos al achicarlo
    return im.convert("RGBA").resize((lado, lado), Image.Resampling.NEAREST)


def hacer_fondos(W, H, BARRA):
    """Arma las imágenes de la interfaz con PIL: el fondo (con degradados oscuros arriba y abajo para que
    se lea el texto) y una versión desenfocada/oscura para la pantalla de configuración."""
    from PIL import ImageFilter, ImageEnhance, ImageOps
    base = None
    try:
        im = Image.open(ruta_recurso("fondo.png")).convert("RGB")
        esc = max(W / im.width, H / im.height)  # "cubrir": se escala y se recorta al centro
        im = im.resize((max(W, round(im.width * esc)), max(H, round(im.height * esc))), Image.Resampling.LANCZOS)
        izq, arriba = (im.width - W) // 2, (im.height - H) // 2
        base = im.crop((izq, arriba, izq + W, arriba + H))
    except Exception:
        base = None
    if base is None:  # sin fondo.png: degradado verde oscuro
        base = ImageOps.colorize(Image.linear_gradient("L").resize((W, H)), "#3d7a3a", "#0c160c")

    def degradado(w, h, a0, a1):
        return Image.linear_gradient("L").resize((w, h)).point(lambda v: int(a0 + (a1 - a0) * v / 255))

    alfa = Image.new("L", (W, H), 0)
    alfa.paste(degradado(W, 110, 150, 0), (0, 0))                       # sombra suave arriba (título)
    alfa.paste(degradado(W, 80, 0, 210), (0, H - BARRA - 80))           # transición hacia la barra
    alfa.paste(Image.new("L", (W, BARRA), 210), (0, H - BARRA))         # barra inferior
    principal = Image.composite(Image.new("RGB", (W, H), (8, 14, 8)), base, alfa)
    config = ImageEnhance.Brightness(base.filter(ImageFilter.GaussianBlur(5))).enhance(0.38)
    return principal, config


# Paleta de la interfaz
C_CAMPO = "#1b261b"      # fondo de campos
C_BORDE = "#3d6b3d"
C_VERDE = "#5dbb3b"      # acento / botón jugar
C_VERDE_H = "#6fd14a"
C_AMBAR = "#f0a30a"      # botón descargar
C_AMBAR_H = "#ffb824"
C_GRIS = "#9db89d"


def main():
    global messagebox
    cfg = cargar_config()
    asegurar_launcher_profiles()  # Forge & cía. no se instalan sin este archivo
    total_ram = ram_total_gb()
    ram_max = ram_maxima_gb(total_ram)
    cfg["ram"] = max(1, min(cfg["ram"], ram_max))  # por si el tope cambió desde la última vez
    try:
        migrar_perfiles_antiguos(cfg)  # perfiles del sistema anterior (uno por versión) -> perfiles con nombre
        if os.path.isfile(ruta_args):   # restos de un lanzamiento anterior (podría contener un token)
            os.remove(ruta_args)
    except OSError as _err:
        anotar_error("main", _err)
        pass

    ventana = tk.Tk()
    ventana.withdraw()  # oculta hasta terminar de revisar actualizaciones (ver el final de main)
    ventana.title("PipoLauncher")
    W, H, BARRA = 960, 540, 96
    x = (ventana.winfo_screenwidth() // 2) - (W // 2)
    y = (ventana.winfo_screenheight() // 2) - (H // 2)
    ventana.geometry(f"{W}x{H}+{x}+{y}")
    ventana.resizable(False, False)
    ventana.configure(bg="#0c160c")

    try:
        ventana.iconbitmap(ruta_recurso("icono.ico"))
    except Exception as _err:
        anotar_error("main", _err)
        pass

    img_principal, img_config = hacer_fondos(W, H, BARRA)
    ventana.fondo_principal = ImageTk.PhotoImage(img_principal)  # referencias para que no las borre el GC
    ventana.fondo_config = ImageTk.PhotoImage(img_config)

    # ----- estilos -----
    estilo = ttk.Style(ventana)
    try:
        estilo.theme_use("clam")
    except tk.TclError as _err:
        anotar_error("main", _err)
        pass
    estilo.configure("Pipo.TCombobox", fieldbackground=C_CAMPO, background="#2d4a2d", foreground="white",
                     arrowcolor="white", bordercolor=C_BORDE, lightcolor=C_BORDE, darkcolor=C_BORDE,
                     selectbackground=C_CAMPO, selectforeground="white", padding=4)
    estilo.map("Pipo.TCombobox",
               fieldbackground=[("readonly", C_CAMPO), ("disabled", "#141c14")],
               foreground=[("disabled", "#6f826f")],
               selectbackground=[("readonly", C_CAMPO)], selectforeground=[("readonly", "white")],
               background=[("active", "#3a5f3a")])
    estilo.configure("Pipo.Horizontal.TProgressbar", troughcolor=C_CAMPO, background=C_VERDE,
                     bordercolor=C_BORDE, lightcolor=C_VERDE, darkcolor=C_VERDE)
    estilo.configure("Pipo.Treeview", background=C_CAMPO, fieldbackground=C_CAMPO, foreground="white", rowheight=24,
                     bordercolor=C_BORDE, lightcolor=C_BORDE, darkcolor=C_BORDE, borderwidth=1, font=("Segoe UI", 10))
    estilo.map("Pipo.Treeview", background=[("selected", "#2f6a2a")], foreground=[("selected", "white")])
    estilo.configure("Pipo.Treeview.Heading", background="#2d4a2d", foreground="white", relief="flat",
                     font=("Segoe UI", 9, "bold"), bordercolor=C_BORDE)
    estilo.map("Pipo.Treeview.Heading", background=[("active", "#3a5f3a")])
    estilo.configure("Pipo.Vertical.TScrollbar", background="#2d4a2d", troughcolor=C_CAMPO, bordercolor=C_BORDE,
                     arrowcolor="white", lightcolor="#2d4a2d", darkcolor="#2d4a2d")
    ventana.option_add("*TCombobox*Listbox.background", C_CAMPO)
    ventana.option_add("*TCombobox*Listbox.foreground", "white")
    ventana.option_add("*TCombobox*Listbox.selectBackground", C_VERDE)
    ventana.option_add("*TCombobox*Listbox.selectForeground", "black")
    ventana.option_add("*TCombobox*Listbox.font", ("Segoe UI", 11))

    def boton(padre, texto_, color, color_h, fuente, comando, fg="white"):
        b = tk.Button(padre, text=texto_, font=fuente, bg=color, fg=fg, activebackground=color_h,
                      activeforeground=fg, relief="flat", bd=0, cursor="hand2", command=comando,
                      disabledforeground="#6f826f")
        b.bind("<Enter>", lambda e: b.configure(bg=color_h) if str(b["state"]) != "disabled" else None)
        b.bind("<Leave>", lambda e: b.configure(bg=color))
        return b

    # ----- pantalla principal -----
    canvas = tk.Canvas(ventana, width=W, height=H, highlightthickness=0, bg="#0c160c")
    canvas.place(x=0, y=0)
    canvas.create_image(0, 0, image=ventana.fondo_principal, anchor="nw")

    def texto(cv, xx, yy, s, fuente, color="white", anchor="center", sombra=True):
        """Texto con sombra; devuelve los ids para poder cambiarlo después."""
        ids = []
        if sombra:
            ids.append(cv.create_text(xx + 1, yy + 1, text=s, font=fuente, fill="black", anchor=anchor))
        ids.append(cv.create_text(xx, yy, text=s, font=fuente, fill=color, anchor=anchor))
        return ids

    def cambiar_texto(ids, s):
        for i in ids:
            canvas.itemconfigure(i, text=s)

    # Logo + título: al tocarlos se abre URL_CANAL en el navegador por defecto del dispositivo
    fuente_titulo = ("Segoe UI", 24, "bold")
    x_titulo = 30
    try:
        LOGO = 46
        ventana.logo = ImageTk.PhotoImage(cargar_logo(LOGO))  # referencia para que no la borre el GC
        canvas.create_rectangle(29, 40 - LOGO // 2 - 1, 30 + LOGO, 40 + LOGO // 2 + 1,
                                outline="#0c160c", width=2, tags="enlace")
        canvas.create_image(30, 40, image=ventana.logo, anchor="w", tags="enlace")
        x_titulo = 30 + LOGO + 12
    except Exception as _err:
        anotar_error("main", _err)
        pass
    t1 = texto(canvas, x_titulo, 40, "PIPO", fuente_titulo, anchor="w")
    x2 = canvas.bbox(t1[-1])[2]
    t2 = texto(canvas, x2, 40, "LAUNCHER", fuente_titulo, color=C_VERDE, anchor="w")
    for i in t1 + t2:
        canvas.addtag_withtag("enlace", i)
    x_fin = canvas.bbox(t2[-1])[2]
    subrayado = canvas.create_line(x_titulo, 62, x_fin, 62, fill=C_VERDE, width=2, state="hidden")

    def sobre_enlace(e):
        bb = canvas.bbox("enlace")
        return bool(bb) and bb[0] - 4 <= e.x <= bb[2] + 4 and bb[1] - 4 <= e.y <= bb[3] + 4

    def mover_sobre_enlace(e):
        dentro = sobre_enlace(e)
        canvas.configure(cursor="hand2" if dentro else "")
        canvas.itemconfigure(subrayado, state="normal" if dentro else "hidden")

    def salir_de_enlace(_e):
        canvas.configure(cursor="")
        canvas.itemconfigure(subrayado, state="hidden")

    def abrir_url(url):
        """Abre url en el navegador por defecto; si no se puede, muestra el enlace para copiarlo."""
        try:
            abierto = webbrowser.open(url, new=2)
        except Exception:
            abierto = False
        if not abierto:
            messagebox.showinfo("Enlace", "No se pudo abrir el navegador.\n\n" + url)

    def abrir_canal(e):
        if sobre_enlace(e):
            abrir_url(URL_CANAL)
    canvas.bind("<Motion>", mover_sobre_enlace)
    canvas.bind("<Leave>", salir_de_enlace)
    canvas.bind("<Button-1>", abrir_canal)

    # Estado de la ventana
    estado = {"manifiesto": leer_manifiesto_cache(), "no_inst": set(), "aviso": "",
              "inst": None, "cerrando": False, "perfiles": [], "sel": None, "cuenta": leer_cuenta(), "sesion": None,
              # versiones de Forge/Fabric de internet: copia en disco + estado de la consulta (idle|cargando|ok|error)
              "remotos": leer_loaders_cache(), "rem": "idle", "aviso_mp": "", "inactivos_avisados": set()}

    # Discord Rich Presence: se muestra mientras cfg["discord"] sea True (casilla en Configuración)
    discord = PresenciaDiscord(DISCORD_APP_ID, lambda: cfg.get("discord", True))
    atexit.register(discord.cerrar)
    t_launcher = int(time.time())

    def discord_menu():
        discord.poner("En el menú", "PipoLauncher", t_launcher)

    # Línea de estado: avisos (sin conexión) y, durante una descarga, el avance
    linea = texto(canvas, W // 2, H - BARRA - 18, "", ("Segoe UI", 10, "bold"))

    # Barra inferior: nombre | versión | botón principal
    YC = H - BARRA // 2 + 8
    lbl_cuenta = texto(canvas, 27, H - BARRA + 14, "NOMBRE (OFFLINE)", ("Segoe UI", 8, "bold"), color=C_GRIS, anchor="w",
                       sombra=False)
    texto(canvas, 252, H - BARRA + 14, "PERFIL", ("Segoe UI", 8, "bold"), color=C_GRIS, anchor="w", sombra=False)

    # Esquina de la cuenta. Con sesión: foto + nombre en texto plano (no se edita). Sin sesión: campo editable
    # con el nick para jugar offline.
    caja_cuenta = canvas.create_rectangle(27, YC - 17, 227, YC + 17, fill=C_CAMPO, outline=C_BORDE)
    entry_usuario = tk.Entry(ventana, font=("Segoe UI", 12), bg=C_CAMPO, fg="white", insertbackground="white",
                             disabledbackground="#141c14", disabledforeground="#6f826f", relief="flat",
                             highlightthickness=1, highlightbackground=C_BORDE, highlightcolor=C_VERDE)
    entry_usuario.insert(0, cfg["usuario"] or "Invitado")
    win_usuario = canvas.create_window(27, YC, window=entry_usuario, width=200, height=34, anchor="w")
    img_cara = canvas.create_image(33, YC, anchor="w", state="hidden")
    txt_cuenta = canvas.create_text(33, YC, anchor="w", text="", font=("Segoe UI", 11, "bold"), fill="white")

    TXT_NUEVO = "＋  Crear nuevo perfil"
    combo = ttk.Combobox(ventana, values=[], state="readonly", font=("Segoe UI", 11), style="Pipo.TCombobox")
    canvas.create_window(252, YC, window=combo, width=300, height=34, anchor="w")
    btn_editar = boton(ventana, "✎", C_CAMPO, "#2d4a2d", ("Segoe UI Symbol", 12), lambda: dialogo_perfil(perfil_actual()))
    btn_editar.configure(highlightthickness=1, highlightbackground=C_BORDE)
    canvas.create_window(556, YC, window=btn_editar, width=34, height=34, anchor="w")

    # Botón principal (Jugar / Descargar) y, mientras se descarga, barra de progreso + cancelar
    BX, BW, BH = 606, 330, 54
    btn_jugar = boton(ventana, "JUGAR", C_VERDE, C_VERDE_H, ("Segoe UI", 17, "bold"),
                      lambda: antes_de_jugar(lanzar), fg="#0c1a0c")
    win_jugar = canvas.create_window(BX, YC - 2, window=btn_jugar, width=BW, height=BH, anchor="w")
    btn_descargar = boton(ventana, "DESCARGAR Y JUGAR", C_AMBAR, C_AMBAR_H, ("Segoe UI", 15, "bold"),
                          lambda: antes_de_jugar(descargar_y_lanzar), fg="#241800")
    win_descargar = canvas.create_window(BX, YC - 2, window=btn_descargar, width=BW, height=BH,
                                         anchor="w", state="hidden")

    barra = ttk.Progressbar(ventana, mode="determinate", maximum=100, style="Pipo.Horizontal.TProgressbar")
    win_barra = canvas.create_window(BX, YC - 2, window=barra, width=BW - 62, height=26,
                                     anchor="w", state="hidden")
    btn_cancelar = boton(ventana, "✕", "#8e2f2f", "#b03a3a", ("Segoe UI Symbol", 12, "bold"),
                         lambda: pedir_cancelar())
    win_cancelar = canvas.create_window(BX + BW - 52, YC - 2, window=btn_cancelar, width=52, height=26,
                                        anchor="w", state="hidden")

    # Engranaje / casa (arriba a la derecha)
    btn_cfg = tk.Button(ventana, text="⚙", font=("Segoe UI Symbol", 15), bg=C_CAMPO, fg="white",
                        activebackground="#2d4a2d", activeforeground="white", relief="flat", bd=0,
                        cursor="hand2", command=lambda: alternar_config(),
                        highlightthickness=1, highlightbackground=C_BORDE)
    btn_cfg.place(x=W - 18, y=18, anchor="ne", width=40, height=40)

    # Botón de información (a la izquierda del engranaje): abre el repositorio de GitHub
    btn_info = tk.Button(ventana, text="\u2139", font=("Segoe UI Symbol", 15, "bold"), bg=C_CAMPO, fg="white",
                         activebackground="#2d4a2d", activeforeground="white", relief="flat", bd=0,
                         cursor="hand2", command=lambda: abrir_url(URL_INFO),
                         highlightthickness=1, highlightbackground=C_BORDE)
    btn_info.place(x=W - 18 - 40 - 8, y=18, anchor="ne", width=40, height=40)
    btn_info.bind("<Enter>", lambda e: btn_info.configure(bg="#2d4a2d"))
    btn_info.bind("<Leave>", lambda e: btn_info.configure(bg=C_CAMPO))

    # Iniciar sesión (debajo de ℹ y ⚙, centrado entre los dos)
    btn_login = tk.Button(ventana, text="Iniciar sesión", font=("Segoe UI", 9, "bold"), bg=C_CAMPO, fg="white",
                          activebackground="#2d4a2d", activeforeground="white", relief="flat", bd=0,
                          cursor="hand2", command=lambda: alternar_sesion(),
                          highlightthickness=1, highlightbackground=C_BORDE)
    btn_login.place(x=W - 18 - (40 + 8 + 40) // 2, y=18 + 40 + 8, anchor="n", width=96, height=28)
    btn_login.bind("<Enter>", lambda e: btn_login.configure(bg="#2d4a2d") if str(btn_login["state"]) != "disabled" else None)
    btn_login.bind("<Leave>", lambda e: btn_login.configure(bg=C_CAMPO))

    # ----- lista de perfiles -----
    def perfil_actual():
        i = combo.current()
        return estado["perfiles"][i] if 0 <= i < len(estado["perfiles"]) else None

    def id_actual():
        """Versión de Minecraft del perfil elegido."""
        p = perfil_actual()
        return p["version"] if p else ""

    def refrescar_lista(manifiesto=None, seleccion=None):
        """Reconstruye la lista de perfiles (la versión sin instalar lleva '[+] ') y conserva el elegido."""
        if manifiesto:
            estado["manifiesto"] = manifiesto
        previa = seleccion or (perfil_actual() or {}).get("id") or cfg["perfil"]
        ps = listar_perfiles()
        estado["perfiles"] = ps
        conocidas = {v["id"] for v in (estado["manifiesto"] or {}).get("versions", [])}
        estado["no_inst"] = {p["version"] for p in ps if not esta_instalada(p["version"])
                             and (p["version"] in conocidas or not os.path.isfile(
                                 os.path.join(carpeta_versiones, p["version"], p["version"] + ".json")))}
        combo["values"] = [(PREFIJO_NO_INSTALADA if p["version"] in estado["no_inst"] else "")
                           + f'{p["nombre"]}  ({p["version"]})' for p in ps] + [TXT_NUEVO]
        idx = next((i for i, p in enumerate(ps) if p["id"] == previa), 0 if ps else None)
        if idx is None:
            combo.set("")
            estado["sel"] = None
        else:
            combo.current(idx)
            estado["sel"] = idx
            cfg["perfil"], cfg["version"] = ps[idx]["id"], ps[idx]["version"]
        aplicar_boton()

    def aplicar_boton():
        """Versión instalada => JUGAR; no instalada => DESCARGAR Y JUGAR (en el mismo lugar)."""
        if estado["inst"]:
            return
        vid = id_actual()
        instalada = not vid or vid not in estado["no_inst"]
        canvas.itemconfigure(win_jugar, state="normal" if instalada else "hidden")
        canvas.itemconfigure(win_descargar, state="hidden" if instalada else "normal")
        btn_editar.configure(state="normal" if perfil_actual() else "disabled")

    def al_elegir_perfil(_evento=None):
        if combo.current() == len(estado["perfiles"]):  # último ítem: «Crear nuevo perfil»
            if estado["sel"] is None:
                combo.set("")
            else:
                combo.current(estado["sel"])
            combo.selection_clear()
            dialogo_perfil(None)
            return
        estado["sel"] = combo.current()
        p = perfil_actual()
        if p:
            cfg["perfil"], cfg["version"] = p["id"], p["version"]
            guardar_config(cfg)
        aplicar_boton()
        combo.selection_clear()
    combo.bind("<<ComboboxSelected>>", al_elegir_perfil)

    # ----- ventanas auxiliares -----
    # ----- pantallas dentro de la ventana (como la de configuración) -----
    # Teclas de la pantalla abierta: Enter / Escape. Se pone un solo atajo global y cada pantalla fija sus acciones.
    atajos = {"enter": None, "esc": None}
    cache_mods = {}   # nombre y versión ya leídos de cada .jar (clave: archivo, tamaño, fecha)

    def _atajo(clave):
        def f(_e=None):
            if atajos[clave]:
                atajos[clave]()
        return f
    ventana.bind("<Return>", _atajo("enter"))
    ventana.bind("<Escape>", _atajo("esc"))

    def nuevo_panel(ancho, alto, alto_ref=None):
        """Pantalla encima de la ventana: fondo desenfocado y una tarjeta centrada (alto_ref: alto con el que se
        centra, por si la tarjeta crece). Devuelve (panel, x0, y0, tarjeta); los widgets se colocan sobre el panel
        con place(x=x0+..., y=y0+...)."""
        p = tk.Canvas(ventana, width=W, height=H, highlightthickness=0, bg="#0c160c")
        p.es_panel = True   # para cerrar_paneles()
        p.create_image(0, 0, image=ventana.fondo_config, anchor="nw")
        x0, y0 = (W - ancho) // 2, (H - (alto_ref or alto)) // 2
        tarjeta = p.create_rectangle(x0, y0, x0 + ancho, y0 + alto, fill="#142016", outline=C_BORDE, width=2)
        p.create_rectangle(x0, y0, x0 + ancho, y0 + 4, fill=C_VERDE, outline=C_VERDE)
        p.place(x=0, y=0)
        return p, x0, y0, tarjeta

    def colocar(w, x0, y0, x, y, ancho=None, alto=None, **kw):
        w.place(x=x0 + x, y=y0 + y, width=ancho, height=alto, **kw)

    # ----- mensajes dentro de la ventana (reemplazan a los cuadros nativos de Windows) -----
    def dialogo(titulo, mensaje, botones, icono="info", defecto=0, cancelar=None):
        """Mensaje como pantalla de la ventana principal. botones: [(texto, valor)]; devuelve el valor elegido.
        Enter elige el botón por defecto y Escape el de 'cancelar'. Bloquea (como los cuadros nativos) hasta responder."""
        try:
            if str(ventana.state()) in ("withdrawn", "iconic"):   # el juego está abierto y el launcher oculto
                ventana.deiconify()
            ventana.lift()
        except tk.TclError as _err:
            anotar_error("main.dialogo", _err)
            return cancelar
        mensaje = str(mensaje)
        fuente = ("Segoe UI", 10)
        medidor = tk.Canvas(ventana)
        bb = medidor.bbox(medidor.create_text(0, 0, text=mensaje, font=fuente, width=472, anchor="nw"))
        medidor.destroy()
        alto_txt = (bb[3] - bb[1]) if bb else 20
        largo = alto_txt > 250
        alto_txt = 250 if largo else alto_txt
        alto = 76 + alto_txt + 24 + 36 + 22
        panel, x0, y0, _t = nuevo_panel(520, alto)
        color = {"info": C_VERDE, "warning": C_AMBAR, "error": "#e05555", "question": C_VERDE}.get(icono, C_VERDE)
        letra = {"info": "i", "warning": "!", "error": "×", "question": "?"}.get(icono, "i")
        panel.create_oval(x0 + 24, y0 + 24, x0 + 52, y0 + 52, outline=color, width=2)
        panel.create_text(x0 + 38, y0 + 38, text=letra, font=("Segoe UI", 13, "bold"), fill=color)
        panel.create_text(x0 + 64, y0 + 38, text=str(titulo), anchor="w", font=("Segoe UI", 14, "bold"), fill="white")
        if largo:
            caja = tk.Text(panel, font=fuente, bg=C_CAMPO, fg="white", relief="flat", bd=0, wrap="word", padx=8,
                           pady=6, cursor="arrow")
            caja.insert("1.0", mensaje)
            caja.configure(state="disabled")
            sb = ttk.Scrollbar(panel, orient="vertical", command=caja.yview, style="Pipo.Vertical.TScrollbar")
            caja.configure(yscrollcommand=sb.set)
            colocar(caja, x0, y0, 24, 72, 456, alto_txt)
            colocar(sb, x0, y0, 482, 72, 14, alto_txt)
        else:
            panel.create_text(x0 + 24, y0 + 72, text=mensaje, anchor="nw", width=472, font=fuente, fill="white")
        var = tk.IntVar(value=-2)
        idx_esc = next((i for i, b in enumerate(botones) if b[1] == cancelar), len(botones) - 1)
        previos = dict(atajos)
        propia = [False]

        def elegir(i):
            if var.get() == -2:
                propia[0] = True
                var.set(i)
        ancho_b, sep = 124, 10
        xb = 520 - 24 - (ancho_b * len(botones) + sep * (len(botones) - 1))
        for i, (txt, _v) in enumerate(botones):
            principal = (i == defecto)
            colocar(boton(panel, txt, C_VERDE if principal else "#2a3d2a", C_VERDE_H if principal else "#3a5a3a",
                          ("Segoe UI", 10, "bold" if principal else "normal"), lambda i=i: elegir(i),
                          fg="#0c1a0c" if principal else "white"),
                    x0, y0, xb + i * (ancho_b + sep), 76 + alto_txt + 24, ancho_b, 36)
        atajos["enter"], atajos["esc"] = (lambda: elegir(defecto)), (lambda: elegir(idx_esc))
        # si la pantalla se destruye desde afuera (cerrar_paneles, cierre de la ventana) no hay que quedar esperando
        panel.bind("<Destroy>", lambda e: e.widget is panel and var.get() == -2 and var.set(idx_esc))
        panel.focus_set()
        try:
            ventana.wait_variable(var)
        except tk.TclError as _err:   # la ventana principal se cerró mientras esperaba
            anotar_error("main.dialogo", _err)
            return cancelar
        i = var.get() if var.get() >= 0 else idx_esc
        if propia[0]:
            try:
                panel.destroy()
            except tk.TclError as _err:
                anotar_error("main.dialogo", _err)
            atajos.update(previos)
        return botones[i][1]

    messagebox = _Mensajes(dialogo)

    def abrir_carpeta(ruta):
        try:
            os.makedirs(ruta, exist_ok=True)
            if os.name == "nt":
                os.startfile(ruta)
            else:
                subprocess.Popen(["xdg-open", ruta])
        except Exception as e:
            messagebox.showerror("Carpeta", f"No se pudo abrir la carpeta:\n{e}")

    # Versiones de Forge/Fabric de internet: se piden UNA vez por sesión y en segundo plano (el resultado queda en
    # estado["remotos"] y en disco). Si falla (sin internet) se reintenta la próxima vez que se abra el perfil.
    def pedir_remotos():
        if estado["rem"] != "idle":
            return
        estado["rem"] = "cargando"

        def hilo():
            d = pedir_loaders(estado["remotos"])
            if d:
                estado["remotos"] = d
            estado["rem"] = "ok" if d else "error"
        threading.Thread(target=hilo, daemon=True).start()

    def dialogo_perfil(perfil):
        """Crear (perfil=None) o editar un perfil, en una pantalla dentro de la ventana: nombre, versión y
        parámetros. La versión se filtra con Releases / Snapshots / Betas / Alphas / Mods; al activar «Mods» aparece
        una segunda fila con los cargadores (Forge, Fabric) y la lista suma las versiones de los marcados. Al editar,
        «Gestión de mods» abre la administración de los mods del perfil."""
        editar = perfil is not None
        ANCHO, EXTRA = 480, 30   # EXTRA: alto que suma la fila de cargadores (solo visible con «Mods» activo)
        ALTO0 = 450 if editar else 412
        panel, x0, y0, tarjeta = nuevo_panel(ANCHO, ALTO0, alto_ref=ALTO0 + EXTRA)
        panel.create_text(x0 + 24, y0 + 26, text="EDITAR PERFIL" if editar else "CREAR NUEVO PERFIL", anchor="w",
                          font=("Segoe UI", 12, "bold"), fill="white")
        if estado["rem"] == "error":
            estado["rem"] = "idle"

        def poner(w, x, y, ancho=None, alto=None, **kw):
            colocar(w, x0, y0, x, y, ancho, alto, **kw)

        def etiqueta(s_):
            return tk.Label(panel, text=s_, font=("Segoe UI", 9, "bold"), bg="#142016", fg=C_GRIS)

        def campo(var):
            return tk.Entry(panel, textvariable=var, font=("Segoe UI", 12), bg=C_CAMPO, fg="white", insertbackground="white",
                            relief="flat", highlightthickness=1, highlightbackground=C_BORDE, highlightcolor=C_VERDE)

        poner(etiqueta("NOMBRE DEL PERFIL"), 24, 44)
        var_nombre = tk.StringVar(value=perfil["nombre"] if editar else "")
        entrada = campo(var_nombre)
        poner(entrada, 24, 64, 432, 32)

        poner(etiqueta("VERSIÓN DE MINECRAFT"), 24, 108)
        lbl_carga = tk.Label(panel, text="", font=("Segoe UI", 8), bg="#142016", fg="#6f826f")
        poner(lbl_carga, 456, 110, anchor="ne")

        # Estado inicial de los filtros. Al editar, el perfil de un cargador de mods abre con «Mods» y su cargador activos.
        manif = estado["manifiesto"] or {}
        en_manif = {v["id"]: v.get("type") for v in manif.get("versions", [])}
        es_mod = editar and (tipo_loader(perfil["version"]) is not None
                             or (bool(manif) and perfil["version"] not in en_manif))
        tipo_actual = en_manif.get(perfil["version"]) if editar else None
        loader_ini = (((perfil.get("loader") or {}).get("tipo") or tipo_loader(perfil["version"]) or "otros")
                      if es_mod else None)
        marcados = {k: tk.BooleanVar(value=(k == "release" or k == tipo_actual or (k == "mods" and es_mod)))
                    for k, _n in TIPOS_FILTRO}
        marcados_l = {k: tk.BooleanVar(value=(k == loader_ini)) for k, _n in LOADERS_FILTRO}
        elegida = [perfil["version"] if editar else None]
        visibles = [[]]   # filas que muestra la lista ahora: [{'id', 'loader', 'instalada'}]

        fila = tk.Frame(panel, bg="#142016")
        poner(fila, 24, 128, 432, 26)
        fila_l = tk.Frame(panel, bg="#142016")   # cargadores: se coloca solo con «Mods» activo (ver acomodar)
        combo_v = ttk.Combobox(panel, values=[], state="readonly", font=("Segoe UI", 11), style="Pipo.TCombobox")
        lbl_args = etiqueta("PARÁMETROS DE LANZAMIENTO (OPCIONAL)")
        var_args = tk.StringVar(value=perfil["args"] if editar else "")
        e_args = campo(var_args)
        lbl_ayuda = tk.Label(panel, text="Ej.: -Xmx6G -Dalgo=1 --width 1280 --height 720 --server mi.servidor.com\n"
                                         "Los de Java (-X, -D, --add-opens…) van a la JVM; los demás, al juego.",
                             font=("Segoe UI", 8), bg="#142016", fg="#6f826f", justify="left")
        lbl_err = tk.Label(panel, text="", font=("Segoe UI", 9), bg="#142016", fg="#e06c6c", wraplength=430, justify="left")

        def acomodar():
            """Con «Mods» activo se muestra la fila de cargadores y todo lo de abajo baja EXTRA px (la tarjeta crece)."""
            dy = EXTRA if marcados["mods"].get() else 0
            if dy:
                poner(fila_l, 24, 158, 432, 26)
            else:
                fila_l.place_forget()
            poner(combo_v, 24, 158 + dy, 432, 32)
            poner(lbl_args, 24, 202 + dy)
            poner(e_args, 24, 222 + dy, 432, 32)
            poner(lbl_ayuda, 24, 260 + dy)
            poner(lbl_err, 24, 290 + dy)
            poner(btn_mods, 24, 314 + dy, 432, 34)
            poner(b_ok, 24, 360 + dy, 212, 38)
            poner(b_cancel, 244, 360 + dy, 212, 38)
            if b_del is not None:
                poner(b_del, 24, 408 + dy, 432, 28)
            panel.coords(tarjeta, x0, y0, x0 + ANCHO, y0 + ALTO0 + dy)

        def recargar():
            tipos = {k for k, v in marcados.items() if v.get()}
            cargs = {k for k, v in marcados_l.items() if v.get()} if "mods" in tipos else set()
            if cargs & {"forge", "fabric"}:
                pedir_remotos()
                if estado["rem"] == "cargando":
                    esperar_remotos()
            entradas = versiones_para_perfil(estado["manifiesto"], tipos, cargs, estado["remotos"])
            if editar and not any(e["id"] == perfil["version"] for e in entradas):
                v = perfil["version"]  # la del perfil siempre se ve, aunque su filtro esté apagado
                ya = esta_instalada(v) or (v not in en_manif and os.path.isfile(
                    os.path.join(carpeta_versiones, v, v + ".json")))
                entradas.insert(0, _entrada(v, perfil.get("loader"), ya))
            visibles[0] = entradas
            ids = [e["id"] for e in entradas]
            combo_v["values"] = [("" if e["instalada"] else PREFIJO_NO_INSTALADA) + e["id"] for e in entradas]
            if elegida[0] not in ids:
                ultima = (manif.get("latest") or {}).get("release")
                elegida[0] = (next((e["id"] for e in entradas if e["instalada"]), None)
                              or (ultima if ultima in ids else None) or (ids[0] if ids else None))
            if elegida[0] in ids:
                combo_v.current(ids.index(elegida[0]))
            else:
                combo_v.set("")
            if "mods" in tipos and not cargs:
                aviso = "Elegí un cargador de mods"
            elif cargs & {"forge", "fabric"} and estado["rem"] == "cargando":
                aviso = "Cargando versiones de mods…"
            elif cargs & {"forge", "fabric"} and estado["rem"] == "error" and not estado["remotos"]:
                aviso = "Sin conexión: solo se ven las ya instaladas"
            else:
                aviso = ""
            lbl_carga.configure(text=aviso)

        vigilando = [False]

        def esperar_remotos():
            """Mientras se traen las versiones de internet, vuelve a armar la lista apenas llegan."""
            if vigilando[0]:
                return
            vigilando[0] = True

            def paso():
                if not panel.winfo_exists():
                    vigilando[0] = False
                    return
                if estado["rem"] == "cargando":
                    panel.after(200, paso)
                    return
                vigilando[0] = False
                recargar()
            panel.after(200, paso)

        def al_mods():
            acomodar()
            recargar()

        def al_elegir_v(_e=None):
            i = combo_v.current()
            elegida[0] = visibles[0][i]["id"] if 0 <= i < len(visibles[0]) else None
            combo_v.selection_clear()
        combo_v.bind("<<ComboboxSelected>>", al_elegir_v)

        def filtro(padre, texto_, var, comando):
            tk.Checkbutton(padre, text=texto_, variable=var, indicatoron=False, command=comando,
                           font=("Segoe UI", 8, "bold"), bg=C_CAMPO, fg="white", selectcolor="#3f7a2a",
                           activebackground="#2d4a2d", activeforeground="white", relief="flat", bd=0,
                           cursor="hand2", padx=8, pady=3, highlightthickness=1,
                           highlightbackground=C_BORDE).pack(side="left", padx=(0, 5))

        for k, nombre_f in TIPOS_FILTRO:
            filtro(fila, nombre_f, marcados[k], al_mods if k == "mods" else recargar)
        tk.Label(fila_l, text="↳", font=("Segoe UI", 11, "bold"), bg="#142016", fg=C_GRIS).pack(side="left", padx=(10, 8))
        for k, nombre_f in LOADERS_FILTRO:
            filtro(fila_l, nombre_f, marcados_l[k], recargar)

        def cerrar():
            atajos["enter"] = atajos["esc"] = None
            panel.destroy()

        def guardar_p():
            vid = elegida[0]
            if not vid:
                lbl_err.configure(text="Elegí una versión de la lista (probá activar más filtros).")
                return
            _j, _g, err = parsear_args(var_args.get())
            if err:
                lbl_err.configure(text=err)
                return
            loader = next((e["loader"] for e in visibles[0] if e["id"] == vid), None)  # Forge/Fabric aún sin instalar
            nombre = " ".join(var_nombre.get().split()) or vid
            if editar and vid != perfil["version"] and not messagebox.askyesno(
                    "Cambiar versión", "Vas a cambiar la versión de este perfil.\n\nSus mods y mundos se conservan, "
                                       "pero pueden no ser compatibles con la versión nueva.\n\n¿Continuar?",
                    parent=ventana):
                return
            try:
                if editar:
                    actualizar_perfil(perfil["id"], nombre=nombre, version=vid, args=var_args.get().strip(), loader=loader)
                    pid = perfil["id"]
                else:
                    pid = crear_perfil(nombre, vid, var_args.get(), loader)["id"]
            except (OSError, ValueError) as e:
                messagebox.showerror("Perfil", f"No se pudo guardar el perfil:\n{e}")
                return
            cfg["perfil"], cfg["version"] = pid, vid
            guardar_config(cfg)
            cerrar()
            refrescar_lista(seleccion=pid)

        def eliminar_p():
            mb = tam_bytes(ruta_perfil(perfil["id"])) / 1048576
            if not messagebox.askyesno(
                    "Eliminar perfil",
                    f"¿Eliminar el perfil «{perfil['nombre']}»?\n\nSe borra su carpeta de juego (mods, mundos, opciones y "
                    f"capturas): {mb:.0f} MB.\nNo se puede deshacer. La versión de Minecraft no se borra.",
                    icon="warning", default="no"):
                return
            try:
                eliminar_perfil(perfil["id"])
            except (OSError, ValueError) as e:
                messagebox.showerror("Perfil", f"No se pudo eliminar el perfil:\n{e}")
                return
            if cfg["perfil"] == perfil["id"]:
                cfg["perfil"] = ""
            cerrar()
            refrescar_lista()

        btn_mods = boton(panel, "GESTIÓN DE MODS" if editar else "GESTIÓN DE MODS  (disponible al guardar el perfil)",
                         "#2a3d2a", "#3a5a3a", ("Segoe UI", 10, "bold"),
                         (lambda: dialogo_mods(perfil)) if editar else (lambda: None))
        if not editar:
            btn_mods.configure(state="disabled")
        b_ok = boton(panel, "GUARDAR" if editar else "CREAR PERFIL", C_VERDE, C_VERDE_H, ("Segoe UI", 12, "bold"), guardar_p,
                     fg="#0c1a0c")
        b_cancel = boton(panel, "Cancelar", "#2a3d2a", "#3a5a3a", ("Segoe UI", 11), cerrar)
        b_del = boton(panel, "Eliminar perfil", "#6e2a2a", "#8e3a3a", ("Segoe UI", 9), eliminar_p) if editar else None
        atajos["enter"], atajos["esc"] = guardar_p, cerrar
        acomodar()
        recargar()
        entrada.focus_set()

    # ----- gestión de mods del perfil -----
    def tarjeta_opcion(padre, titulo_, desc, comando, activa=True):
        """Opción grande con título y descripción (pantalla de Gestión de mods). Si no está activa, se ve apagada."""
        base, sobre = ("#1f3a1f", "#2d5a2d") if activa else ("#182218", "#182218")
        marco = tk.Frame(padre, bg=base, highlightthickness=1, highlightbackground=C_BORDE if activa else "#2a3a2a",
                         cursor="hand2" if activa else "")
        t = tk.Label(marco, text=titulo_, font=("Segoe UI", 12, "bold"), bg=base,
                     fg="white" if activa else "#6f826f", anchor="w")
        d = tk.Label(marco, text=desc, font=("Segoe UI", 9), bg=base, fg=C_GRIS if activa else "#586a58",
                     anchor="w", justify="left")
        t.pack(fill="x", padx=16, pady=(10, 0))
        d.pack(fill="x", padx=16, pady=(2, 10))
        if activa:
            def pintar(color):
                for w in (marco, t, d):
                    w.configure(bg=color)
            for w in (marco, t, d):
                w.bind("<Enter>", lambda _e: pintar(sobre))
                w.bind("<Leave>", lambda _e: pintar(base))
                w.bind("<Button-1>", lambda _e: comando())
        return marco

    def dialogo_mods(perfil):
        """Pantalla de Gestión de mods del perfil: Administrar mods / Crear modpack / Utilizar modpack (o, si el perfil
        ya tiene uno, el acceso a su modpack)."""
        previos = dict(atajos)
        perfil = leer_perfil(perfil["id"]) or perfil   # puede haber cambiado (modpack) desde que se abrió el perfil
        carpeta = carpeta_mods(perfil)
        mp = perfil.get("modpack") or {}
        rol = mp.get("rol")
        panel, x0, y0, _t = nuevo_panel(560, 372)
        panel.create_text(x0 + 24, y0 + 32, text="GESTIÓN DE MODS", anchor="w", font=("Segoe UI", 14, "bold"), fill="white")
        panel.create_text(x0 + 24, y0 + 56, text=f"Perfil «{perfil['nombre']}»  ·  Minecraft {perfil['version']}",
                          anchor="w", font=("Segoe UI", 9), fill=C_GRIS)

        def volver():
            atajos.update(previos)
            panel.destroy()

        colocar(tarjeta_opcion(panel, "Administrar mods",
                               "Ver, activar, desactivar, agregar o eliminar los mods de este perfil.",
                               lambda: dialogo_admin_mods(perfil, carpeta)), x0, y0, 24, 86, 512, 66)
        if rol == "creador":
            c2 = tarjeta_opcion(panel, f"Mi modpack  ·  {mp['codigo']}",
                                "Ver el código, publicar cambios o dejar de compartir.",
                                lambda: dialogo_modpack(perfil["id"]))
            c3 = tarjeta_opcion(panel, "Utilizar modpack", "No disponible: este perfil es el creador de un modpack.",
                                None, activa=False)
        elif rol == "usuario":
            c2 = tarjeta_opcion(panel, "Crear modpack", "No disponible: este perfil está conectado a un modpack.",
                                None, activa=False)
            c3 = tarjeta_opcion(panel, f"Modpack conectado  ·  {mp.get('nombre', '')}",
                                f"Código {mp['codigo']}  ·  buscar actualizaciones o desconectar.",
                                lambda: dialogo_modpack(perfil["id"]))
        else:
            c2 = tarjeta_opcion(panel, "Crear modpack",
                                "Compartí los mods de este perfil con un código para que otros se conecten.",
                                lambda: dialogo_crear_modpack(perfil["id"]))
            c3 = tarjeta_opcion(panel, "Utilizar modpack",
                                "Conectá este perfil al modpack de otra persona con su código.",
                                lambda: dialogo_usar_modpack(perfil["id"]))
        colocar(c2, x0, y0, 24, 164, 512, 66)
        colocar(c3, x0, y0, 24, 242, 512, 66)
        colocar(boton(panel, "←  Volver", "#2a3d2a", "#3a5a3a", ("Segoe UI", 10), volver), x0, y0, 24, 326, 130, 32)
        atajos["enter"], atajos["esc"] = None, volver

    def dialogo_admin_mods(perfil, carpeta):
        """Lista de los mods de la carpeta del perfil, con activar/desactivar, agregar, eliminar y abrir la carpeta."""
        previos = dict(atajos)
        AW, AH = 760, 470
        panel, x0, y0, _t = nuevo_panel(AW, AH)

        def poner(w, x, y, ancho=None, alto=None, **kw):
            colocar(w, x0, y0, x, y, ancho, alto, **kw)

        panel.create_text(x0 + 24, y0 + 30, text="ADMINISTRAR MODS", anchor="w", font=("Segoe UI", 13, "bold"), fill="white")
        panel.create_text(x0 + 24, y0 + 52, text=carpeta, anchor="w", font=("Segoe UI", 8), fill="#6f826f")
        lbl_total = tk.Label(panel, text="", font=("Segoe UI", 9, "bold"), bg="#142016", fg=C_GRIS)
        poner(lbl_total, AW - 24, 24, anchor="ne")

        columnas = (("estado", "Estado", 92), ("nombre", "Nombre", 226), ("version", "Versión", 150),
                    ("archivo", "Archivo", 168), ("tam", "Tamaño", 60))
        arbol = ttk.Treeview(panel, columns=[c[0] for c in columnas], show="headings", selectmode="extended",
                             style="Pipo.Treeview")
        for k, titulo_c, ancho_c in columnas:
            arbol.heading(k, text=titulo_c, anchor="w")
            arbol.column(k, width=ancho_c, minwidth=50, anchor="w", stretch=(k == "nombre"))
        arbol.tag_configure("off", foreground="#7d8f7d")
        barra_v = ttk.Scrollbar(panel, orient="vertical", command=arbol.yview, style="Pipo.Vertical.TScrollbar")
        arbol.configure(yscrollcommand=barra_v.set)
        poner(arbol, 24, 76, AW - 48 - 16, 266)
        poner(barra_v, AW - 24 - 16, 76, 16, 266)
        lbl_msg = tk.Label(panel, text="", font=("Segoe UI", 9), bg="#142016", fg=C_GRIS, anchor="w", justify="left",
                           wraplength=AW - 48)
        poner(lbl_msg, 24, 402, AW - 48, 18)

        datos = {}   # iid de la fila -> mod
        carga = {"ocupado": False, "otra": False}

        def llenar(mods, reseleccionar=()):
            arbol.delete(*arbol.get_children())
            datos.clear()
            elegir = []
            for i, m in enumerate(mods):
                iid = str(i)
                datos[iid] = m
                arbol.insert("", "end", iid=iid, tags=() if m["activo"] else ("off",),
                             values=("Activo" if m["activo"] else "Desactivado", m["nombre"], m["version"] or "—",
                                     m["archivo"], fmt_tam(m["tam"])))
                if m["archivo"] in reseleccionar:
                    elegir.append(iid)
            if elegir:
                arbol.selection_set(elegir)
                arbol.see(elegir[0])
            activos = sum(1 for m in mods if m["activo"])
            lbl_total.configure(text=f"{len(mods)} mods  ·  {activos} activos")
            if not mods:
                lbl_msg.configure(text="Todavía no hay mods en esta carpeta. Usá «Agregar mods…» o copiá archivos "
                                       ".jar a la carpeta.")
            else:
                al_seleccionar()

        def cargar(reseleccionar=()):
            """Lee la carpeta en segundo plano (abrir cada .jar para leer su nombre puede tardar con muchos mods)."""
            if carga["ocupado"]:
                carga["otra"] = True
                return
            carga["ocupado"] = True
            lbl_msg.configure(text="Leyendo mods…")
            r = {}

            def hilo():
                r["mods"] = listar_mods(carpeta, cache_mods)
                r["fin"] = True
            threading.Thread(target=hilo, daemon=True).start()

            def esperar():
                if not panel.winfo_exists():
                    return
                if not r.get("fin"):
                    panel.after(80, esperar)
                    return
                carga["ocupado"] = False
                llenar(r["mods"], reseleccionar)
                if carga["otra"]:
                    carga["otra"] = False
                    cargar(reseleccionar)
            esperar()

        def elegidos():
            return [datos[i] for i in arbol.selection() if i in datos]

        def al_seleccionar(_e=None):
            ms = elegidos()
            if len(ms) == 1:
                m = ms[0]
                lbl_msg.configure(text=f"{m['archivo']}  ·  {fmt_tam(m['tam'])}"
                                       + ("" if m["activo"] else "  ·  desactivado (el juego lo ignora)"))
            elif ms:
                lbl_msg.configure(text=f"{len(ms)} mods seleccionados")
            elif datos:
                lbl_msg.configure(text="Elegí uno o varios mods de la lista (doble clic para activar o desactivar).")
        arbol.bind("<<TreeviewSelect>>", al_seleccionar)

        def alternar():
            ms = elegidos()
            if not ms:
                lbl_msg.configure(text="Elegí uno o varios mods de la lista.")
                return
            fallos, nuevos = [], set()
            for m in ms:
                try:
                    nuevos.add(os.path.basename(alternar_mod(m["ruta"])))
                except OSError as e:
                    fallos.append(f"{m['archivo']}: {e}")
            cargar(nuevos)
            if fallos:
                messagebox.showwarning("Mods", "No se pudo cambiar:\n" + "\n".join(fallos[:8]))

        def doble_clic(e):
            if arbol.identify_region(e.x, e.y) == "cell":
                alternar()
        arbol.bind("<Double-1>", doble_clic)

        def agregar():
            rutas = filedialog.askopenfilenames(parent=ventana, title="Elegí los mods (.jar) a agregar",
                                                filetypes=[("Mods (.jar)", "*.jar"), ("Todos los archivos", "*.*")])
            if not rutas:
                return
            try:
                copiados, omitidos = agregar_mods(carpeta, rutas)
            except OSError as e:
                messagebox.showerror("Mods", f"No se pudo usar la carpeta de mods:\n{e}")
                return
            cargar(set(copiados))
            if omitidos:
                messagebox.showinfo("Mods", "No se agregaron:\n" + "\n".join(f"•  {n}: {m}" for n, m in omitidos[:10]),
                                    parent=ventana)

        def eliminar():
            ms = elegidos()
            if not ms:
                lbl_msg.configure(text="Elegí uno o varios mods de la lista.")
                return
            lista = "\n".join("•  " + m["nombre"] for m in ms[:8]) + (f"\n…y {len(ms) - 8} más" if len(ms) > 8 else "")
            if not messagebox.askyesno("Eliminar mods", f"¿Eliminar {len(ms)} mod(s) de este perfil?\n\n{lista}\n\n"
                                       "El archivo se borra de la carpeta y no se puede deshacer.",
                                       icon="warning", default="no"):
                return
            fallos = []
            for m in ms:
                try:
                    eliminar_mod(m["ruta"])
                except (OSError, ValueError) as e:
                    fallos.append(f"{m['archivo']}: {e}")
            cargar()
            if fallos:
                messagebox.showwarning("Mods", "No se pudo eliminar:\n" + "\n".join(fallos[:8]))

        def volver():
            atajos.update(previos)
            panel.destroy()

        BW, GAP = 165, 12
        for i, (texto_b, cmd, col, colh) in enumerate((
                ("Abrir carpeta", lambda: abrir_carpeta(carpeta), "#2a3d2a", "#3a5a3a"),
                ("Agregar mods…", agregar, C_VERDE, C_VERDE_H),
                ("Activar / Desactivar", alternar, "#2a3d2a", "#3a5a3a"),
                ("Eliminar", eliminar, "#6e2a2a", "#8e3a3a"))):
            poner(boton(panel, texto_b, col, colh, ("Segoe UI", 10, "bold" if col == C_VERDE else "normal"), cmd,
                        fg="#0c1a0c" if col == C_VERDE else "white"), 24 + i * (BW + GAP), 350, BW, 34)
        poner(boton(panel, "←  Volver", "#2a3d2a", "#3a5a3a", ("Segoe UI", 10), volver), 24, 428, 130, 30)
        atajos["enter"], atajos["esc"] = None, volver
        cargar()

    # ----- modpacks: crear, utilizar, publicar, sincronizar -----
    def cerrar_paneles():
        """Cierra todas las pantallas apiladas (perfil, gestión de mods...) y vuelve a la ventana principal."""
        for w in ventana.winfo_children():
            if getattr(w, "es_panel", False):
                w.destroy()
        atajos["enter"] = atajos["esc"] = None

    def msg_error(e):
        return str(e) if isinstance(e, ErrorModpack) else f"Ocurrió un error:\n{explicar_error(e)}"

    def alerta_mods(nombres, creador=False, fallos=()):
        """Pantalla con los mods que no se pudieron encontrar (nombres) y los que se encontraron pero no se
        pudieron descargar (fallos, con el motivo). Espera a que se cierre."""
        panel, x0, y0, _t = nuevo_panel(520, 450)
        panel.create_text(x0 + 24, y0 + 36, text="Atención", anchor="w", font=("Segoe UI", 16, "bold"), fill=C_AMBAR)
        panel.create_text(x0 + 24, y0 + 66, anchor="w", font=("Segoe UI", 10), fill="white",
                          text=("Estos mods no fueron posibles de encontrar:" if nombres else
                                "Estos mods se encontraron, pero no se pudieron descargar:"))
        cuadro = tk.Text(panel, font=("Segoe UI", 10), bg=C_CAMPO, fg="white", relief="flat", bd=0, wrap="word",
                         padx=10, pady=8, cursor="arrow")
        sb = ttk.Scrollbar(panel, orient="vertical", command=cuadro.yview, style="Pipo.Vertical.TScrollbar")
        cuadro.configure(yscrollcommand=sb.set)
        colocar(cuadro, x0, y0, 24, 86, 456, 214)
        colocar(sb, x0, y0, 482, 86, 14, 214)
        texto_l = "\n".join("•  " + n for n in nombres)
        if fallos:
            texto_l += ("\n\n" if nombres else "") + ("Se encontraron, pero no se pudieron descargar:\n" if nombres else "") \
                + "\n".join("•  " + n for n in fallos)
        cuadro.insert("1.0", texto_l)
        cuadro.configure(state="disabled")
        pie = ("No se incluyen en el modpack: quienes se conecten no los van a recibir. Para compartirlos hay que "
               "pasárselos por otro medio." if creador else
               "Contactá con el creador del modpack, enviale esto como captura para que pueda ayudarte."
               + (" Los que no se pudieron descargar se reintentan solos la próxima vez que juegues." if fallos else ""))
        panel.create_text(x0 + 24, y0 + 312, text=pie, anchor="nw", width=472, font=("Segoe UI", 8), fill="#7d8f7d")
        var = tk.IntVar(value=0)
        previos = dict(atajos)

        def cerrar():
            if var.get() == 0:
                var.set(1)
        colocar(boton(panel, "Entendido", C_VERDE, C_VERDE_H, ("Segoe UI", 11, "bold"), cerrar, fg="#0c1a0c"),
                x0, y0, 190, 392, 140, 36)
        atajos["enter"] = atajos["esc"] = cerrar
        panel.bind("<Destroy>", lambda e: e.widget is panel and var.get() == 0 and var.set(1))
        panel.focus_set()
        try:
            ventana.wait_variable(var)
        except tk.TclError as _err:
            anotar_error("main.alerta_mods", _err)
            return
        if panel.winfo_exists():
            panel.destroy()
            atajos.update(previos)

    def texto_cambios(c):
        def bloque(titulo_b, lista):
            if not lista:
                return []
            return [titulo_b] + ["     " + n for n in lista[:6]] + ([f"     …y {len(lista) - 6} más"] if len(lista) > 6 else [])
        t = (bloque("Agregados:", c["agregados"]) + bloque("Actualizados:", c["cambiados"])
             + bloque("Quitados:", c["quitados"]))
        if c["version"]:
            t.append("Cambió la versión de Minecraft o del cargador del perfil.")
        return "\n".join(t)

    def consultar_cambios(pid, al_terminar):
        """Compara los mods del perfil creador con lo publicado (con barra de progreso). al_terminar(cambios|None)."""
        def job(inst):
            inst._fase("Modpack", "Buscando cambios en tus mods…")
            p = leer_perfil(pid)
            return cambios_sin_publicar(p["modpack"].get("publicado"), listar_mods(carpeta_mods(p), cache_mods), p["version"])

        def fin(salida):
            if "error" in salida:
                messagebox.showerror("Modpack", msg_error(salida["error"]))
            al_terminar(salida.get("res"))
        correr_trabajo(job, fin)

    def publicar_ui(pid, nuevo=False, nombre=None, luego=None):
        """Publica el modpack (con progreso). luego(resultado|None) al terminar; muestra la alerta de mods no encontrados."""
        def fin(salida):
            if salida.get("cancelado"):
                messagebox.showinfo("Modpack", "Se canceló: el modpack no se publicó.")
                if luego:
                    luego(None)
                return
            if "error" in salida:
                messagebox.showerror("Modpack", "No se pudo publicar el modpack.\n\n" + msg_error(salida["error"]),
                                     parent=ventana)
                if luego:
                    luego(None)
                return
            refrescar_lista(seleccion=pid)
            r = salida["res"]
            if r["omitidos"]:
                alerta_mods(r["omitidos"], creador=True)
            if luego:
                luego(r)
        correr_trabajo(lambda inst: inst.publicar_modpack(pid, nombre, nuevo), fin)

    def pack_perdido(pid):
        """El modpack ya no existe en el servidor (el creador lo eliminó o dejó de abrir el launcher): se avisa y el
        perfil se desconecta, conservando los mods que tiene."""
        p = leer_perfil(pid)
        mp = (p or {}).get("modpack") or {}
        if not p or mp.get("rol") != "usuario":
            return
        messagebox.showwarning(
            "Modpack no disponible",
            f"¡Atención!\n\nEl modpack «{mp.get('nombre', '')}» que utilizabas para el perfil «{p['nombre']}» ya no se "
            "encuentra disponible.\n\nPuede que su creador lo haya eliminado o que haya dejado de usar el launcher.\n\n"
            "Tu perfil se desconectó del modpack y conserva los mods que ya tenía, pero no va a recibir más cambios. "
            f"Si el creador publica uno nuevo, pedile el código y conectalo con «Utilizar modpack».\n\nCódigo anterior: {mp['codigo']}",
            parent=ventana)
        actualizar_perfil(pid, modpack=None)
        refrescar_lista(seleccion=pid)

    def sincronizar_ui(pid, luego=None, forzar=False, manual=False):
        """Deja los mods del perfil igual que el modpack (con progreso). 'luego' sigue con el juego; manual = lo pidió
        el jugador (se muestran resultados aunque no haya cambios)."""
        def seguir():
            if luego:
                luego()

        def fin(salida):
            if salida.get("cancelado"):
                messagebox.showinfo("Modpack", "Se canceló la actualización del modpack.\nSe retoma la próxima vez.",
                                    parent=ventana)
                return
            if "error" in salida:
                messagebox.showerror("Modpack", msg_error(salida["error"]))
                if luego and messagebox.askyesno("Modpack", "¿Jugar de todos modos?"):
                    luego()
                return
            r = salida["res"]
            est = r["estado"]
            dias = r.get("inactivo_dias") or 0
            if dias >= 45 and pid not in estado["inactivos_avisados"]:
                estado["inactivos_avisados"].add(pid)
                messagebox.showwarning("Modpack", f"El creador de este modpack no abre el launcher hace {dias} días.\n\n"
                                       "Si pasan 90 días sin actividad, el modpack se elimina solo. Tus mods actuales "
                                       "no se pierden.")
            if est == "sin_conexion":
                if manual:
                    messagebox.showwarning("Modpack", r["mensaje"])
                else:
                    estado["aviso"] = "Sin conexión con el modpack: se juega con los mods actuales."
                    cambiar_texto(linea, estado["aviso"])
                seguir()
            elif est == "inexistente":
                pack_perdido(pid)
                seguir()
            elif est == "al_dia":
                if manual:
                    messagebox.showinfo("Modpack", "Tu perfil ya está al día con el modpack.")
                seguir()
            elif est == "actualizado":
                aplicar_sync(pid, r, luego, manual)
            else:
                seguir()
        correr_trabajo(lambda inst: inst.sincronizar_perfil(pid, forzar), fin)

    def aplicar_sync(pid, r, luego, manual):
        p = leer_perfil(pid)
        if not p:
            return
        m = r["manifiesto"]
        mp = dict(p["modpack"])
        mp.update(nombre=m["nombre"], archivos=r["archivos"])
        avisar = list(m["omitidos"]) if (manual or m["omitidos"] != mp.get("avisados")) else []   # no repetir el mismo aviso
        mp["avisados"] = list(m["omitidos"])
        if not r["errores"]:
            mp["rev"] = r["rev"]   # con errores no se anota: se reintenta en el próximo inicio
        cambios = {"modpack": mp}
        cambio_version = m["version"] != p["version"]
        if cambio_version:
            cambios.update(version=m["version"], loader=m["loader"])
        actualizar_perfil(pid, **cambios)
        refrescar_lista(seleccion=pid)
        fallos = [f"{n}  —  {explicar_error(r.get('motivos', {}).get(n) or 'error de descarga')}" for n in r["errores"]]
        if avisar or fallos:
            alerta_mods(avisar, fallos=fallos)
        if cambio_version:
            messagebox.showinfo("Modpack", f"El modpack «{m['nombre']}» usa Minecraft {m['version']}"
                                + (f" con {m['loader']['tipo'].capitalize()}" if m["loader"] else "")
                                + ".\nTu perfil se actualizó a esa versión.")
        resumen = (f"Modpack «{m['nombre']}» al día.\n\n  •  Mods descargados o actualizados: {r['descargados']}\n"
                   f"  •  Mods quitados: {len(r['borrados'])}")
        if luego:
            actual = perfil_actual()
            if cambio_version and actual and actual["version"] in estado["no_inst"]:
                descargar_y_lanzar()   # la versión/cargador nuevo todavía no está instalado: se instala y se juega
            else:
                luego()
        elif manual:
            extra = ("\n\nTocá «DESCARGAR Y JUGAR» para instalar la versión del modpack."
                     if cambio_version and (perfil_actual() or {}).get("version") in estado["no_inst"] else "")
            messagebox.showinfo("Modpack", resumen + extra)

    def antes_de_jugar(siguiente):
        """Antes de arrancar: si el perfil está conectado a un modpack lo actualiza; si es el creador y hay cambios sin
        publicar, pregunta si publicarlos."""
        p = perfil_actual()
        mp = (p or {}).get("modpack")
        if not p or not mp or not URL_MODPACK_API:
            siguiente()
            return
        if mp.get("rol") == "usuario":
            sincronizar_ui(p["id"], siguiente)
        elif mp.get("rol") == "creador":
            def decidir(c):
                if not c or not hay_cambios(c):
                    siguiente()
                    return
                r = messagebox.askyesnocancel(
                    f"Modpack «{mp.get('nombre', '')}»",
                    "Hiciste cambios en los mods de tu modpack que todavía no están publicados:\n\n"
                    f"{texto_cambios(c)}\n\n¿Publicarlos para los usuarios conectados?\n\n"
                    "Sí = publicar y jugar\nNo = jugar sin publicar (te lo vuelvo a preguntar la próxima vez)\n"
                    "Cancelar = no jugar")
                if r is None:
                    return
                if r:
                    publicar_ui(p["id"], luego=lambda _r: siguiente())
                else:
                    siguiente()
            consultar_cambios(p["id"], decidir)
        else:
            siguiente()

    def revisar_modpacks_al_abrir():
        """Al abrir el launcher: SOLO si hay perfiles conectados a un modpack, mira (sin descargar nada) si cambió.
        Los cambios se aplican solos al jugar ese perfil."""
        ligados = [p for p in estado["perfiles"] if (p.get("modpack") or {}).get("rol") == "usuario"]
        creados = [p for p in estado["perfiles"] if (p.get("modpack") or {}).get("rol") == "creador"]
        if not (ligados or creados) or not URL_MODPACK_API:
            return
        r = {}

        def hilo():
            pend, perdidos, perdidos_c = [], [], []
            for p in ligados:
                mp = p["modpack"]
                try:
                    rev = int(api_modpack("GET", f"/pack/{mp['codigo']}/rev", timeout=10).get("rev") or 0)
                    if rev != int(mp.get("rev") or 0) or not lock_integro(carpeta_mods(p), mp.get("archivos") or {}):
                        pend.append(p["nombre"])
                except ErrorModpack as e:
                    if e.http == 404 and e.servidor:
                        perdidos.append(p["id"])
            for p in creados:   # «sigo vivo»: mientras el creador abre el launcher, su modpack no caduca
                mp = p["modpack"]
                try:
                    api_modpack("PUT", f"/pack/{mp['codigo']}/latido", clave=desproteger(mp["clave"]), timeout=10)
                except ErrorModpack as e:
                    if e.http == 404 and e.servidor:
                        perdidos_c.append(p["id"])
                except Exception as _err:
                    anotar_error("main.revisar_modpacks_al_abrir.hilo", _err)
                    pass
            r["pend"], r["perdidos"], r["perdidos_c"], r["fin"] = pend, perdidos, perdidos_c, True
        threading.Thread(target=hilo, daemon=True).start()

        def sondear():
            if not r.get("fin"):
                ventana.after(200, sondear)
                return
            for pid in r["perdidos"]:
                pack_perdido(pid)
            for pid in r["perdidos_c"]:
                p = leer_perfil(pid)
                if p and (p.get("modpack") or {}).get("rol") == "creador":
                    messagebox.showwarning(
                        "Modpack eliminado", f"El modpack «{p['modpack'].get('nombre', '')}» de tu perfil «{p['nombre']}» ya no "
                        "existe en el servidor (los modpacks se eliminan solos si el creador pasa 90 días sin abrir el "
                        "launcher).\n\nPodés crear uno nuevo desde «Gestión de mods → Crear modpack»; los usuarios "
                        "tendrán que conectarse con el código nuevo.")
                    actualizar_perfil(pid, modpack=None)
                    refrescar_lista(seleccion=pid)
            if r["pend"]:
                estado["aviso_mp"] = (f"Hay cambios en el modpack del perfil «{r['pend'][0]}»: se actualiza solo al jugar."
                                      if len(r["pend"]) == 1 else
                                      f"Hay cambios en los modpacks de {len(r['pend'])} perfiles: se actualizan solos al jugar.")
                if not estado["inst"]:
                    estado["aviso"] = estado["aviso_mp"]
                    cambiar_texto(linea, estado["aviso"])
        sondear()

    def dialogo_modpack(pid):
        """El modpack del perfil: su código y las acciones del creador / del usuario conectado."""
        p = leer_perfil(pid)
        mp = (p or {}).get("modpack") or {}
        if not p or mp.get("rol") not in ("creador", "usuario"):
            return
        creador = mp["rol"] == "creador"
        previos = dict(atajos)
        panel, x0, y0, _t = nuevo_panel(560, 340)
        panel.create_text(x0 + 24, y0 + 32, text="MI MODPACK" if creador else "MODPACK CONECTADO", anchor="w",
                          font=("Segoe UI", 14, "bold"), fill="white")
        panel.create_text(x0 + 24, y0 + 58, text=f"«{mp.get('nombre', '')}»  ·  Perfil «{p['nombre']}»", anchor="w",
                          font=("Segoe UI", 9), fill=C_GRIS)
        panel.create_text(x0 + 24, y0 + 92, text="CÓDIGO", anchor="w", font=("Segoe UI", 8, "bold"), fill=C_GRIS)
        panel.create_text(x0 + 24, y0 + 122, text=mp["codigo"], anchor="w", font=("Consolas", 24, "bold"), fill=C_VERDE)
        panel.create_text(x0 + 24, y0 + 158, anchor="nw", width=512, font=("Segoe UI", 9), fill=C_GRIS,
                          text=("Pasale este código a quienes quieras: lo usan en «Utilizar modpack». Cuando agregues, "
                                "actualices o quites mods, publicá los cambios y a ellos les llegan solos antes de jugar."
                                if creador else
                                "Antes de jugar este perfil se comprueba si el creador cambió algo y se descargan o quitan "
                                "los mods que correspondan. Tus mods propios no se tocan."))
        lbl = tk.Label(panel, text="", font=("Segoe UI", 9, "bold"), bg="#142016", fg=C_VERDE, anchor="w")
        colocar(lbl, x0, y0, 24, 214, 512, 18)

        def copiar():
            ventana.clipboard_clear()
            ventana.clipboard_append(mp["codigo"])
            lbl.configure(text="¡Código copiado!")

        def volver():
            atajos.update(previos)
            panel.destroy()

        def publicar():
            cerrar_paneles()
            consultar_cambios(pid, lambda c: _tras_consulta(c))

            def _tras_consulta(c):
                if c is None:
                    return
                if not hay_cambios(c):
                    messagebox.showinfo("Modpack", "No hay cambios sin publicar: el modpack está al día.")
                    return
                if messagebox.askyesno("Publicar cambios", "Estos cambios todavía no están publicados:\n\n"
                                       f"{texto_cambios(c)}\n\n¿Publicarlos para los usuarios conectados?"):
                    publicar_ui(pid, luego=lambda r: dialogo_modpack(pid) if r else None)

        def dejar_de_compartir():
            if not messagebox.askyesno(
                    "Dejar de compartir", "¿Eliminar el modpack y su código?\n\nQuienes están conectados conservan los mods que "
                    "ya tienen, pero dejan de recibir cambios.\nNo se puede deshacer.", icon="warning", default="no",
                    parent=ventana):
                return
            lbl.configure(text="Eliminando…", fg=C_GRIS)
            r = {}

            def hilo():
                try:
                    api_modpack("DELETE", f"/pack/{mp['codigo']}", clave=desproteger(mp["clave"]))
                except ErrorModpack as e:
                    if e.http != 404:
                        r["err"] = e
                r["fin"] = True
            threading.Thread(target=hilo, daemon=True).start()

            def esperar():
                if not panel.winfo_exists():
                    return
                if not r.get("fin"):
                    panel.after(100, esperar)
                    return
                if "err" in r:
                    lbl.configure(text="")
                    messagebox.showerror("Modpack", msg_error(r["err"]))
                    return
                actualizar_perfil(pid, modpack=None)
                refrescar_lista(seleccion=pid)
                cerrar_paneles()
                messagebox.showinfo("Modpack", "El modpack se eliminó.")
            esperar()

        def desconectar():
            if not messagebox.askyesno(
                    "Desconectar", "¿Desconectar este perfil del modpack?\n\nLos mods que ya están en la carpeta se quedan "
                    "tal cual; solo dejan de actualizarse solos."):
                return
            actualizar_perfil(pid, modpack=None)
            refrescar_lista(seleccion=pid)
            cerrar_paneles()

        def buscar():
            cerrar_paneles()
            sincronizar_ui(pid, None, forzar=True, manual=True)

        acciones = ((("Copiar código", copiar, "#2a3d2a", "#3a5a3a"), ("Publicar cambios", publicar, C_VERDE, C_VERDE_H),
                     ("Dejar de compartir", dejar_de_compartir, "#6e2a2a", "#8e3a3a")) if creador else
                    (("Copiar código", copiar, "#2a3d2a", "#3a5a3a"), ("Buscar actualizaciones", buscar, C_VERDE, C_VERDE_H),
                     ("Desconectar", desconectar, "#6e2a2a", "#8e3a3a")))
        for i, (t, cmd, col, colh) in enumerate(acciones):
            colocar(boton(panel, t, col, colh, ("Segoe UI", 10, "bold" if col == C_VERDE else "normal"), cmd,
                          fg="#0c1a0c" if col == C_VERDE else "white"), x0, y0, 24 + i * 176, 246, 160, 34)
        colocar(boton(panel, "←  Volver", "#2a3d2a", "#3a5a3a", ("Segoe UI", 10), volver), x0, y0, 24, 294, 130, 32)
        atajos["enter"], atajos["esc"] = None, volver

    def dialogo_crear_modpack(pid):
        p = leer_perfil(pid)
        previos = dict(atajos)
        panel, x0, y0, _t = nuevo_panel(560, 330)
        panel.create_text(x0 + 24, y0 + 32, text="CREAR MODPACK", anchor="w", font=("Segoe UI", 14, "bold"), fill="white")
        panel.create_text(x0 + 24, y0 + 56, text=f"Perfil «{p['nombre']}»  ·  Minecraft {p['version']}", anchor="w",
                          font=("Segoe UI", 9), fill=C_GRIS)
        panel.create_text(x0 + 24, y0 + 84, anchor="nw", width=512, font=("Segoe UI", 9), fill=C_GRIS,
                          text="Se identifican los mods activos de este perfil y se publica la lista con un código único. "
                               "Quienes usen ese código reciben los mismos mods y, cuando vos los cambies, se actualizan "
                               "solos. Los mods que no se puedan encontrar en Modrinth no se incluyen (te aviso cuáles).")
        panel.create_text(x0 + 24, y0 + 162, text="NOMBRE DEL MODPACK", anchor="w", font=("Segoe UI", 8, "bold"), fill=C_GRIS)
        var = tk.StringVar(value=p["nombre"])
        entrada = tk.Entry(panel, textvariable=var, font=("Segoe UI", 12), bg=C_CAMPO, fg="white", insertbackground="white",
                           relief="flat", highlightthickness=1, highlightbackground=C_BORDE, highlightcolor=C_VERDE)
        colocar(entrada, x0, y0, 24, 178, 512, 32)
        lbl = tk.Label(panel, text="", font=("Segoe UI", 9), bg="#142016", fg="#e07a7a", anchor="w", justify="left",
                       wraplength=512)
        colocar(lbl, x0, y0, 24, 220, 512, 34)

        def volver():
            atajos.update(previos)
            panel.destroy()

        def crear():
            nombre = " ".join(var.get().split())
            if not nombre:
                lbl.configure(text="Escribí un nombre para el modpack.")
                return
            if not URL_MODPACK_API:
                lbl.configure(text="El servidor de modpacks todavía no está configurado (URL_MODPACK_API).")
                return
            if not any(m["activo"] for m in listar_mods(carpeta_mods(p), cache_mods)):
                lbl.configure(text="Este perfil no tiene mods activos. Agregá mods desde «Administrar mods».")
                return
            cerrar_paneles()
            publicar_ui(pid, nuevo=True, nombre=nombre, luego=lambda r: dialogo_modpack(pid) if r else None)

        colocar(boton(panel, "CREAR MODPACK", C_VERDE, C_VERDE_H, ("Segoe UI", 11, "bold"), crear, fg="#0c1a0c"),
                x0, y0, 24, 270, 240, 38)
        colocar(boton(panel, "←  Volver", "#2a3d2a", "#3a5a3a", ("Segoe UI", 10), volver), x0, y0, 280, 270, 130, 38)
        atajos["enter"], atajos["esc"] = crear, volver
        entrada.focus_set()
        entrada.icursor("end")

    def dialogo_usar_modpack(pid):
        p = leer_perfil(pid)
        previos = dict(atajos)
        panel, x0, y0, _t = nuevo_panel(560, 330)
        panel.create_text(x0 + 24, y0 + 32, text="UTILIZAR MODPACK", anchor="w", font=("Segoe UI", 14, "bold"), fill="white")
        panel.create_text(x0 + 24, y0 + 56, text=f"Perfil «{p['nombre']}»", anchor="w", font=("Segoe UI", 9), fill=C_GRIS)
        panel.create_text(x0 + 24, y0 + 84, anchor="nw", width=512, font=("Segoe UI", 9), fill=C_GRIS,
                          text="Pegá el código que te pasó el creador del modpack. Este perfil recibe sus mods y se "
                               "mantiene al día solo: antes de jugar se descargan o quitan los que correspondan.")
        panel.create_text(x0 + 24, y0 + 150, text="CÓDIGO DEL MODPACK", anchor="w", font=("Segoe UI", 8, "bold"), fill=C_GRIS)
        var = tk.StringVar()
        entrada = tk.Entry(panel, textvariable=var, font=("Consolas", 16, "bold"), bg=C_CAMPO, fg=C_VERDE,
                           insertbackground="white", relief="flat", highlightthickness=1, highlightbackground=C_BORDE,
                           highlightcolor=C_VERDE)
        colocar(entrada, x0, y0, 24, 166, 512, 40)
        lbl = tk.Label(panel, text="Tiene la forma PIPO-XXXX-XXXX.", font=("Segoe UI", 9), bg="#142016", fg="#7d8f7d",
                       anchor="w", justify="left", wraplength=512)
        colocar(lbl, x0, y0, 24, 214, 512, 34)
        ocupado = [False]

        def volver():
            atajos.update(previos)
            panel.destroy()

        def conectar():
            if ocupado[0]:
                return
            codigo = normalizar_codigo(var.get())
            if not codigo:
                lbl.configure(text="El código no es válido. Tiene la forma PIPO-XXXX-XXXX.", fg="#e07a7a")
                return
            if not URL_MODPACK_API:
                lbl.configure(text="El servidor de modpacks todavía no está configurado (URL_MODPACK_API).", fg="#e07a7a")
                return
            ocupado[0] = True
            lbl.configure(text="Buscando el modpack…", fg=C_GRIS)
            r = {}

            def hilo():
                try:
                    r["m"] = validar_manifiesto(api_modpack("GET", f"/pack/{codigo}").get("manifiesto"))
                except ErrorModpack as e:
                    r["err"] = e
                except Exception as e:
                    r["err"] = ErrorModpack(f"Ocurrió un error: {e}")
                r["fin"] = True
            threading.Thread(target=hilo, daemon=True).start()

            def esperar():
                if not panel.winfo_exists():
                    return
                if not r.get("fin"):
                    panel.after(100, esperar)
                    return
                ocupado[0] = False
                if "err" in r:
                    lbl.configure(text=str(r["err"]), fg="#e07a7a")
                    return
                lbl.configure(text="")
                confirmar(codigo, r["m"])
            esperar()

        def confirmar(codigo, m):
            l = m["loader"]
            lineas = [f"Modpack «{m['nombre']}»",
                      f"Minecraft {l['mc'] if l else m['version']}" + (f"  ·  {l['tipo'].capitalize()}" if l else ""),
                      f"{len(m['mods'])} mods" + (f"  ·  {len(m['omitidos'])} no disponibles" if m["omitidos"] else ""), "",
                      "Al conectarte:",
                      "  •  Se descargan los mods del modpack en la carpeta de mods de este perfil.",
                      "  •  Tus mods propios no se tocan. Los que ya tengas y estén en el modpack pasan a ser "
                      "administrados por él.",
                      "  •  Cuando el creador cambie algo, se actualiza solo antes de jugar."]
            if m["version"] != p["version"]:
                lineas.append(f"  •  Este perfil cambia a la versión {m['version']}.")
            if not messagebox.askyesno("Utilizar modpack", "\n".join(lineas) + "\n\n¿Conectar este perfil?"):
                return
            actualizar_perfil(pid, modpack={"rol": "usuario", "codigo": codigo, "nombre": m["nombre"], "rev": 0,
                                            "archivos": {}})
            cerrar_paneles()
            sincronizar_ui(pid, None, forzar=True, manual=True)

        def pegar(_e=None):
            try:
                var.set(ventana.clipboard_get().strip())
            except tk.TclError as _err:
                anotar_error("main.dialogo_usar_modpack.pegar", _err)
                pass
        colocar(boton(panel, "CONECTAR", C_VERDE, C_VERDE_H, ("Segoe UI", 11, "bold"), conectar, fg="#0c1a0c"),
                x0, y0, 24, 262, 160, 38)
        colocar(boton(panel, "Pegar", "#2a3d2a", "#3a5a3a", ("Segoe UI", 10), pegar), x0, y0, 196, 262, 90, 38)
        colocar(boton(panel, "←  Volver", "#2a3d2a", "#3a5a3a", ("Segoe UI", 10), volver), x0, y0, 298, 262, 130, 38)
        atajos["enter"], atajos["esc"] = conectar, volver
        entrada.focus_set()

    # ----- cuenta Microsoft -----
    def poner_cara(ruta):
        try:
            ventana.cara = ImageTk.PhotoImage(Image.open(ruta).convert("RGBA").resize((26, 26), Image.NEAREST))
            canvas.itemconfigure(img_cara, image=ventana.cara)
        except Exception:
            canvas.itemconfigure(img_cara, image="")

    def mostrar_cuenta():
        """Con sesión: foto + gamertag. Sin sesión: «Sin sesión» (se juega offline)."""
        c = estado["cuenta"]
        if not c:
            canvas.itemconfigure(img_cara, state="hidden", image="")
            canvas.itemconfigure(txt_cuenta, text="")
            canvas.itemconfigure(caja_cuenta, state="hidden")
            canvas.itemconfigure(win_usuario, state="normal")
            cambiar_texto(lbl_cuenta, "NOMBRE (OFFLINE)")
            btn_login.configure(text="Iniciar sesión")
            return
        canvas.itemconfigure(win_usuario, state="hidden")
        canvas.itemconfigure(caja_cuenta, state="normal")
        cambiar_texto(lbl_cuenta, "CUENTA")
        canvas.itemconfigure(txt_cuenta, text=nombre_visible(c), fill="white", font=("Segoe UI", 11, "bold"))
        canvas.coords(txt_cuenta, 68, YC)
        canvas.itemconfigure(img_cara, state="normal", image="")
        btn_login.configure(text="Cerrar sesión")
        ruta = ruta_cara(c)
        if os.path.isfile(ruta):
            poner_cara(ruta)
            return
        r = {}

        def bajar():
            r["ruta"] = descargar_cara(c)
            r["fin"] = True
        threading.Thread(target=bajar, daemon=True).start()

        def esperar():
            if not r.get("fin"):
                ventana.after(200, esperar)
            elif r["ruta"] and estado["cuenta"] and estado["cuenta"]["uuid"] == c["uuid"]:
                poner_cara(r["ruta"])
        esperar()

    def alternar_sesion():
        if estado["cuenta"]:
            if messagebox.askyesno("Cerrar sesión", f"¿Cerrar la sesión de {nombre_visible(estado['cuenta'])}?\n\n"
                                   "Se borran los datos guardados de la cuenta. Podés volver a jugar sin cuenta "
                                   "(modo offline con el nombre que escribas) o iniciar sesión de nuevo."):
                borrar_cuenta()
                estado["cuenta"] = estado["sesion"] = None
                mostrar_cuenta()
        else:
            dialogo_sesion()

    def dialogo_sesion(al_terminar=None):
        panel, x0, y0, _t = nuevo_panel(460, 370)
        fondo = "#142016"
        cancelado = threading.Event()
        r = {"d": None, "ses": None, "err": None, "fin": False, "fase": "codigo"}
        panel.create_text(x0 + 230, y0 + 38, text="INICIAR SESIÓN CON MICROSOFT", font=("Segoe UI", 12, "bold"),
                          fill="white")
        lbl_info = tk.Label(panel, text="Pidiendo el código a Microsoft…", font=("Segoe UI", 10), bg=fondo,
                            fg=C_GRIS, wraplength=410, justify="center")
        panel.create_window(x0 + 230, y0 + 86, window=lbl_info, width=420, height=44)
        # El código va en una caja tipo «bloque de código» (se puede seleccionar) con su botón de copiar
        caja = tk.Frame(panel, bg="#0b120b", highlightthickness=1, highlightbackground=C_BORDE)
        panel.create_window(x0 + 230, y0 + 158, window=caja)
        var_codigo = tk.StringVar(value="")
        ent_codigo = tk.Entry(caja, textvariable=var_codigo, font=("Consolas", 26, "bold"), width=11, justify="center",
                              state="readonly", readonlybackground="#0b120b", fg=C_VERDE, relief="flat", bd=0,
                              highlightthickness=0)
        ent_codigo.pack(side="left", padx=(10, 6), pady=8)
        btn_copiar = boton(caja, "COPIAR", "#2a3d2a", "#3a5a3a", ("Segoe UI", 10, "bold"), lambda: copiar_codigo())
        btn_copiar.pack(side="left", padx=(0, 10), ipadx=8, ipady=6)
        btn_copiar.configure(state="disabled")

        def copiar_codigo():
            cod = var_codigo.get()
            if not cod:
                return
            try:
                ventana.clipboard_clear()
                ventana.clipboard_append(cod)
                ventana.update()  # que el portapapeles quede disponible
            except tk.TclError as _err:
                anotar_error("main.dialogo_sesion.copiar_codigo", _err)
            btn_copiar.configure(text="¡COPIADO!")
            ventana.after(1500, lambda: btn_copiar.winfo_exists() and btn_copiar.configure(text="COPIAR"))
        lbl_pasos = tk.Label(panel, text="", font=("Segoe UI", 9), bg=fondo, fg=C_GRIS, wraplength=410, justify="center")
        panel.create_window(x0 + 230, y0 + 232, window=lbl_pasos, width=420, height=48)
        fila_b = tk.Frame(panel, bg=fondo)
        panel.create_window(x0 + 230, y0 + 316, window=fila_b)
        btn_abrir = boton(fila_b, "ABRIR PÁGINA", C_VERDE, C_VERDE_H, ("Segoe UI", 11, "bold"), lambda: abrir_pagina(),
                          fg="#0c1a0c")
        btn_abrir.pack(side="left", padx=5, ipadx=8, ipady=5)
        btn_abrir.configure(state="disabled")
        btn_canc = boton(fila_b, "Cancelar", "#2a3d2a", "#3a5a3a", ("Segoe UI", 10), lambda: cerrar())
        btn_canc.pack(side="left", padx=5, ipadx=8, ipady=5)

        def abrir_pagina():
            d = r["d"]
            if d:
                copiar_codigo()
                abrir_url(d.get("verification_uri") or "https://www.microsoft.com/link")

        def cerrar():
            cancelado.set()
            if panel.winfo_exists():
                panel.destroy()
            atajos["enter"] = atajos["esc"] = None

        def hilo():
            try:
                r["d"] = ms_pedir_codigo()
                tokens = ms_esperar_token(r["d"], cancelado)
                r["fase"] = "cuenta"
                ses = completar_sesion(tokens)
                r["ses"] = ses
                r["cara"] = descargar_cara(ses)
            except ErrorMicrosoft as e:
                r["err"] = str(e)
            except Exception as e:
                anotar_error("main.dialogo_sesion.hilo", e)
                r["err"] = f"Error inesperado: {e}"
            r["fin"] = True
        threading.Thread(target=hilo, daemon=True).start()

        def sondear():
            if not panel.winfo_exists():
                cancelado.set()   # la pantalla se cerró (Escape u otra pantalla): se deja de esperar el inicio de sesión
                return
            d = r["d"]
            if d and not var_codigo.get() and not r["fin"]:
                var_codigo.set(d["user_code"])
                btn_copiar.configure(state="normal")
                lbl_info.configure(text="Abrí la página, escribí este código e iniciá sesión con tu cuenta de Minecraft.")
                lbl_pasos.configure(text="Copiá el código, pegalo en la página de Microsoft («Abrir página» también lo copia).\nEsta pantalla espera hasta que termines.")
                btn_abrir.configure(state="normal")
            if r["fase"] == "cuenta" and not r["fin"]:
                var_codigo.set("")
                btn_copiar.configure(state="disabled")
                btn_abrir.configure(state="disabled")
                lbl_info.configure(text="Verificando tu cuenta de Minecraft…")
                lbl_pasos.configure(text="")
            if not r["fin"]:
                ventana.after(250, sondear)
                return
            if r["err"]:
                if not cancelado.is_set():
                    messagebox.showerror("Iniciar sesión", r["err"])
                    cerrar()
                return
            ses = r["ses"]
            estado["cuenta"] = datos_cuenta(ses)
            estado["sesion"] = ses
            cerrar()
            mostrar_cuenta()
            if al_terminar:
                al_terminar()
        sondear()
        atajos["enter"], atajos["esc"] = None, cerrar

    # ----- trabajos en segundo plano con progreso dentro de la ventana -----
    def bloquear(si):
        entry_usuario.configure(state="disabled" if si else "normal")
        combo.configure(state="disabled" if si else "readonly")
        btn_cfg.configure(state="disabled" if si else "normal")
        btn_login.configure(state="disabled" if si else "normal")
        if si:
            btn_editar.configure(state="disabled")
        if si:
            discord.poner("Preparando el juego", "Descargando archivos", t_launcher)
        else:
            discord_menu()
        canvas.itemconfigure(win_barra, state="normal" if si else "hidden")
        canvas.itemconfigure(win_cancelar, state="normal" if si else "hidden")
        if si:
            canvas.itemconfigure(win_jugar, state="hidden")
            canvas.itemconfigure(win_descargar, state="hidden")
            cambiar_texto(linea, "")
            btn_cancelar.configure(state="normal", text="✕")
        else:
            barra.stop()
            cambiar_texto(linea, estado["aviso"])
            aplicar_boton()

    def pedir_cancelar():
        if estado["inst"] and messagebox.askyesno(
                "Cancelar", "¿Cancelar la descarga?\n\nLo ya descargado se conserva y se retoma después."):
            btn_cancelar.configure(state="disabled", text="…")
            estado["inst"].cancelar()

    def correr_trabajo(trabajo, al_terminar):
        """Corre trabajo(instalador) en un hilo mostrando el progreso. Al terminar llama a
        al_terminar(salida) con salida = {'res'} | {'cancelado'} | {'error'}."""
        inst = Instalador()
        estado["inst"] = inst
        bloquear(True)
        salida, modo = {}, [None]

        def correr():
            try:
                salida["res"] = trabajo(inst)
            except Cancelado:
                salida["cancelado"] = True
            except Exception as e:
                inst._log(traceback.format_exc())
                salida["error"] = e
            finally:
                salida["fin"] = True
        threading.Thread(target=correr, daemon=True).start()

        def sondear():
            s = inst.snapshot()
            cambiar_texto(linea, s["titulo"] + (("  ·  " + s["detalle"]) if s["detalle"] else ""))
            if s["frac"] is None:
                if modo[0] != "ind":
                    barra.configure(mode="indeterminate")
                    barra.start(15)
                    modo[0] = "ind"
            else:
                if modo[0] != "det":
                    barra.stop()
                    barra.configure(mode="determinate")
                    modo[0] = "det"
                barra["value"] = s["frac"] * 100
            if not salida.get("fin"):
                ventana.after(100, sondear)
                return
            estado["inst"] = None
            bloquear(False)
            if estado["cerrando"]:
                ventana.destroy()
                return
            al_terminar(salida)
        sondear()

    def problema(salida, reintentar, aviso_cancelado=None):
        """True si el trabajo se canceló o falló (ya se le avisó al usuario)."""
        if salida.get("cancelado"):
            if aviso_cancelado:
                messagebox.showinfo("Cancelado", aviso_cancelado)
            return True
        if "error" in salida:
            e = salida["error"]
            msg = (f"No se pudo conectar con los servidores de Mojang.\n{explicar_error(e.causa) if e.causa else ''}"
                   if isinstance(e, ErrorRed) else f"Ocurrió un error:\n{explicar_error(e)}")
            if messagebox.askretrycancel("No se pudo completar", msg + "\n\n¿Reintentar?"):
                reintentar()
            return True
        errores = salida["res"]["errores"]
        if errores:
            if messagebox.askretrycancel(
                    "Descarga incompleta",
                    f"No se pudieron descargar {len(errores)} archivos.\n"
                    f"{explicar_error(salida['res'].get('motivo') or '') or 'Revisá tu conexión a internet.'}\n\n¿Reintentar?"):
                reintentar()
            return True
        return False

    def aplicar_resultado(salida, seleccion=None):
        m = (salida.get("res") or {}).get("manifiesto")
        refrescar_lista(m, seleccion)
        if m:
            estado["aviso"] = estado["aviso_mp"]
            cambiar_texto(linea, estado["aviso"])

    # ----- descargar una versión (y lo que le falte) y ejecutarla -----
    def descargar_y_lanzar():
        perfil = perfil_actual()
        vid = id_actual()
        if not perfil:
            messagebox.showwarning("Atención", "Elegí un perfil o creá uno con «Crear nuevo perfil».")
            return
        if not estado["cuenta"]:
            if not entry_usuario.get().strip():
                messagebox.showwarning("Atención", "Escribí un nombre para jugar sin sesión.")
                return
            cfg["usuario"] = entry_usuario.get().strip()
        cfg["perfil"], cfg["version"] = perfil["id"], vid
        guardar_config(cfg)

        def fin(salida):
            # Forge a veces nombra la carpeta distinto a lo que mostraba la lista: el perfil pasa a usar el id real
            real = (salida.get("res") or {}).get("id_final")
            if real and real != vid:
                try:
                    actualizar_perfil(perfil["id"], version=real)
                    cfg["version"] = real
                    guardar_config(cfg)
                except OSError as _err:
                    anotar_error("main.descargar_y_lanzar.fin", _err)
                    pass
            aplicar_resultado(salida, perfil["id"])
            if problema(salida, descargar_y_lanzar):
                return
            lanzar(reparado=True)
        # Con un cargador de mods sin instalar (Forge/Fabric de la lista en línea) primero se instala el cargador
        correr_trabajo(lambda inst: inst.instalar_version(vid, perfil.get("loader")), fin)

    # ----- lanzar -----
    def lanzar(reparado=False):
        """Con cuenta Microsoft primero renueva la sesión (en segundo plano); sin cuenta juega en modo offline."""
        perfil = perfil_actual()
        if not perfil:
            messagebox.showwarning("Atención", "Elegí un perfil o creá uno con «Crear nuevo perfil».")
            return
        if not estado["cuenta"]:
            _lanzar(reparado, None)
            return
        ses = estado["sesion"]
        if ses and ses["expira"] - time.time() > 600:  # el token de Minecraft dura 24 h: se reutiliza
            _lanzar(reparado, ses)
            return
        canvas.itemconfigure(win_jugar, state="hidden")
        canvas.itemconfigure(win_descargar, state="hidden")
        cambiar_texto(linea, "Verificando tu cuenta de Microsoft…")
        r = {}

        def hilo():
            try:
                r["ses"] = sesion_guardada()
            except ErrorMicrosoft as e:
                r["err"] = e
            except Exception as e:
                r["err"] = ErrorMicrosoft(f"Error inesperado: {e}")
            r["fin"] = True
        threading.Thread(target=hilo, daemon=True).start()

        def esperar():
            if not r.get("fin"):
                ventana.after(150, esperar)
                return
            cambiar_texto(linea, estado["aviso"])
            aplicar_boton()
            if "ses" in r:
                estado["sesion"] = r["ses"]
                estado["cuenta"] = datos_cuenta(r["ses"])
                mostrar_cuenta()
                _lanzar(reparado, r["ses"])
                return
            e = r["err"]
            if e.renovar:
                if messagebox.askyesno("Sesión vencida", f"{e}\n\n¿Iniciar sesión ahora?"):
                    dialogo_sesion(lambda: lanzar(reparado))
            else:
                c = estado["cuenta"]
                if messagebox.askyesno("Sin verificar la cuenta",
                                       f"No se pudo verificar la cuenta:\n{e}\n\n¿Jugar sin conexión como "
                                       f"«{c['nombre']}»?\n(No vas a poder entrar a servidores con cuenta premium.)"):
                    _lanzar(reparado, None, offline_como=c["nombre"])
        esperar()

    def _lanzar(reparado, sesion, offline_como=None):
        perfil = perfil_actual()
        vid = perfil["version"]
        # Con cuenta el juego usa el nombre de Minecraft; el gamertag es solo para mostrar. Sin cuenta: nick offline fijo
        usuario = sesion["nombre"] if sesion else (offline_como or entry_usuario.get().strip())
        if not usuario:
            messagebox.showwarning("Atención", "Escribí un nombre para jugar sin sesión.")
            return
        if vid in estado["no_inst"]:  # no debería pasar (el botón está oculto), pero por las dudas
            descargar_y_lanzar()
            return
        ram = max(1, min(cfg["ram"], ram_max))
        # Con cuenta: UUID real de Mojang. Sin cuenta: UUID de modo offline (otro nick => otro UUID)
        uuid_jugador = sesion["uuid"].replace("-", "") if sesion else uuid_offline(usuario)
        token = sesion["token"] if sesion else None
        if not sesion and not offline_como:
            cfg["usuario"] = usuario  # el nick offline se recuerda para la próxima vez
        cfg["perfil"], cfg["version"] = perfil["id"], vid
        guardar_config(cfg)

        registro = None
        if cfg["logs"]:
            try:
                registro = Registro()
            except OSError:
                registro = None  # si no se puede escribir el log, se juega igual

        def log(msg, nivel="INFO"):
            if registro:
                registro.info(msg, nivel)

        def cerrar_log():
            if registro:
                registro.cerrar()

        try:
            log(f"PipoLauncher | Windows {platform.version()} | Python {platform.python_version()}")
            log(f"Usuario: {usuario} | UUID: {uuid_jugador} | Cuenta Microsoft: {'sí' if sesion else 'no (offline)'} | "
                f"Perfil: {perfil['nombre']} | Versión: {vid} | RAM: {ram} GB "
                f"(PC: {total_ram} GB, máximo permitido: {ram_max} GB)")
            # Carpeta de juego propia del perfil (mods, config, mundos, opciones...)
            dir_juego = None
            if True:
                try:
                    if es_version_legacy(vid):
                        log("Versión anterior a 1.6: usa .minecraft directamente (sus sonidos están en .minecraft\\resources)")
                    else:
                        perfil, dir_juego, nuevo = asegurar_perfil(perfil["id"])
                        if nuevo:
                            log(f"Perfil creado: {dir_juego} | importado: {', '.join(perfil['importado']) or '-'}"
                                + (f" | omitido por tamaño o error: {', '.join(perfil['omitidos'])}"
                                   if perfil["omitidos"] else ""))
                            hay = mundos_existentes()
                            if hay:
                                if messagebox.askyesno(
                                        f"Perfil {perfil['nombre']}",
                                        f"Se creó la carpeta de juego del perfil «{perfil['nombre']}».\n\n"
                                        f"Encontramos mundos guardados en .minecraft\\saves ({hay[1]:.0f} MB).\n"
                                        "¿Copiarlos a este perfil?\n\n"
                                        "• Sí: se copian (los originales no se tocan).\n"
                                        "• No: el perfil empieza sin mundos; podés copiarlos después desde "
                                        "Configuración → «Abrir carpeta del perfil»."):
                                    ventana.configure(cursor="watch")
                                    ventana.update()
                                    ok = importar_mundos(dir_juego)
                                    ventana.configure(cursor="")
                                    actualizar_perfil(perfil["id"], mundos=ok)
                                    log("Mundos copiados al perfil" if ok else "No se pudieron copiar todos los mundos",
                                        "INFO" if ok else "WARN")
                                    if not ok:
                                        messagebox.showwarning(
                                            "Mundos", "No se pudieron copiar todos los mundos.\nSiguen intactos en "
                                                      ".minecraft\\saves; podés copiarlos a mano a la carpeta del perfil.")
                                else:
                                    actualizar_perfil(perfil["id"], mundos=False)
                        else:
                            log(f"Perfil: {dir_juego}")
                except OSError as e:
                    dir_juego = None
                    log(f"No se pudo preparar el perfil ({e}); se usa .minecraft", "WARN")
            try:
                cmd, faltan = construir_comando(vid, usuario, ram, uuid_jugador, con_logs=registro is not None,
                                                dir_juego=dir_juego, args_extra=perfil["args"], sesion=sesion)
            except JavaNoEncontrado as e:
                log(str(e), "WARN")
                if not reparado:
                    cerrar_log()
                    if messagebox.askyesno("Falta Java", f"Esta versión necesita Java {e.mayor} y todavía no está "
                                                         "instalado.\n\n¿Descargarlo ahora y jugar?"):
                        descargar_y_lanzar()
                    return
                raise
            log(f"Java: {cmd[0]}")
            for f in faltan:
                log(f"Falta el archivo: {f}", "WARN")
            if faltan:
                detalle = f"A la versión {vid} le faltan {len(faltan)} archivos, por ejemplo:\n{faltan[0]}\n\n"
                if not reparado:
                    r = messagebox.askyesnocancel(
                        "Archivos faltantes",
                        detalle + "¿Descargarlos ahora?\n\nSí = descargar y jugar\nNo = lanzar de todos modos\n"
                                  "Cancelar = volver")
                    if r is None:
                        log("Lanzamiento cancelado por el usuario")
                        cerrar_log()
                        return
                    if r:
                        log("El usuario eligió descargar los archivos faltantes")
                        cerrar_log()
                        descargar_y_lanzar()
                        return
                elif not messagebox.askyesno("Archivos faltantes",
                                             detalle + "Siguen faltando tras la descarga. ¿Lanzar de todos modos?"):
                    log("Lanzamiento cancelado por el usuario")
                    cerrar_log()
                    return
            log("Comando: " + ocultar_secretos(subprocess.list2cmdline(cmd), token))  # el token nunca va al log
            proc, hilo = iniciar(cmd, registro, cwd=dir_juego)
            log("Minecraft iniciado")
            if dir_juego:
                try:
                    registrar_uso(perfil["id"])
                except OSError as _err:
                    anotar_error("main._lanzar", _err)
                    pass
        except Exception as e:
            log(traceback.format_exc(), "ERROR")
            cerrar_log()
            messagebox.showerror("Error al lanzar", str(e))
            return

        # Discord: «Jugando 1.20.1 (Fabric)» + menú / mundo individual / servidor (nombre y jugadores)
        carpeta_log_juego = dir_juego or carpeta_minecraft
        vigia = VigiaJuego(os.path.join(carpeta_log_juego, "logs", "latest.log"),
                           os.path.join(carpeta_log_juego, "servers.dat"), time.time())
        l_perfil = loader_de_perfil(perfil)
        titulo_juego = f"Jugando {vid}" if not l_perfil else f"Jugando {l_perfil['mc']} ({l_perfil['tipo'].capitalize()})"
        t_juego = int(time.time())

        def presencia_juego():
            if cfg.get("discord", True):
                vigia.tick(proc.pid)
                discord.poner(titulo_juego, vigia.texto(), t_juego, DISCORD_IMAGEN_JUEGO)
        presencia_juego()

        if registro is None:
            if not cfg.get("discord", True):  # sin logs ni Discord: el launcher se cierra y el juego sigue solo
                ventana.destroy()
                return
            # sin logs pero con Discord: el launcher queda oculto (solo para mantener la presencia) hasta que cierre el juego
            ventana.withdraw()

            def vigilar_presencia():
                if proc.poll() is None:
                    presencia_juego()
                    ventana.after(1000, vigilar_presencia)
                else:
                    ventana.destroy()
            vigilar_presencia()
            return

        # Con logs: el launcher queda oculto leyendo la salida del juego y se cierra cuando el juego termina
        ventana.withdraw()

        def vigilar():
            codigo = proc.poll()
            if codigo is None:
                presencia_juego()
                ventana.after(1000, vigilar)
                return
            if hilo:
                hilo.join(timeout=5)
            registro.info(f"Minecraft se cerró (código de salida: {codigo})")
            registro.cerrar()
            if codigo not in (0, None):
                discord_menu()
                aviso_crash(codigo, perfil, dir_juego)   # el launcher queda abierto para ver qué pasó
                return
            ventana.destroy()
        vigilar()

    def abrir_archivo(ruta):
        try:
            if os.name == "nt":
                os.startfile(ruta)
            else:
                subprocess.Popen(["xdg-open", ruta])
        except Exception as e:
            messagebox.showerror("Abrir", f"No se pudo abrir:\n{explicar_error(e)}")

    def copiar_diagnostico(codigo=None, perfil=None, avisar=True):
        texto = armar_diagnostico(perfil or perfil_actual(), cfg, total_ram, ram_max, codigo)
        ventana.clipboard_clear()
        ventana.clipboard_append(texto)
        if avisar:
            messagebox.showinfo("Diagnóstico copiado", "Copié el diagnóstico al portapapeles.\n\nPegalo en el mensaje "
                                "cuando pidas ayuda (no incluye contraseñas ni tokens).")

    def aviso_crash(codigo, perfil, dir_juego):
        """Minecraft terminó con error: se vuelve a mostrar el launcher con una pista y atajos para pedir ayuda."""
        ventana.deiconify()
        ventana.lift()
        pista = pista_de_crash(cola_de_archivo(ruta_latest, 400))
        reportes = os.path.join(dir_juego or carpeta_minecraft, "crash-reports")
        panel, x0, y0, _t = nuevo_panel(600, 350)
        panel.create_text(x0 + 24, y0 + 34, text="MINECRAFT SE CERRÓ INESPERADAMENTE", anchor="w",
                          font=("Segoe UI", 14, "bold"), fill=C_AMBAR)
        panel.create_text(x0 + 24, y0 + 60, anchor="w", font=("Segoe UI", 9), fill=C_GRIS,
                          text=f"Perfil «{perfil['nombre']}»  ·  {perfil['version']}  ·  código de salida {codigo}")
        panel.create_text(x0 + 24, y0 + 90, anchor="nw", width=552, font=("Segoe UI", 10), fill="white",
                          text=pista or "Suele deberse a un mod incompatible, a poca memoria (RAM), a Java o a los "
                                        "drivers de video.")
        panel.create_text(x0 + 24, y0 + 168, anchor="nw", width=552, font=("Segoe UI", 9), fill="#7d8f7d",
                          text="Si pedís ayuda, copiá el diagnóstico y pegalo en tu mensaje: incluye tu versión, el "
                               "perfil y el final del registro (sin contraseñas ni tokens).")

        def volver():
            atajos["enter"] = atajos["esc"] = None
            panel.destroy()

        def cerrar_todo():
            ventana.destroy()

        colocar(boton(panel, "COPIAR DIAGNÓSTICO", C_VERDE, C_VERDE_H, ("Segoe UI", 10, "bold"),
                      lambda: copiar_diagnostico(codigo, perfil), fg="#0c1a0c"), x0, y0, 24, 224, 270, 36)
        colocar(boton(panel, "Abrir registro del juego", "#2a3d2a", "#3a5a3a", ("Segoe UI", 10),
                      lambda: abrir_archivo(ruta_latest)), x0, y0, 306, 224, 270, 36)
        if os.path.isdir(reportes):
            colocar(boton(panel, "Abrir carpeta crash-reports", "#2a3d2a", "#3a5a3a", ("Segoe UI", 10),
                          lambda: abrir_carpeta(reportes)), x0, y0, 24, 270, 270, 32)
        colocar(boton(panel, "Volver al launcher", "#2a3d2a", "#3a5a3a", ("Segoe UI", 10), volver),
                x0, y0, 306, 270, 130, 32)
        colocar(boton(panel, "Cerrar", "#6e2a2a", "#8e3a3a", ("Segoe UI", 10), cerrar_todo),
                x0, y0, 446, 270, 130, 32)
        atajos["enter"], atajos["esc"] = lambda: copiar_diagnostico(codigo, perfil), volver

    # ----- preparación inicial y verificación -----
    def preparar():
        """Primer inicio: solo lo necesario para jugar (Java). Las versiones se bajan desde la lista."""
        primera = not cfg["instalado"]

        def fin(salida):
            aplicar_resultado(salida)
            if problema(salida, preparar,
                        "No se completó la preparación.\n\nSe reintentará la próxima vez que abras el launcher "
                        "(mientras tanto, cada versión baja su propio Java al descargarla)."):
                return
            res = salida["res"]
            jl = res.get("java_local")
            cfg["instalado"] = True
            cfg["java_local"] = bool(jl)  # si falló, se reintenta al abrir el launcher la próxima vez
            guardar_config(cfg)
            java_txt = ", ".join(str(j) for j in res["java"]) or "-"
            if jl and jl["origen"] == "instalado":
                java_pc = (f"  •  Java {jl['mayor']} instalado en tu PC (para instalar Forge y otros mods).\n"
                           "     Si vas a ejecutar un instalador, abrilo desde una ventana nueva.\n")
            elif jl:
                java_pc = f"  •  Java detectado en tu PC (versión {jl['mayor']}): no hizo falta instalar otro.\n"
            else:
                java_pc = ("  •  No se pudo instalar Java en tu PC (Forge lo necesita). "
                           "Se reintentará al abrir el launcher.\n")
            if primera:
                messagebox.showinfo(
                    "¡Bienvenido a PipoLauncher!",
                    "¡Bienvenido! Ya está lo necesario para jugar.\n\n"
                    f"  •  Java del juego: {java_txt}\n{java_pc}\n"
                    "La lista muestra todas las versiones de Minecraft. Las que tienen [+] todavía no están "
                    "instaladas: al elegirlas aparece «Descargar y jugar».")
            elif jl and jl["origen"] == "instalado":
                messagebox.showinfo("Java instalado", java_pc.replace("  •  ", "").strip())
        correr_trabajo(lambda inst: inst.ejecutar(java_extra=JAVA_PRECARGADOS, java_local=True), fin)

    def verificar_archivos():
        """Revisa las versiones instaladas (librerías, recursos y Java), repara lo que falte y actualiza la lista."""
        vids = [v for v in listar_versiones() if v not in estado["no_inst"]]

        def fin(salida):
            aplicar_resultado(salida)
            if problema(salida, verificar_archivos):
                return
            res = salida["res"]
            if res["descargados"]:
                messagebox.showinfo("Archivos verificados",
                                    f"Se descargaron o repararon {res['descargados']} archivos ({res['mb']} MB).")
            else:
                messagebox.showinfo("Archivos verificados", "Todo está al día: no faltaba ningún archivo.")
        correr_trabajo(lambda inst: inst.ejecutar(vids=vids, java_extra=JAVA_PRECARGADOS), fin)

    def refrescar_en_segundo_plano():
        """Trae el manifiesto actual de Mojang: así aparecen solas las versiones nuevas que salgan."""
        r = {}

        def hilo():
            r["m"] = pedir_manifiesto()
            r["fin"] = True
        threading.Thread(target=hilo, daemon=True).start()

        def sondear():
            if not r.get("fin"):
                ventana.after(150, sondear)
                return
            if r["m"]:
                estado["aviso"] = estado["aviso_mp"]
                if not estado["inst"]:
                    refrescar_lista(r["m"])
                    cambiar_texto(linea, estado["aviso"])
                else:
                    estado["manifiesto"] = r["m"]
            else:
                estado["aviso"] = ("Sin conexión: se muestra la última lista conocida." if estado["manifiesto"]
                                   else "Sin conexión: solo se ven las versiones instaladas.")
                if not estado["inst"]:
                    cambiar_texto(linea, estado["aviso"])
        sondear()

    # ----- configuración (en la misma ventana, encima de la principal) -----
    panel_cfg = tk.Canvas(ventana, width=W, height=H, highlightthickness=0, bg="#0c160c")
    panel_cfg.create_image(0, 0, image=ventana.fondo_config, anchor="nw")
    DY = (H - 422) // 2 - 44   # el diseño original era de 800x450: se baja todo para centrarlo
    CX1, CX2, CY1, CY2 = W // 2 - 180, W // 2 + 180, 44 + DY, 466 + DY
    panel_cfg.create_rectangle(CX1, CY1, CX2, CY2, fill="#142016", outline=C_BORDE, width=2)
    panel_cfg.create_rectangle(CX1, CY1, CX2, CY1 + 4, fill=C_VERDE, outline=C_VERDE)
    var_ram = tk.StringVar()
    var_logs = tk.BooleanVar()
    var_discord = tk.BooleanVar()
    en_config = [False]

    def texto_p(yy, s, fuente, color="white"):
        panel_cfg.create_text(W // 2, yy + DY, text=s, font=fuente, fill=color)

    texto_p(74, "CONFIGURACIÓN", ("Segoe UI", 14, "bold"))
    texto_p(108, "Memoria RAM (GB)", ("Segoe UI", 10, "bold"), C_GRIS)
    spin = tk.Spinbox(panel_cfg, from_=1, to=ram_max, textvariable=var_ram, font=("Segoe UI", 13),
                      justify="center", bg=C_CAMPO, fg="white", insertbackground="white",
                      buttonbackground="#2d4a2d", relief="flat", highlightthickness=1,
                      highlightbackground=C_BORDE, highlightcolor=C_VERDE)
    panel_cfg.create_window(W // 2, 136 + DY, window=spin, width=90, height=32)
    texto_p(163, f"Tu PC tiene {total_ram} GB · máximo permitido: {ram_max} GB", ("Segoe UI", 8), "#6f826f")
    chk = tk.Checkbutton(panel_cfg, text="Generar logs y avisar si el juego falla", variable=var_logs,
                         font=("Segoe UI", 10), bg="#142016", fg="white", activebackground="#142016",
                         activeforeground="white", selectcolor=C_CAMPO, cursor="hand2", bd=0,
                         highlightthickness=0)
    panel_cfg.create_window(W // 2, 192 + DY, window=chk)
    texto_p(213, "Se guardan en .minecraft\\Pipolauncher\\logs", ("Segoe UI", 8), "#6f826f")
    chk_d = tk.Checkbutton(panel_cfg, text="Mostrar mi actividad en Discord", variable=var_discord,
                           font=("Segoe UI", 10), bg="#142016", fg="white", activebackground="#142016",
                           activeforeground="white", selectcolor=C_CAMPO, cursor="hand2", bd=0,
                           highlightthickness=0)
    panel_cfg.create_window(W // 2, 244 + DY, window=chk_d)
    texto_p(265, "Menú, versión y servidor (nunca la IP)", ("Segoe UI", 8), "#6f826f")
    texto_p(294, "Cada perfil tiene su propia carpeta de juego", ("Segoe UI", 9, "bold"), C_GRIS)
    texto_p(314, "Mods, config, mundos y opciones separados · se editan con ✎", ("Segoe UI", 8), "#6f826f")

    def aplicar():
        try:
            v = int(var_ram.get())
            if not 1 <= v <= ram_max:
                raise ValueError
        except ValueError:
            messagebox.showwarning("RAM", f"Ingresá un número entre 1 y {ram_max}.")
            return False
        cfg["ram"] = v
        cfg["logs"] = bool(var_logs.get())
        cfg["discord"] = bool(var_discord.get())
        guardar_config(cfg)
        discord.despertar()   # aplica el cambio de la casilla enseguida
        return True

    def guardar():
        if aplicar():
            ocultar_config()

    def verificar():
        if aplicar():
            ocultar_config()
            verificar_archivos()

    def abrir_perfil():
        """Abre en el Explorador la carpeta de juego del perfil elegido (.minecraft si es anterior a 1.6)."""
        perfil = perfil_actual()
        try:
            if perfil and not es_version_legacy(perfil["version"]):
                ruta = asegurar_perfil(perfil["id"])[1]
            else:
                ruta = carpeta_minecraft
            if os.name == "nt":
                os.startfile(ruta)
            else:
                subprocess.Popen(["xdg-open", ruta])
        except Exception as e:
            messagebox.showerror("Carpeta del perfil", f"No se pudo abrir la carpeta:\n{e}")

    panel_cfg.create_window(W // 2, 354 + DY, width=220, height=40,
                            window=boton(panel_cfg, "GUARDAR", C_VERDE, C_VERDE_H, ("Segoe UI", 12, "bold"),
                                         guardar, fg="#0c1a0c"))
    for fila_y, par in ((396, (("Carpeta del perfil", abrir_perfil), ("Copiar diagnóstico", copiar_diagnostico))),
                        (434, (("Verificar archivos", verificar), ("Carpeta de logs", lambda: abrir_carpeta(carpeta_logs))))):
        for dx, (texto_b, cmd_b) in zip((-88, 88), par):
            panel_cfg.create_window(W // 2 + dx, fila_y + DY, width=170, height=30,
                                    window=boton(panel_cfg, texto_b, "#2a3d2a", "#3a5a3a", ("Segoe UI", 10), cmd_b))

    def mostrar_config():
        var_ram.set(str(cfg["ram"]))
        var_logs.set(cfg["logs"])
        var_discord.set(cfg.get("discord", True))
        panel_cfg.place(x=0, y=0)
        en_config[0] = True
        btn_cfg.configure(text="⌂")  # casa: vuelve a la pantalla principal sin guardar
        btn_cfg.lift()

    def ocultar_config():
        panel_cfg.place_forget()
        en_config[0] = False
        btn_cfg.configure(text="⚙")

    def alternar_config():
        if en_config[0]:
            ocultar_config()
        else:
            mostrar_config()

    def al_cerrar():
        inst = estado["inst"]
        if inst is None:
            ventana.destroy()
        elif messagebox.askyesno("Salir", "Hay una descarga en curso. ¿Cancelarla y salir?"):
            estado["cerrando"] = True
            btn_cancelar.configure(state="disabled", text="…")
            inst.cancelar()
    ventana.protocol("WM_DELETE_WINDOW", al_cerrar)

    # ----- aviso de actualización del launcher -----
    def mostrar_actualizacion(info, al_terminar=None):
        """Pantalla de actualización. 'al_terminar' se llama cuando se cierra SIN actualizar (más tarde)."""
        AW, AH = 460, 430
        cv, x0, y0, _t = nuevo_panel(AW, AH)
        cx = x0 + AW // 2
        cv.create_text(cx, y0 + 40, text="ACTUALIZACIÓN DISPONIBLE", font=("Segoe UI", 15, "bold"), fill="white")
        cv.create_text(cx, y0 + 72, text=f"v{VERSION}   →   {info['tag']}" + ("  (pre-release)" if info.get("pre") else ""),
                       font=("Segoe UI", 12, "bold"), fill=C_VERDE)
        cv.create_text(cx, y0 + 100, text="Hay una nueva versión de PipoLauncher.", font=("Segoe UI", 9),
                       fill=C_GRIS)

        caja = tk.Text(cv, font=("Segoe UI", 9), bg=C_CAMPO, fg="white", relief="flat", wrap="word",
                       highlightthickness=1, highlightbackground=C_BORDE, padx=10, pady=8, cursor="arrow")
        caja.insert("1.0", "Novedades:\n" + (info["notas"] or "Sin notas para esta versión."))
        caja.configure(state="disabled")
        cv.create_window(cx, y0 + 192, window=caja, width=400, height=134)

        msg = cv.create_text(cx, y0 + 286, text="", font=("Segoe UI", 9, "bold"), fill=C_GRIS, width=400)
        barra = ttk.Progressbar(cv, style="Pipo.Horizontal.TProgressbar", mode="determinate", maximum=100)
        id_barra = cv.create_window(cx, y0 + 312, window=barra, width=400, height=14, state="hidden")

        auto = puede_autoactualizar(info)
        d = {"ocupado": False, "cancelar": threading.Event(), "p": {"hecho": 0, "total": 0, "fin": False,
                                                                     "error": None, "ruta": None}}

        def cerrar():
            atajos["enter"] = atajos["esc"] = None
            if cv.winfo_exists():
                cv.destroy()
            if al_terminar:
                al_terminar()

        def mas_tarde():
            if d["ocupado"]:  # descargando: el botón pasa a ser «Cancelar»
                d["cancelar"].set()
                btn_tarde.configure(state="disabled", text="Cancelando…")
            else:
                cerrar()

        def volver_a_inicio(texto_msg="", color=C_GRIS):
            d["ocupado"] = False
            cv.itemconfigure(id_barra, state="hidden")
            cv.itemconfigure(msg, text=texto_msg, fill=color)
            btn_act.configure(state="normal")
            btn_tarde.configure(state="normal", text="Quizás más tarde")

        def sondear():
            if not cv.winfo_exists():
                return
            p = d["p"]
            if p["total"]:
                barra["value"] = p["hecho"] * 100 / p["total"]
                cv.itemconfigure(msg, text=f"Descargando… {p['hecho'] / 1048576:.1f} / "
                                           f"{p['total'] / 1048576:.1f} MB", fill=C_GRIS)
            if not p["fin"]:
                ventana.after(100, sondear)
                return
            if p["error"] == "cancelado":
                volver_a_inicio("Descarga cancelada.")
            elif p["error"]:
                volver_a_inicio("No se pudo actualizar: " + p["error"], "#e07070")
                btn_act.configure(text="REINTENTAR")
            else:
                cv.itemconfigure(msg, text="Instalando… el launcher se va a reiniciar solo.", fill=C_VERDE)
                try:
                    aplicar_actualizacion(p["ruta"])
                except Exception as e:
                    anotar_error("main.mostrar_actualizacion.sondear", e)
                    volver_a_inicio(f"No se pudo instalar: {e}", "#e07070")
                    btn_act.configure(text="REINTENTAR")
                    return
                ventana.after(400, ventana.destroy)

        def trabajo():
            p = d["p"]
            try:
                p["ruta"] = descargar_actualizacion(info, lambda h, t: p.update(hecho=h, total=t), d["cancelar"])
            except InterruptedError:
                p["error"] = "cancelado"
            except Exception as e:
                anotar_error("main.mostrar_actualizacion.trabajo", e)
                p["error"] = str(e) or e.__class__.__name__
            p["fin"] = True

        def actualizar():
            if d["ocupado"]:
                return
            if not auto:  # .py, carpeta sin permiso o release sin .exe: se abre la página de descarga
                webbrowser.open(info["pagina"])
                cerrar()
                return
            if estado["inst"] is not None:
                messagebox.showwarning("Descarga en curso", "Hay una descarga del juego en curso.\n"
                                       "Esperá a que termine para actualizar el launcher.")
                return
            d["ocupado"] = True
            d["cancelar"].clear()
            d["p"].update(hecho=0, total=0, fin=False, error=None, ruta=None)
            btn_act.configure(state="disabled")
            btn_tarde.configure(text="Cancelar")
            barra["value"] = 0
            cv.itemconfigure(id_barra, state="normal")
            cv.itemconfigure(msg, text="Conectando…", fill=C_GRIS)
            threading.Thread(target=trabajo, daemon=True).start()
            sondear()

        btn_act = boton(cv, "ACTUALIZAR AHORA" if auto else "ABRIR DESCARGA", C_VERDE, C_VERDE_H,
                        ("Segoe UI", 12, "bold"), actualizar, fg="#0c1a0c")
        cv.create_window(cx, y0 + 358, width=260, height=40, window=btn_act)
        btn_tarde = boton(cv, "Quizás más tarde", "#2a3d2a", "#3a5a3a", ("Segoe UI", 10), mas_tarde)
        cv.create_window(cx, y0 + 404, width=260, height=30, window=btn_tarde)
        atajos["enter"], atajos["esc"] = actualizar, mas_tarde

    def arrancar():
        """Lo que antes corría al abrir: ahora va DESPUÉS de revisar (y, si corresponde, ofrecer) la actualización."""
        discord_menu()
        mostrar_cuenta()
        refrescar_lista()
        revisar_modpacks_al_abrir()
        if not cfg["instalado"] or not cfg["java_local"]:  # 2º caso: instalaciones sin revisar el Java de la PC
            ventana.after(300, preparar)
        else:
            refrescar_en_segundo_plano()

    # ----- arranque: antes de mostrar el launcher se revisa el repositorio -----
    # Mientras tanto solo se ve una ventanita «Buscando actualizaciones…». Si hay una versión más nueva se muestra
    # el aviso de actualización (Actualizar ahora / Quizás más tarde) y recién después se habilita el launcher.
    splash, sx, sy, _t = nuevo_panel(380, 130)
    splash.create_text(sx + 190, sy + 42, text="PIPO LAUNCHER", font=("Segoe UI", 14, "bold"), fill="white")
    splash.create_text(sx + 190, sy + 70, text="Buscando actualizaciones…", font=("Segoe UI", 10), fill=C_GRIS)
    barra_splash = ttk.Progressbar(splash, style="Pipo.Horizontal.TProgressbar", mode="indeterminate", length=300)
    colocar(barra_splash, sx, sy, 40, 96, 300, 12)
    barra_splash.start(12)
    ventana.deiconify()

    hallazgo = {"info": None, "listo": False}

    def revisar_actualizacion():
        try:
            hallazgo["info"] = buscar_actualizacion()
        finally:
            hallazgo["listo"] = True

    def terminar_revision():
        if not hallazgo["listo"]:
            ventana.after(100, terminar_revision)
            return
        barra_splash.stop()
        splash.destroy()
        if hallazgo["info"]:
            mostrar_actualizacion(hallazgo["info"], arrancar)
        else:
            arrancar()

    threading.Thread(target=revisar_actualizacion, daemon=True).start()
    ventana.after(100, terminar_revision)

    ventana.mainloop()


if __name__ == "__main__":
    main()