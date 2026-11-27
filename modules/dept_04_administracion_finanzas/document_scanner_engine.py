"""
=============================================================================
SISTEMA DE GESTIÓN DE INVERSIONES REINALDO GOLINDANO
Departamento: ADMINISTRACIÓN Y FINANZAS
Módulo: document_scanner_engine.py
Descripción: Motor de ingesta, OCR con Gemini Vision, clasificación de documentos
             (Facturas de Venta, Retenciones IVA, Comprobantes de Pago) y
             gestión del ciclo de vida de archivos escaneados (01_pendientes,
             02_procesados, 03_archivados) con auditoría inmutable.
=============================================================================
"""

import os
import re
import json
import time
import shutil
import datetime
from typing import Dict, Any, List, Optional, Tuple
from PIL import Image

from config import SystemConfig
from core.logger import app_logger
from modules.dept_04_administracion_finanzas.payment_gateways import BCVExchangeRateProvider

VENEZUELA_TZ = datetime.timezone(datetime.timedelta(hours=-4))

# ─── Constantes Fiscales y Formatos ─────────────────────────────────────────

# Estructura estricta e inmutable de la hoja 'Lista de Clientes' en Google Sheets (8 columnas oficiales)
HEADERS_LISTA_CLIENTES = [
    "N°",
    "Nombre",
    "RIF",
    "Contacto",
    "Teléfono",
    "Dirección",
    "Categoría",
    "Última Facturación"
]

# Tipos de documentos soportados
DOC_TYPE_FACTURA_VENTA = "FACTURA_VENTA"
DOC_TYPE_RETENCION_IVA = "RETENCION_IVA"
DOC_TYPE_COMPROBANTE_PAGO = "COMPROBANTE_PAGO"
DOC_TYPE_DESCONOCIDO = "DESCONOCIDO"

# Extensiones de archivo admitidas para escaneo
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".jfif", ".bmp", ".pdf"}


def normalizar_rif(rif_raw: str) -> str:
    """Normaliza un RIF al formato canónico (ej: J-12345678-9, V-13508338-7)."""
    if not rif_raw:
        return "N/A"
    clean = re.sub(r"[^a-zA-Z0-9]", "", str(rif_raw)).upper()
    if not clean:
        return "N/A"
    
    letra = clean[0] if clean[0] in "JVGEPG" else "J"
    cuerpo = clean[1:] if clean[0] in "JVGEPG" else clean
    
    if len(cuerpo) >= 8:
        digitos = cuerpo[:-1]
        verificador = cuerpo[-1]
        return f"{letra}-{digitos}-{verificador}"
    elif len(cuerpo) > 0:
        return f"{letra}-{cuerpo}"
    return clean


def armar_fila_cliente(
    numero_correlativo: int,
    nombre: str,
    rif: str,
    contacto: str = "",
    telefono: str = "",
    direccion: str = "",
    categoria: str = "Empresarial",
    ultima_facturacion: str = ""
) -> List[Any]:
    """
    Construye la fila respetando estrictamente el esquema de 8 columnas de 'Lista de Clientes':
    [N°, Nombre, RIF, Contacto, Teléfono, Dirección, Categoría, Última Facturación]
    """
    return [
        numero_correlativo,
        nombre.strip() if nombre else "Cliente Sin Nombre",
        normalizar_rif(rif),
        contacto.strip() if contacto else "",
        telefono.strip() if telefono else "",
        direccion.strip() if direccion else "",
        categoria.strip() if categoria else "Empresarial",
        ultima_facturacion.strip() if ultima_facturacion else datetime.datetime.now(VENEZUELA_TZ).strftime("%Y-%m-%d")
    ]


class DocumentScannerEngine:
    """
    Motor centralizado de escaneo OCR, clasificación inteligente y trazabilidad
    para documentos administrativos (Facturas, Retenciones y Comprobantes).
    """

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or SystemConfig.GEMINI_API_KEY
        self.client = None
        self._init_gemini()

    def _init_gemini(self):
        """Inicializa el cliente de Gemini usando google.genai con fallback a google.generativeai."""
        if not self.api_key:
            app_logger.warning("[ScannerEngine] GEMINI_API_KEY no configurada.")
            return

        try:
            from google import genai
            self.client = genai.Client(api_key=self.api_key)
            self._use_new_sdk = True
            app_logger.info("[ScannerEngine] SDK google.genai inicializado correctamente.")
        except Exception as e:
            try:
                import google.generativeai as genai_old
                genai_old.configure(api_key=self.api_key)
                self.client = genai_old
                self._use_new_sdk = False
                app_logger.info("[ScannerEngine] SDK google.generativeai (fallback) inicializado.")
            except Exception as e2:
                app_logger.error(f"[ScannerEngine] Error inicializando SDK de Gemini: {e2}")

    # ─── Gestión de Archivos y Carpetas ─────────────────────────────────────────

    def get_pendientes_dir(self) -> str:
        d = getattr(SystemConfig, "SCANS_PENDIENTES_DIR", os.path.join(SystemConfig.DATA_DIR, "scans_inbox", "01_pendientes"))
        os.makedirs(d, exist_ok=True)
        return d

    def get_procesados_dir(self) -> str:
        d = getattr(SystemConfig, "SCANS_PROCESADOS_DIR", os.path.join(SystemConfig.DATA_DIR, "scans_inbox", "02_procesados"))
        os.makedirs(d, exist_ok=True)
        return d

    def get_archivados_dir(self) -> str:
        d = getattr(SystemConfig, "SCANS_ARCHIVADOS_DIR", os.path.join(SystemConfig.DATA_DIR, "scans_inbox", "03_archivados"))
        os.makedirs(d, exist_ok=True)
        return d

    def get_history_file(self) -> str:
        f = getattr(SystemConfig, "SCANS_HISTORY_FILE", os.path.join(SystemConfig.DATA_DIR, "scans_history.json"))
        if not os.path.exists(f):
            try:
                os.makedirs(os.path.dirname(f), exist_ok=True)
                with open(f, "w", encoding="utf-8") as fp:
                    fp.write("[]")
            except Exception:
                pass
        return f

    def list_pending_documents(self) -> List[Dict[str, Any]]:
        """Lista todos los archivos pendientes en data/scans_inbox/01_pendientes ordenados por fecha."""
        p_dir = self.get_pendientes_dir()
        documentos = []

        try:
            for fname in os.listdir(p_dir):
                fpath = os.path.join(p_dir, fname)
                if not os.path.isfile(fpath):
                    continue
                ext = os.path.splitext(fname)[1].lower()
                if ext in ALLOWED_EXTENSIONS:
                    stat = os.stat(fpath)
                    mod_dt = datetime.datetime.fromtimestamp(stat.st_mtime, VENEZUELA_TZ)
                    documentos.append({
                        "filename": fname,
                        "path": fpath,
                        "extension": ext,
                        "size_bytes": stat.st_size,
                        "size_kb": round(stat.st_size / 1024, 1),
                        "modified_at": mod_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        "timestamp": stat.st_mtime
                    })
        except Exception as e:
            app_logger.error(f"[ScannerEngine] Error listando pendientes: {e}")

        # Ordenar: más recientes primero
        documentos.sort(key=lambda x: x["timestamp"], reverse=True)
        return documentos

    # ─── Extracción Inteligente con Gemini Vision ───────────────────────────────

    def analyze_document(self, file_path: str) -> Dict[str, Any]:
        """
        Analiza una imagen o PDF con Gemini Vision para clasificar el documento
        (Factura de Venta, Retención IVA o Comprobante de Pago) y extraer
        todos los campos estructurados necesarios para la confirmación del usuario.
        """
        if not file_path or not os.path.exists(file_path):
            return {
                "success": False,
                "error": f"Archivo no encontrado: {file_path}",
                "tipo_documento": DOC_TYPE_DESCONOCIDO,
                "datos": {}
            }

        ext = os.path.splitext(file_path)[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            return {
                "success": False,
                "error": f"Extensión no permitida ({ext}). Formatos: JPG, PNG, WEBP, PDF.",
                "tipo_documento": DOC_TYPE_DESCONOCIDO,
                "datos": {}
            }

        # Tasa oficial actual BCV para contexto y conversiones automáticas
        bcv_info = BCVExchangeRateProvider.get_official_rate()
        tasa_bcv_actual = float(bcv_info.get("rate", SystemConfig.DEFAULT_BCV_RATE))

        prompt_analisis = f"""
Eres un auditor fiscal y contable senior experto en Venezuela (SENIAT, Providencias SNAT/2026/00080 y 00093).
Analiza detalladamente esta imagen de documento escaneado/fotografiado y clasifícalo en UNO de los siguientes tipos:

1. "FACTURA_VENTA": Factura manual, talonario o formato fiscal emitido (o por emitir) a un cliente.
2. "RETENCION_IVA": Comprobante de Retención de Impuesto al Valor Agregado emitido por un Agente de Retención (Contribuyente Especial) a Inversiones Reinaldo Golindano.
3. "COMPROBANTE_PAGO": Captura de transferencia bancaria, Pago Móvil o recibo de cobro/depósito bancario.
4. "DESCONOCIDO": Si no corresponde a ninguno de los anteriores.

Tasa oficial BCV referencial del día: {tasa_bcv_actual:.2f} Bs/USD.
Emisor de la empresa: Inversiones Reinaldo Golindano Romero (RIF: V-13508338-7).

INSTRUCCIONES DE EXTRACCIÓN SEGÚN EL TIPO:

SI ES "FACTURA_VENTA":
- n_factura: Número visible de la factura (ej: "000124", "124").
- n_control: Número de control fiscal (ej: "00-000456").
- fecha_emision: Fecha en formato YYYY-MM-DD.
- cliente_nombre: Nombre o Razón Social del Cliente.
- cliente_rif: RIF del Cliente (normalizado: V-..., J-..., G-..., E-...).
- cliente_telefono: Teléfono del cliente si aparece en el encabezado.
- cliente_direccion: Dirección fiscal si aparece.
- cliente_categoria: "Empresarial", "Industrial", "Particular" o "Taller".
- monto_subtotal_bs: Base imponible en Bolívares.
- alicuota_iva: Normalmente 16.0.
- monto_iva_bs: Monto del IVA (16%) en Bolívares.
- monto_total_bs: Total de la factura en Bolívares.
- monto_total_usd: Total equivalente en USD (si está reflejado explícitamente o calcula total_bs / tasa).
- tasa_bcv: Tasa reflejada o usa {tasa_bcv_actual:.2f}.
- condicion_pago: "Contado" o "Crédito".
- es_agente_retencion: true si el cliente es persona jurídica o indica retención, false si es persona natural ordinaria.
- concepto: Resumen de los ítems o servicios prestados.

SI ES "RETENCION_IVA":
- n_comprobante: Número oficial del comprobante de retención (ej: "2026110000045").
- fecha_comprobante: Fecha de emisión del comprobante (YYYY-MM-DD).
- agente_nombre: Razón social del Agente de Retención (el cliente retenedor).
- agente_rif: RIF del Agente de Retención.
- n_factura_afectada: Número de la factura que se retiene (ej: "000124").
- n_control_factura: Número de control de la factura retenida.
- total_factura_bs: Monto total de la factura en Bolívares.
- base_imponible_bs: Base imponible de la factura.
- iva_total_bs: Total IVA de la factura.
- pct_retencion: "75%" o "100%".
- monto_retenido_bs: Monto de IVA retenido en Bolívares.
- neto_a_pagar_bs: Monto líquido restante que el cliente debe pagar en banco.

SI ES "COMPROBANTE_PAGO":
- banco_origen: Banco emisor (Mercantil, Banesco, Provincial, Venezuela, etc.).
- banco_destino: Banco receptor si aparece.
- referencia: Número de referencia / confirmación / operación.
- fecha_pago: Fecha del pago (YYYY-MM-DD).
- monto: Monto numérico pagado.
- moneda: "BS" o "USD".
- pagador_nombre: Nombre del titular que transfirió.
- pagador_rif_cedula: Cédula o RIF del pagador.
- concepto: Motivo o concepto anotado en la transferencia.

Devuelve ÚNICAMENTE un JSON válido con la siguiente estructura exacta (sin texto introductorio ni explicaciones):
{{
  "tipo_documento": "FACTURA_VENTA" | "RETENCION_IVA" | "COMPROBANTE_PAGO" | "DESCONOCIDO",
  "confianza_extraccion": 0.0 a 1.0,
  "observaciones_ia": "Breve nota sobre la legibilidad y hallazgos clave",
  "datos": {{
    ... campos según el tipo identificado ...
  }}
}}
"""

        raw_resp = self._call_gemini_vision(prompt_analisis, file_path)
        if not raw_resp:
            return {
                "success": False,
                "error": "No se obtuvo respuesta del modelo de visión.",
                "tipo_documento": DOC_TYPE_DESCONOCIDO,
                "datos": {}
            }

        parsed_json = self._extract_json_from_text(raw_resp)
        if not parsed_json or "tipo_documento" not in parsed_json:
            return {
                "success": False,
                "error": "No se pudo estructurar el JSON desde la imagen.",
                "raw_response": raw_resp,
                "tipo_documento": DOC_TYPE_DESCONOCIDO,
                "datos": {}
            }

        tipo_doc = parsed_json.get("tipo_documento", DOC_TYPE_DESCONOCIDO)
        datos = parsed_json.get("datos", {})

        # Post-procesamiento y saneamiento de datos
        datos = self._sanitize_extracted_data(tipo_doc, datos, tasa_bcv_actual)

        # Análisis y sugerencia inteligente de Camino (1, 2, 3 o 4)
        camino_sug, camino_motivo, matches = self._recomendar_camino_administrativo(tipo_doc, datos)

        return {
            "success": True,
            "tipo_documento": tipo_doc,
            "confianza_extraccion": parsed_json.get("confianza_extraccion", 0.9),
            "observaciones_ia": parsed_json.get("observaciones_ia", ""),
            "camino_sugerido": camino_sug,
            "camino_motivo": camino_motivo,
            "coincidencias_locales": matches,
            "tasa_bcv_aplicada": tasa_bcv_actual,
            "datos": datos,
            "file_path": file_path,
            "filename": os.path.basename(file_path)
        }

    def _call_gemini_vision(self, prompt: str, file_path: str) -> Optional[str]:
        """Ejecuta la llamada a Gemini Vision con lista de respaldo y reintentos ante 503."""
        if not self.client:
            raise ValueError("Cliente Gemini no disponible. Verifique GEMINI_API_KEY.")

        ext = os.path.splitext(file_path)[1].lower()

        # Abrir imagen con PIL si es formato de imagen
        img_obj = None
        if ext in {".jpg", ".jpeg", ".png", ".webp", ".jfif", ".bmp"}:
            try:
                img_obj = Image.open(file_path)
            except Exception as e:
                app_logger.error(f"[ScannerEngine] Error abriendo imagen con PIL: {e}")
                return None

        # Modelos priorizados
        modelos = ["gemini-3-flash-preview", "gemini-3.6-flash", "gemini-3.8-flash", "gemini-flash-lite-latest"]

        for modelo in modelos:
            for intento in range(1, 3):
                try:
                    if self._use_new_sdk:
                        from google.genai import types
                        config = types.GenerateContentConfig(temperature=0.1)

                        contents_payload = []
                        if img_obj:
                            contents_payload = [prompt, img_obj]
                        elif ext == ".pdf":
                            with open(file_path, "rb") as pdf_f:
                                pdf_bytes = pdf_f.read()
                            contents_payload = [
                                prompt,
                                types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf")
                            ]

                        resp = self.client.models.generate_content(
                            model=modelo,
                            contents=contents_payload,
                            config=config
                        )
                        if resp and resp.text:
                            return resp.text.strip()
                    else:
                        m = self.client.GenerativeModel(modelo)
                        if img_obj:
                            resp = m.generate_content([img_obj, prompt])
                            if resp and resp.text:
                                return resp.text.strip()
                except Exception as ex:
                    err_str = str(ex)
                    app_logger.warning(f"[ScannerEngine] Intento {intento} con modelo {modelo} falló: {err_str[:120]}")
                    if "503" in err_str or "UNAVAILABLE" in err_str:
                        time.sleep(1.5)
                        continue
                    break

        return None

    def _extract_json_from_text(self, text: str) -> Optional[Dict[str, Any]]:
        """Limpia bloques de código markdown y parsea JSON de forma tolerante."""
        if not text:
            return None
        clean = text.strip()
        if "```json" in clean:
            clean = clean.split("```json")[1].split("```")[0].strip()
        elif "```" in clean:
            clean = clean.split("```")[1].split("```")[0].strip()

        try:
            return json.loads(clean)
        except Exception:
            # Buscar el primer '{' y el último '}'
            match = re.search(r"\{.*\}", clean, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(0))
                except Exception:
                    pass
        return None

    def _sanitize_extracted_data(self, tipo_doc: str, datos: Dict[str, Any], tasa_bcv: float) -> Dict[str, Any]:
        """Valida, formatea y completa montos y RIFs en los datos extraídos."""
        today_str = datetime.datetime.now(VENEZUELA_TZ).strftime("%Y-%m-%d")

        if tipo_doc == DOC_TYPE_FACTURA_VENTA:
            datos["cliente_rif"] = normalizar_rif(datos.get("cliente_rif", ""))
            datos["fecha_emision"] = datos.get("fecha_emision") or today_str
            
            # Sanitizar montos
            total_bs = float(datos.get("monto_total_bs") or 0.0)
            total_usd = float(datos.get("monto_total_usd") or 0.0)
            
            if total_bs > 0 and total_usd <= 0:
                total_usd = round(total_bs / tasa_bcv, 2)
            elif total_usd > 0 and total_bs <= 0:
                total_bs = round(total_usd * tasa_bcv, 2)
                
            subtotal_bs = float(datos.get("monto_subtotal_bs") or (round(total_bs / 1.16, 2) if total_bs > 0 else 0.0))
            iva_bs = float(datos.get("monto_iva_bs") or (round(total_bs - subtotal_bs, 2) if total_bs > 0 else 0.0))
            
            datos["monto_total_bs"] = round(total_bs, 2)
            datos["monto_total_usd"] = round(total_usd, 2)
            datos["monto_subtotal_bs"] = round(subtotal_bs, 2)
            datos["monto_iva_bs"] = round(iva_bs, 2)
            datos["tasa_bcv"] = float(datos.get("tasa_bcv") or tasa_bcv)
            datos["alicuota_iva"] = 16.0

        elif tipo_doc == DOC_TYPE_RETENCION_IVA:
            datos["agente_rif"] = normalizar_rif(datos.get("agente_rif", ""))
            datos["fecha_comprobante"] = datos.get("fecha_comprobante") or today_str
            
            total_factura_bs = float(datos.get("total_factura_bs") or 0.0)
            base_bs = float(datos.get("base_imponible_bs") or (round(total_factura_bs / 1.16, 2) if total_factura_bs > 0 else 0.0))
            iva_total_bs = float(datos.get("iva_total_bs") or (round(base_bs * 0.16, 2) if base_bs > 0 else 0.0))
            
            pct_str = str(datos.get("pct_retencion", "75%"))
            pct_num = 100.0 if "100" in pct_str else 75.0
            pct_val = pct_num / 100.0
            
            monto_retenido = float(datos.get("monto_iva_retenido_bs") or round(iva_total_bs * pct_val, 2))
            neto_pagar = float(datos.get("neto_a_pagar_bs") or round(total_factura_bs - monto_retenido, 2))
            
            datos["pct_retencion"] = f"{int(pct_num)}%"
            datos["total_factura_bs"] = round(total_factura_bs, 2)
            datos["base_imponible_bs"] = round(base_bs, 2)
            datos["iva_total_bs"] = round(iva_total_bs, 2)
            datos["monto_iva_retenido_bs"] = round(monto_retenido, 2)
            datos["neto_a_pagar_bs"] = round(neto_pagar, 2)

        elif tipo_doc == DOC_TYPE_COMPROBANTE_PAGO:
            datos["fecha_pago"] = datos.get("fecha_pago") or today_str
            datos["monto"] = round(float(datos.get("monto") or 0.0), 2)
            datos["moneda"] = str(datos.get("moneda") or "BS").upper()
            if datos.get("pagador_rif_cedula"):
                datos["pagador_rif_cedula"] = normalizar_rif(datos["pagador_rif_cedula"])

        return datos

    # ─── Cruce y Detección del Camino Administrativo (1 al 4) ─────────────────

    def _recomendar_camino_administrativo(self, tipo_doc: str, datos: Dict[str, Any]) -> Tuple[int, str, Dict[str, Any]]:
        """
        Inspecciona los registros locales (cotizaciones, ledger, cxc_cxp) para recomendar
        el camino administrativo óptimo (1, 2, 3 o 4) con su debida justificación.
        """
        matches = {
            "cotizacion": None,
            "transaccion_previa": None,
            "cxc_existente": None
        }

        # CASO 4: Si es comprobante de retención, va directo a Camino 4
        if tipo_doc == DOC_TYPE_RETENCION_IVA:
            n_fact = datos.get("n_factura_afectada", "")
            return 4, f"Comprobante de retención detectado para factura N° {n_fact or 'S/N'}. Se actualizará la retención sin duplicar la venta.", matches

        # CASO DE FACTURA DE VENTA: Evaluar Camino 1, 2 o 3
        if tipo_doc == DOC_TYPE_FACTURA_VENTA:
            n_fact = datos.get("n_factura", "")
            cliente_rif = datos.get("cliente_rif", "")
            cliente_nombre = datos.get("cliente_nombre", "").lower()
            monto_usd = float(datos.get("monto_total_usd", 0.0))
            condicion = str(datos.get("condicion_pago", "Contado")).lower()

            # 1. Buscar coincidencia en Cuentas por Cobrar (CxC)
            cxc_path = getattr(SystemConfig, "CXC_CXP_FILE", os.path.join(SystemConfig.DATA_DIR, "cxc_cxp.json"))
            if os.path.exists(cxc_path):
                try:
                    with open(cxc_path, "r", encoding="utf-8") as f:
                        cxc_items = json.load(f)
                        for item in cxc_items:
                            if item.get("type") == "CxC" and item.get("status") in ("Pendiente", "Abonado"):
                                if n_fact and n_fact in str(item.get("concept", "")):
                                    matches["cxc_existente"] = item
                                    break
                except Exception:
                    pass

            # 2. Buscar si hubo un pago previo en el Libro Mayor (ledger.json)
            ledger_path = getattr(SystemConfig, "LEDGER_FILE", os.path.join(SystemConfig.DATA_DIR, "ledger.json"))
            if os.path.exists(ledger_path):
                try:
                    with open(ledger_path, "r", encoding="utf-8") as f:
                        ledger_items = json.load(f)
                        for trx in reversed(ledger_items):
                            if trx.get("type") in ("Ingreso", "INGRESO"):
                                desc = str(trx.get("description", "")).lower()
                                t_usd = float(trx.get("amount_usd", 0.0))
                                # Coincidencia de cliente o monto similar sin factura vinculada
                                if abs(t_usd - monto_usd) <= 1.0 or (cliente_nombre and cliente_nombre in desc):
                                    if "fact" not in desc and not trx.get("n_factura"):
                                        matches["transaccion_previa"] = trx
                                        break
                except Exception:
                    pass

            # 3. Buscar si proviene de una cotización (cotizaciones.json)
            quotes_path = getattr(SystemConfig, "QUOTES_FILE", os.path.join(SystemConfig.DATA_DIR, "cotizaciones.json"))
            if os.path.exists(quotes_path):
                try:
                    with open(quotes_path, "r", encoding="utf-8") as f:
                        quotes = json.load(f)
                        for q in reversed(quotes):
                            q_client = str(q.get("client_name", "")).lower()
                            q_total = float(q.get("total_usd", 0.0))
                            if (cliente_nombre and cliente_nombre in q_client) or abs(q_total - monto_usd) <= 1.0:
                                matches["cotizacion"] = q
                                break
                except Exception:
                    pass

            # EVALUACIÓN DE CAMINOS:
            if matches["transaccion_previa"]:
                return 1, f"Se detectó un ingreso previo registrado (${matches['transaccion_previa'].get('amount_usd'):.2f} USD). Se cruzará con la factura para evitar duplicar caja.", matches

            if "crédito" in condicion or "credito" in condicion or matches["cxc_existente"]:
                return 2, "La factura indica condición a crédito o pendiente de cobro. Se registrará la venta y se creará la Cuenta por Cobrar (CxC).", matches

            # Por defecto: Camino 3 (Venta directa / Contado)
            ret_str = "con retención inmediata" if datos.get("es_agente_retencion") else "de contado estándar"
            return 3, f"Trabajo directo o venta en mostrador {ret_str}. Se asentará la venta y se actualizará 'Lista de Clientes'.", matches

        return 3, "Documento procesado para revisión y confirmación del usuario.", matches

    # ─── Movimiento de Archivos y Auditoría Inmutable ───────────────────────────

    def move_file_to_processed(
        self,
        file_path: str,
        doc_type: str = "FACTURA_VENTA",
        doc_id: str = "",
        metadata: Dict[str, Any] = None,
        camino_usado: int = 3
    ) -> Tuple[bool, str]:
        """
        Mueve un archivo verificado de 01_pendientes a 02_procesados renombrándolo
        con sello de fecha, tipo y correlativo. Registra en scans_history.json.
        Retorna (True, nuevo_path) en caso exitoso, (False, mensaje_error) en caso de fallo.
        """
        if not os.path.exists(file_path):
            return False, f"Archivo no encontrado para mover: {file_path}"

        proc_dir = self.get_procesados_dir()
        now_dt = datetime.datetime.now(VENEZUELA_TZ)
        date_stamp = now_dt.strftime("%Y%m%d_%H%M%S")

        orig_fname = os.path.basename(file_path)
        name_clean = re.sub(r"[^a-zA-Z0-9_\-\.]", "_", orig_fname)
        safe_id = re.sub(r"[^a-zA-Z0-9_\-]", "", str(doc_id or "S-N"))

        new_filename = f"{date_stamp}_C{camino_usado}_{doc_type}_{safe_id}_{name_clean}"
        dest_path = os.path.join(proc_dir, new_filename)

        try:
            shutil.move(file_path, dest_path)
            app_logger.info(f"[ScannerEngine] Archivo movido a PROCESADOS: {new_filename}")
        except Exception as e:
            return False, f"Error al mover archivo a procesados: {e}"

        # Registrar entrada en scans_history.json
        self._append_to_history({
            "id": f"SCAN-{int(time.time() * 1000)}",
            "timestamp": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "original_filename": orig_fname,
            "stored_filename": new_filename,
            "status": "PROCESADO",
            "doc_type": doc_type,
            "doc_id": safe_id,
            "camino_aplicado": camino_usado,
            "original_path": file_path,
            "dest_path": dest_path,
            "metadata": metadata or {}
        })

        return True, dest_path

    def move_file_to_archived(
        self,
        file_path: str,
        reason: str = "Descartado por usuario",
        motivo: str = "",
        metadata: Dict[str, Any] = None
    ) -> Tuple[bool, str]:
        """
        Mueve un archivo descartado a 03_archivados sin eliminarlo del disco.
        Registra la auditoría y motivo en scans_history.json.
        Retorna (True, nuevo_path) en caso exitoso, (False, mensaje_error) en caso de fallo.
        """
        # Aceptar tanto 'motivo' (parámetro de la vista) como 'reason' (nombre original)
        razon_final = motivo or reason or "Descartado por usuario"

        if not os.path.exists(file_path):
            return False, f"Archivo no encontrado para archivar: {file_path}"

        arch_dir = self.get_archivados_dir()
        now_dt = datetime.datetime.now(VENEZUELA_TZ)
        date_stamp = now_dt.strftime("%Y%m%d_%H%M%S")

        orig_fname = os.path.basename(file_path)
        name_clean = re.sub(r"[^a-zA-Z0-9_\-\.]", "_", orig_fname)

        new_filename = f"{date_stamp}_ARCHIVADO_{name_clean}"
        dest_path = os.path.join(arch_dir, new_filename)

        try:
            shutil.move(file_path, dest_path)
            app_logger.info(f"[ScannerEngine] Archivo movido a ARCHIVADOS: {new_filename} (Motivo: {razon_final})")
        except Exception as e:
            return False, f"Error al archivar archivo: {e}"

        self._append_to_history({
            "id": f"SCAN-{int(time.time() * 1000)}",
            "timestamp": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "original_filename": orig_fname,
            "stored_filename": new_filename,
            "status": "ARCHIVADO",
            "reason": razon_final,
            "original_path": file_path,
            "dest_path": dest_path,
            "metadata": metadata or {}
        })

        return True, dest_path

    def _append_to_history(self, entry: Dict[str, Any]) -> None:
        """Agrega un registro al archivo de auditoría scans_history.json."""
        h_file = self.get_history_file()
        records = []
        if os.path.exists(h_file):
            try:
                with open(h_file, "r", encoding="utf-8") as f:
                    records = json.load(f)
                    if not isinstance(records, list):
                        records = []
            except Exception:
                records = []

        records.append(entry)
        try:
            with open(h_file, "w", encoding="utf-8") as f:
                json.dump(records, f, indent=2, ensure_ascii=False)
        except Exception as e:
            app_logger.error(f"[ScannerEngine] Error guardando historial: {e}")

    def get_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Retorna las últimas entradas del historial de escaneos."""
        h_file = self.get_history_file()
        if not os.path.exists(h_file):
            return []
        try:
            with open(h_file, "r", encoding="utf-8") as f:
                records = json.load(f)
                if isinstance(records, list):
                    return records[-limit:]
        except Exception as e:
            app_logger.error(f"[ScannerEngine] Error leyendo historial: {e}")
        return []
