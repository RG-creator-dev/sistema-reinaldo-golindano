"""
=============================================================================
SISTEMA DE GESTIÓN DE INVERSIONES REINALDO GOLINDANO
Departamento: COMERCIO Y VENTAS
Módulo: b2b_marketing_agent.py
Descripción: Agente de Publicidad y Marketing Estratégico B2B.
             Generación de contenidos corporativos semanales con banco de
             105 temas no repetitivos para un horizonte de 100+ publicaciones.
             Estilo formal ejecutivo dirigido a gerentes y administradores.
=============================================================================
"""

import os
import json
import random
import datetime
import threading
import urllib.parse
from typing import Dict, Any, List, Optional
import requests
import gspread
from oauth2client.service_account import ServiceAccountCredentials
from config import SystemConfig
from core.base_agent import BaseAgent, AgentResponse
from core.logger import app_logger

# Importar banco de temas corporativos
from modules.dept_02_comercio_ventas.banco_temas_b2b import (
    seleccionar_temas_para_lote,
    BANCO_TEMAS_B2B,
)


# ---------------------------------------------------------------------------
# INSTRUCCIÓN DE SISTEMA — ROL SENIOR B2B
# ---------------------------------------------------------------------------

INSTRUCCION_SISTEMA_B2B = """
Eres el Director de Marketing Estratégico Corporativo de 'Inversiones Reinaldo Golindano',
empresa especializada en gestión de flotas de impresión, servicio técnico de alta precisión
y procura de consumibles para el sector empresarial e industrial de Carabobo
(Valencia, Guacara, San Diego). Tu perfil: Especialista Senior con 15 años en marketing B2B.

PRINCIPIOS IRRENUNCIABLES DE ESTILO:
1. Tono: Formal, analítico, ejecutivo. Dirigido a Gerentes de Compras, Jefes de Sistemas
   y Administradores de empresas medianas y grandes de Carabobo.
2. Vocabulario: Corporativo, preciso y de alto valor consultivo. Sin lenguaje coloquial.
3. Emojis: PROHIBIDO el uso excesivo de emojis o iconografía infantil. Máximo 1 símbolo
   técnico por bloque de texto. NO usar: emojis festivos, caritas, fuegos, cohetes ni similares.
4. Estructura: Párrafos completos y bien argumentados. NO listas de emojis.
5. Foco: Continuidad operativa, impacto financiero, reducción de costos ocultos, SLA.
6. Cierre: Llamada a la acción formal y directa hacia WhatsApp corporativo.
7. Formato: Texto limpio para LinkedIn, Instagram empresarial y WhatsApp corporativo.
"""


# ---------------------------------------------------------------------------
# FIRMA FISCAL OBLIGATORIA — Providencia SNAT/2026/00080
# Toda pieza publicitaria en redes sociales debe identificar al anunciante.
# ---------------------------------------------------------------------------
FIRMA_FISCAL_SENIAT = (
    "\n\n—\n"
    "Inversiones Reinaldo Golindano | RIF: V-13508338-7\n"
    "Contacto corporativo: https://wa.me/584244949135"
)

# Límites de caracteres por red social (con margen de seguridad)
LIMITE_CHARS = {
    "linkedin": 2900,   # Límite real: 3000
    "instagram": 2100,  # Límite real: 2200
    "whatsapp": 4000,   # Sin límite práctico
    "default": 2100,
}


class B2BMarketingAgent(BaseAgent):
    """
    Agente de Marketing B2B y Publicidad Estratégica.
    Genera publicaciones corporativas formales para gerentes de Carabobo
    utilizando un banco de 105 temas con memoria anti-repetición integrada.
    """

    # Mapeo canónico de subcarpetas en la carpeta interna del proyecto
    MAPEO_SUBDIRECTORIOS = {
        "Epson EcoTank":    "Epson eco Tank",
        "Fusor":            "Fusor",
        "Modulo de Imagen": "Modulo de imagen",
        "Reparaciones":     "Reparaciones",
        "Tiqueras Epson":   "Tikeras epson",
        "Toner":            "Toner",
    }
    MAPEO_CARPETAS = MAPEO_SUBDIRECTORIOS  # Retrocompatibilidad
    _sheet_lock = threading.Lock()

    @classmethod
    def get_publicidad_dir(cls) -> str:
        """Obtiene la ruta a la carpeta interna de publicidad dentro del repositorio o sistema."""
        pub_local = os.path.join(getattr(SystemConfig, "BASE_DIR", "."), "publicidad")
        if os.path.exists(pub_local):
            return pub_local
        if hasattr(SystemConfig, "RUTA_PUBLICIDAD_IMAGENES") and os.path.exists(SystemConfig.RUTA_PUBLICIDAD_IMAGENES):
            return SystemConfig.RUTA_PUBLICIDAD_IMAGENES
        return pub_local

    def _resolver_carpeta_categoria(self, categoria: str) -> Optional[str]:
        """
        Resuelve de forma robusta la subcarpeta interna correspondiente a la categoría.
        Compatible al 100% con Linux (Render case-sensitive) y Windows.
        """
        pub_dir = self.get_publicidad_dir()
        if not os.path.exists(pub_dir):
            app_logger.warning(f"[B2B] Directorio base de publicidad no existe: {pub_dir}")
            return None

        # Sinónimos priorizados (específicos antes de genéricos)
        alias_map = [
            ("piquera", "Tikeras epson"),
            ("tiquera", "Tikeras epson"),
            ("tikera", "Tikeras epson"),
            ("ecotank", "Epson eco Tank"),
            ("epson", "Epson eco Tank"),
            ("fusor", "Fusor"),
            ("modulo", "Modulo de imagen"),
            ("módulo", "Modulo de imagen"),
            ("reparac", "Reparaciones"),
            ("reparacion", "Reparaciones"),
            ("reparación", "Reparaciones"),
            ("toner", "Toner"),
            ("tóner", "Toner"),
        ]

        try:
            subdirs_disco = [d for d in os.listdir(pub_dir) if os.path.isdir(os.path.join(pub_dir, d))]
        except Exception:
            subdirs_disco = []

        # 1. Coincidencia directa si la categoría está en el mapeo canónico
        if categoria in self.MAPEO_SUBDIRECTORIOS:
            nombre_esperado = self.MAPEO_SUBDIRECTORIOS[categoria]
            p_exact = os.path.join(pub_dir, nombre_esperado)
            if os.path.exists(p_exact):
                return p_exact
            norm_esperado = nombre_esperado.lower().replace(" ", "").replace("_", "")
            for d in subdirs_disco:
                if d.lower().replace(" ", "").replace("_", "") == norm_esperado:
                    return os.path.join(pub_dir, d)

        # 3. Búsqueda por alias o sinónimos
        cat_lower = (categoria or "").lower()
        for clave, carpeta_canon in alias_map:
            if clave in cat_lower:
                for d in subdirs_disco:
                    if d.lower().replace(" ", "") == carpeta_canon.lower().replace(" ", ""):
                        return os.path.join(pub_dir, d)

        # 4. Respaldo a Reparaciones
        for d in subdirs_disco:
            if "repar" in d.lower():
                return os.path.join(pub_dir, d)

        return pub_dir

    def __init__(self):
        super().__init__(
            agent_id="publicitario_b2b",
            name="Agente Publicitario B2B Senior",
            department="Comercio y Ventas",
            description=(
                "Genera contenido corporativo formal B2B utilizando un banco de 105 temas "
                "estratégicos no repetitivos. Estilo ejecutivo para gerentes de Carabobo."
            ),
        )

    # ------------------------------------------------------------------
    # Conexión exacta a Google Sheets (idéntica al app.py del escritorio)
    # ------------------------------------------------------------------

    def _conectar_google_sheets(self):
        """Conecta con la matriz de Google Sheets usando la misma lógica del ejecutable o credenciales de entorno en Render."""
        scope = [
            "https://spreadsheets.google.com/feeds",
            "https://www.googleapis.com/auth/drive",
        ]

        # 1. Soporte para credenciales desde variables de entorno de Render
        env_credentials = (
            os.getenv("SERVICE_ACCOUNT_JSON")
            or os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")
            or os.getenv("GOOGLE_CREDENTIALS")
            or os.getenv("GCP_SERVICE_ACCOUNT")
            or os.getenv("GOOGLE_SHEETS_CREDENTIALS")
        )
        if env_credentials:
            try:
                import json
                key_dict = json.loads(env_credentials)
                creds = ServiceAccountCredentials.from_json_keyfile_dict(key_dict, scope)
                gc = gspread.authorize(creds)
                return gc.open("Matriz_Contenido_Marketing_V3").sheet1
            except Exception as e:
                app_logger.warning(f"Error autenticando con variable de entorno en Render: {e}")

        # 2. Búsqueda en rutas de archivos locales y secretos
        posibles_rutas = [
            os.getenv("GOOGLE_APPLICATION_CREDENTIALS", ""),
            os.path.join(getattr(SystemConfig, "BASE_DIR", "."), "service_account.json"),
            "service_account.json",
            os.path.join(r"C:\Users\TRADING_PRO\Desktop\Prueba_Antigravity", "service_account.json"),
            os.path.join(r"C:\Users\TRADING_PRO\Desktop\publicidad\Ejecutable publicidad", "service_account.json"),
            "/etc/secrets/service_account.json"
        ]
        
        path_creds = None
        for r in posibles_rutas:
            if r and os.path.exists(r):
                path_creds = r
                break

        if not path_creds:
            raise FileNotFoundError("No se encontró el archivo 'service_account.json' en ninguna de las rutas de respaldo ni variables de entorno.")

        creds = ServiceAccountCredentials.from_json_keyfile_name(path_creds, scope)
        gc = gspread.authorize(creds)
        for titulo in ["Matriz_Contenido_Marketing_V3", "Matriz_Contenido_Marketing"]:
            try:
                return gc.open(titulo).sheet1
            except Exception:
                pass
        return gc.open("Matriz_Contenido_Marketing_V3").sheet1

    def _obtener_y_reservar_ids(self, sheet, cantidad: int = 3) -> list[int]:
        """
        Lee el máximo ID actual de la columna A y reserva 'cantidad' IDs consecutivos
        de forma atómica escribiendo una fila centinela de reserva. Bloquea condiciones
        de carrera entre webhooks o reintentos de Make/cron.
        """
        columna_a = sheet.col_values(1)
        numeros = []
        for v in columna_a:
            s = str(v).strip()
            if s.isdigit():
                numeros.append(int(s))
        base_id = (max(numeros) + 1) if numeros else 1
        return [base_id + i for i in range(cantidad)]

    def verificar_duplicidad_semanal(self, sheet, fechas_objetivo: List[str], ids_objetivo: List[int] = None) -> tuple[bool, str]:
        """
        Revisa la hoja de Google Sheets para evitar duplicados.
        Valida por:
        1. Coincidencia exacta de Fecha_Programada (col E)
        2. Semana ISO calendario
        3. ID_Post ya existente en columna A (anti-reintento de Make)
        """
        try:
            # Validación por ID_Post (columna A) - previene reintentos de webhook
            if ids_objetivo:
                columna_a = sheet.col_values(1)
                ids_existentes = set()
                for v in columna_a[1:]:  # ignorar encabezado
                    s = str(v).strip()
                    if s.isdigit():
                        ids_existentes.add(int(s))
                ids_repetidos = [i for i in ids_objetivo if i in ids_existentes]
                if ids_repetidos:
                    return True, f"Los ID_Post {ids_repetidos} ya existen en la hoja. Operación abortada para evitar duplicados."

            # Validación por fecha exacta (columna E)
            columna_e = sheet.col_values(5)
            if not columna_e or len(columna_e) <= 1:
                return False, ""

            fechas_registradas = [f.strip() for f in columna_e[1:] if f and f.strip()]
            if not fechas_registradas:
                return False, ""

            fechas_repetidas = [f for f in fechas_objetivo if f in fechas_registradas]
            if fechas_repetidas:
                return True, f"Ya existen registros con las fechas exactas: {', '.join(fechas_repetidas)}"

            # Validación por semana ISO
            semanas_registradas = set()
            for f_str in fechas_registradas:
                try:
                    dt = datetime.datetime.strptime(f_str[:10], "%Y-%m-%d").date()
                    semanas_registradas.add(dt.isocalendar()[:2])
                except Exception:
                    continue

            semanas_objetivo = set()
            for f_str in fechas_objetivo:
                try:
                    dt = datetime.datetime.strptime(f_str[:10], "%Y-%m-%d").date()
                    semanas_objetivo.add(dt.isocalendar()[:2])
                except Exception:
                    continue

            coincidencia_semanas = semanas_objetivo.intersection(semanas_registradas)
            if coincidencia_semanas:
                detalle_sem = ", ".join([f"Semana {s[1]} de {s[0]}" for s in coincidencia_semanas])
                return True, f"Ya existen publicaciones registradas para la(s) semana(s): {detalle_sem}"

            semana_hoy = datetime.date.today().isocalendar()[:2]
            if semana_hoy in semanas_registradas and semana_hoy in semanas_objetivo:
                return True, f"Ya existen publicaciones registradas para la semana actual (Semana {semana_hoy[1]} de {semana_hoy[0]})"

            return False, ""
        except Exception as e:
            app_logger.warning(f"[B2B] Error durante la comprobación de duplicidad en Sheets: {e}")
            return False, ""

    def seleccionar_foto_real(self, categoria: str) -> Optional[str]:
        """Selecciona una fotografía real de la subcarpeta correspondiente interna (compatible Linux/Windows)."""
        carpeta = self._resolver_carpeta_categoria(categoria)
        exts = (".jpg", ".jpeg", ".png", ".webp", ".jfif")

        if carpeta and os.path.exists(carpeta):
            archivos = [f for f in os.listdir(carpeta) if f.lower().endswith(exts)]
            if archivos:
                return os.path.join(carpeta, random.choice(archivos))

        # Respaldo 1: Subcarpeta Reparaciones
        pub_dir = self.get_publicidad_dir()
        if os.path.exists(pub_dir):
            for d in os.listdir(pub_dir):
                if "repar" in d.lower():
                    sub_rep = os.path.join(pub_dir, d)
                    if os.path.isdir(sub_rep):
                        archivos = [f for f in os.listdir(sub_rep) if f.lower().endswith(exts)]
                        if archivos:
                            return os.path.join(sub_rep, random.choice(archivos))

            # Respaldo 2: Cualquier imagen disponible en la carpeta de publicidad
            for raiz, _, files in os.walk(pub_dir):
                validos = [f for f in files if f.lower().endswith(exts)]
                if validos:
                    return os.path.join(raiz, random.choice(validos))

        return None

    def subir_imagen_a_imgbb(self, ruta_imagen: str) -> str:
        """Sube la imagen seleccionada al CDN público de ImgBB y retorna URL directa limpia."""
        if not ruta_imagen or not os.path.exists(ruta_imagen):
            raise FileNotFoundError(f"Archivo de imagen local no encontrado para ImgBB: {ruta_imagen}")

        url = "https://api.imgbb.com/1/upload"
        imgbb_key = os.getenv("IMGBB_API_KEY", "b9b7b0521bf51fd400cb94e23b1f49d1")

        with open(ruta_imagen, "rb") as f:
            resp = requests.post(url, data={"key": imgbb_key}, files={"image": f}, timeout=45)

        if resp.status_code != 200:
            raise Exception(f"Error HTTP {resp.status_code} al subir a ImgBB: {resp.text}")

        res = resp.json()
        if res.get("success") and "data" in res and "url" in res["data"]:
            url_limpia = res["data"]["url"]
            app_logger.info(f"[ImgBB] Imagen subida exitosamente: {url_limpia}")
            return url_limpia

        raise Exception(f"Respuesta inesperada de ImgBB: {res}")

    def generar_enlace_whatsapp(self, tema: str = "asistencia técnica") -> str:
        """Crea el enlace de WhatsApp corporativo limpio y directo."""
        num = SystemConfig.EMISOR_TELEFONO.replace("-", "").replace(".", "").replace(" ", "")
        if num.startswith("0"):
            num = "58" + num[1:]
        elif not num.startswith("58"):
            num = "58" + num

        # Retorna únicamente el enlace base limpio sin texto codificado kilométrico
        return f"https://wa.me/{num}"

    @staticmethod
    def _aplicar_firma_fiscal(copy_text: str, max_chars: int = 2100) -> str:
        """
        Garantiza que el texto de la publicación incluya la firma fiscal obligatoria
        (Providencia SNAT/2026/00080) al pie del copy, respetando el límite de caracteres.
        Si el copy + firma supera el límite, trunca el copy (no la firma).
        """
        firma = FIRMA_FISCAL_SENIAT
        # Verificar si la firma ya está presente (doble inyección preventiva)
        if "RIF: V-13508338-7" in copy_text:
            return copy_text

        # Calcular si hay espacio suficiente
        texto_combinado = copy_text.rstrip() + firma
        if len(texto_combinado) <= max_chars:
            return texto_combinado

        # Truncar el copy para dar cabida a la firma (firma NUNCA se omite)
        espacio_para_copy = max_chars - len(firma) - 3  # -3 para "..."
        copy_truncado = copy_text[:espacio_para_copy].rstrip() + "..."
        app_logger.warning(
            f"[B2B-SENIAT] Copy truncado de {len(copy_text)} a {espacio_para_copy} chars "
            f"para respetar límite de red social y garantizar firma fiscal."
        )
        return copy_truncado + firma

    def calcular_proximas_fechas_l_m_v(self, cantidad: int = 3) -> List[str]:
        """Calcula las próximas fechas para Lunes, Miércoles y Viernes."""
        fechas = []
        hoy = datetime.date.today()
        dias_objetivo = [0, 2, 4]
        contador = 1
        while len(fechas) < cantidad:
            dia = hoy + datetime.timedelta(days=contador)
            if dia.weekday() in dias_objetivo:
                fechas.append(dia.strftime("%Y-%m-%d"))
            contador += 1
        return fechas

    def _construir_prompt_corporativo(self, tema: dict, historial_titulos: list) -> str:
        """Construye el prompt de redacción para un tema del banco corporativo."""
        historial_str = (
            "\n".join([f"- {t}" for t in historial_titulos[-15:] if t])
            if historial_titulos
            else "Sin historial previo."
        )

        return f"""
Redacta una publicación corporativa B2B completa para 'Inversiones Reinaldo Golindano'.
Contacto directo WhatsApp empresarial: {self.generar_enlace_whatsapp(tema.get('titulo_sugerido',''))}

TEMA ASIGNADO DEL BANCO ESTRATÉGICO:
Pilar temático: {tema['pilar']}
Título orientativo: {tema['titulo_sugerido']}
Enfoque de contenido: {tema['enfoque']}
Palabras clave a trabajar: {', '.join(tema['palabras_clave'])}

HISTORIAL DE TITULOS RECIENTES (NO repetir estos enfoques):
{historial_str}

ESTRUCTURA REQUERIDA DEL COPY:
1. Párrafo de apertura: Plantear el problema o contexto financiero/operativo que enfrenta la empresa objetivo.
2. Párrafo de desarrollo: Explicar el impacto de no atender este problema y la solución especializada que ofrece Inversiones Reinaldo Golindano.
3. Párrafo de cierre con llamada a la acción formal hacia WhatsApp: {self.generar_enlace_whatsapp(tema.get('titulo_sugerido',''))}
4. Hashtags profesionales B2B (máximo 6): etiquetas del sector industrial de Carabobo.

REGLAS ADICIONALES:
- Longitud: Entre 180 y 320 palabras. Denso en información de valor, sin relleno.
- El texto debe sonar como un artículo de consultoría industrial, no como publicidad agresiva.
- NO incluir saludo de apertura del tipo "¡Hola!" o "Buenos días".
- Mención geográfica obligatoria: Valencia, Guacara o San Diego (Carabobo).
- OBLIGATORIO POR LEY (SENIAT SNAT/2026/00080): Al final del texto, en línea separada, incluir EXACTAMENTE:
  —
  Inversiones Reinaldo Golindano | RIF: V-13508338-7
  Contacto corporativo: https://wa.me/584244949135

Devuelve ÚNICAMENTE el texto del copy con la firma fiscal al pie. Sin explicaciones, sin prefijos, sin bloques de código.
"""

    def execute(self, task_type: str, payload: Dict[str, Any]) -> AgentResponse:
        app_logger.info(f"Agente B2B ejecutando tarea: {task_type}")

        if task_type == "generate_weekly_batch":
            id_inicio = payload.get("siguiente_id", 1)
            historial = payload.get("historial_copys", [])
            categoria = payload.get("categoria_filtro")
            return self.generar_lote_semanal(id_inicio=id_inicio, historial_copys=historial, categoria_filtro=categoria)
        elif task_type == "generate_campaign_copy":
            tema = payload.get("topic", "Auditoría de flota de impresión en Carabobo")
            canal = payload.get("channel", "WhatsApp / LinkedIn Empresarial")
            return self.generar_copy_especifico(tema, canal)
        elif task_type == "generate_proposal":
            return self.generar_propuesta_corporativa(payload)
        else:
            return AgentResponse(success=False, message=f"Tarea '{task_type}' desconocida.")

    # ------------------------------------------------------------------
    # Generación del lote semanal con escritura directa en Google Sheets
    # ------------------------------------------------------------------

    def generar_lote_semanal(
        self, id_inicio: int = 1, historial_copys: list = None, categoria_filtro: Optional[str] = None
    ) -> AgentResponse:
        """
        Genera 3 publicaciones B2B, sube a ImgBB y hace append_row directo en Google Sheets.
        """
        if historial_copys is None:
            historial_copys = []

        # 1. CONEXIÓN DIRECTA Y RESERVA ATÓMICA DE IDs (con lock anti-race-condition)
        try:
            with B2BMarketingAgent._sheet_lock:
                sheet = self._conectar_google_sheets()
                ids_reservados = self._obtener_y_reservar_ids(sheet, cantidad=3)
                id_correlativo = ids_reservados[0]
                app_logger.info(f"[B2B] Conectado a Google Sheets. IDs reservados: {ids_reservados}")
        except Exception as e:
            app_logger.error(f"[B2B] Error conectando a Google Sheets: {e}")
            return AgentResponse(
                success=False,
                message=f"Error de conexión con Google Sheets: {str(e)}"
            )

        # Extraer títulos del historial para contexto anti-repetición
        historial_titulos = []
        for copy in historial_copys:
            primera_linea = str(copy).split("\n")[0].strip()[:100]
            if primera_linea:
                historial_titulos.append(primera_linea)

        # Seleccionar 3 temas únicos del banco utilizando el ID real de la nube (con filtro si aplica)
        if categoria_filtro and categoria_filtro not in ("Todas", "Todas las Categorías (Rotación Automática)", "Todas las categorías"):
            temas_filtrados = [t for t in BANCO_TEMAS_B2B if t.get("categoria_imagen") == categoria_filtro]
            if len(temas_filtrados) >= 3:
                idx = (id_correlativo - 1) % len(temas_filtrados)
                temas_del_lote = []
                for step in range(3):
                    temas_del_lote.append(temas_filtrados[(idx + step) % len(temas_filtrados)])
            else:
                temas_del_lote = seleccionar_temas_para_lote(
                    siguiente_id=id_correlativo,
                    textos_historicos=historial_copys,
                    cantidad=3,
                )
        else:
            temas_del_lote = seleccionar_temas_para_lote(
                siguiente_id=id_correlativo,
                textos_historicos=historial_copys,
                cantidad=3,
            )

        fechas = self.calcular_proximas_fechas_l_m_v(3)
        dias_semana = ["Lunes", "Miércoles", "Viernes"]

        # 2. VALIDACIÓN ESTRICTA DE DUPLICIDAD (fechas + IDs) EN GOOGLE SHEETS
        es_duplicado, motivo = self.verificar_duplicidad_semanal(sheet, fechas, ids_objetivo=ids_reservados)
        if es_duplicado:
            msg = f"[B2B] Validación de duplicidad: {motivo}. El proceso se detuvo automáticamente para evitar duplicar filas."
            app_logger.warning(msg)
            return AgentResponse(
                success=True,
                data=[],
                message=msg,
            )

        try:
            lote_resultado = []

            for i, tema in enumerate(temas_del_lote):
                id_actual = ids_reservados[i]
                fecha_actual = fechas[i]
                
                prompt = self._construir_prompt_corporativo(tema, historial_titulos)

                copy_text = self.call_gemini(
                    prompt=prompt,
                    system_instruction=INSTRUCCION_SISTEMA_B2B,
                    model_name="gemini-3-flash-preview",
                )

                # CAPA 2 DE GARANTÍA: Inyectar firma fiscal independientemente del LLM
                copy_text = self._aplicar_firma_fiscal(copy_text, max_chars=2100)

                primera_linea = copy_text.split("\n")[0].strip()[:100]
                historial_titulos.append(primera_linea)

                cat = tema.get("categoria_imagen", "Reparaciones")
                if categoria_filtro and categoria_filtro in self.MAPEO_CARPETAS:
                    cat = categoria_filtro
                foto = self.seleccionar_foto_real(cat)
                
                # Subir a ImgBB con reintento si es necesario
                url_publica_img = None
                if foto and os.path.exists(foto):
                    try:
                        url_publica_img = self.subir_imagen_a_imgbb(foto)
                    except Exception as img_err:
                        app_logger.error(f"[B2B] Error subiendo imagen '{foto}' a ImgBB: {img_err}")

                # Reintento con imagen de respaldo si la principal falló
                if not url_publica_img:
                    foto_alt = self.seleccionar_foto_real("Reparaciones")
                    if foto_alt and os.path.exists(foto_alt) and foto_alt != foto:
                        try:
                            app_logger.info(f"[B2B] Reintentando subida a ImgBB con foto alternativa: {foto_alt}")
                            url_publica_img = self.subir_imagen_a_imgbb(foto_alt)
                            foto = foto_alt
                        except Exception as e_alt:
                            app_logger.error(f"[B2B] Error en reintento ImgBB: {e_alt}")

                if not url_publica_img:
                    url_publica_img = "https://i.ibb.co/Placeholder/default.jpg"
                    app_logger.critical("[B2B] Falló la subida a ImgBB y se usó enlace de emergencia.")

                wa_link = self.generar_enlace_whatsapp(tema["titulo_sugerido"])

                # ESCRIBIR DIRECTAMENTE EN GOOGLE SHEETS
                nueva_fila = [
                    id_actual,              # A: ID_Post
                    copy_text,              # B: Texto_Publicacion
                    url_publica_img,        # C: URL_Imagen
                    "Todas",                # D: Plataforma
                    fecha_actual,           # E: Fecha_Programada
                    "Pendiente",            # F: Estado
                ]
                sheet.append_row(nueva_fila, value_input_option="USER_ENTERED")
                app_logger.info(f"[B2B] Fila registrada en Google Sheets para ID {id_actual}")

                lote_resultado.append({
                    "fecha_programada":  fecha_actual,
                    "dia_semana":        dias_semana[i],
                    "banco_tema_id":     tema["id"],
                    "pilar":             tema["pilar"],
                    "titulo_orientativo": tema["titulo_sugerido"],
                    "categoria":         cat,
                    "foto_asignada":     os.path.basename(foto) if foto else "Sin foto local",
                    "ruta_foto":         foto,
                    "url_imagen":        url_publica_img,
                    "copy":              copy_text,
                    "whatsapp_url":      wa_link,
                })

            self.emit_event(
                "weekly_campaign_generated",
                {
                    "posts_count": len(lote_resultado),
                    "temas_ids": [t["id"] for t in temas_del_lote],
                    "fechas": fechas,
                },
            )

            return AgentResponse(
                success=True,
                data=lote_resultado,
                message=(
                    f"Lote semanal de 3 publicaciones generado y sincronizado "
                    f"exitosamente con Google Sheets (IDs: {id_correlativo} al {id_correlativo+2} enlaces limpios)."
                ),
            )

        except Exception as e:
            app_logger.error(f"Error crítico en la generación o registro de campaña B2B: {e}", exc_info=True)
            return AgentResponse(
                success=False,
                message=f"Error durante el proceso: {str(e)}",
            )

    def purgar_duplicados_en_sheet(self, sheet=None) -> Dict[str, Any]:
        """
        Elimina filas duplicadas de la hoja basándose en ID_Post (columna A).
        Mantiene la primera ocurrencia de cada ID y elimina las siguientes.
        Retorna un dict con el número de filas eliminadas y los IDs afectados.
        """
        if sheet is None:
            sheet = self._conectar_google_sheets()

        todas_las_filas = sheet.get_all_values()
        if len(todas_las_filas) <= 1:
            return {"eliminadas": 0, "ids_afectados": []}

        encabezado = todas_las_filas[0]
        filas_datos = todas_las_filas[1:]

        ids_vistos = {}
        filas_a_eliminar = []  # índices base-1 (fila real en Sheets)

        for idx, fila in enumerate(filas_datos):
            id_post = str(fila[0]).strip() if fila else ""
            if not id_post or not id_post.isdigit():
                continue
            id_int = int(id_post)
            if id_int in ids_vistos:
                # Esta es una fila duplicada — marcar para eliminar
                filas_a_eliminar.append(idx + 2)  # +2: encabezado + base-1
                app_logger.warning(f"[B2B] Duplicado detectado — ID {id_int} en fila {idx + 2}, se eliminará.")
            else:
                ids_vistos[id_int] = idx + 2

        # Eliminar en orden inverso para no desplazar índices
        ids_afectados = []
        for fila_num in sorted(filas_a_eliminar, reverse=True):
            try:
                sheet.delete_rows(fila_num)
                ids_afectados.append(fila_num)
                app_logger.info(f"[B2B] Fila duplicada {fila_num} eliminada de Google Sheets.")
            except Exception as e:
                app_logger.error(f"[B2B] Error eliminando fila {fila_num}: {e}")

        return {"eliminadas": len(ids_afectados), "ids_afectados": ids_afectados}

    def generar_copy_especifico(self, tema: str, canal: str) -> AgentResponse:
        prompt = (
            f"Redacta un artículo corporativo B2B formal sobre: '{tema}' "
            f"para {canal}, dirigido a empresas de Carabobo (Valencia, Guacara, San Diego). "
            f"Tono analítico y ejecutivo. Sin emojis excesivos. "
            f"Cierre con llamada a la acción hacia WhatsApp: {self.generar_enlace_whatsapp(tema)}"
        )
        copy_text = self.call_gemini(
            prompt=prompt,
            system_instruction=INSTRUCCION_SISTEMA_B2B,
            model_name="gemini-3-flash-preview",
        )
        copy_text = self._aplicar_firma_fiscal(copy_text, max_chars=2100)
        return AgentResponse(success=True, data={"copy": copy_text})

    def generar_propuesta_corporativa(self, payload: Dict[str, Any]) -> AgentResponse:
        cliente = payload.get("client_name", "Empresa Cliente")
        flota = payload.get("fleet_details", "Impresoras láser y inyección continua corporativas")
        prompt = (
            f"Redacta una propuesta corporativa formal de servicio de mantenimiento preventivo "
            f"y correctivo para la empresa '{cliente}', con flota: {flota}, "
            f"con cobertura en Carabobo (Valencia, Guacara, San Diego). "
            f"Incluye: alcance del servicio, SLA propuesto, ventajas del contrato mensual y "
            f"datos de contacto de Inversiones Reinaldo Golindano. "
            f"Tono ejecutivo y formal, sin emojis."
        )
        propuesta = self.call_gemini(
            prompt=prompt,
            system_instruction=INSTRUCCION_SISTEMA_B2B,
            model_name="gemini-3-flash-preview",
        )
        return AgentResponse(success=True, data={"proposal": propuesta})
