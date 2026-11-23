"""
=============================================================================
SISTEMA DE GESTIÓN DE INVERSIONES REINALDO GOLINDANO
Departamento: ADMINISTRACIÓN Y FINANZAS
Módulo: seniat_fiscal_agent.py
Descripción: Motor principal del Módulo Fiscal SENIAT.
             Gestiona Libro de Ventas, Retenciones IVA, Libro de Compras
             y el Tablero de Pre-Cierre Mensual según:
             - Providencia SNAT/2026/00093 (Libros Fiscales Bimoneda)
             - Alícuota IVA 16% vigente
             - Tasa BCV oficial del día (ve.dolarapi.com)
=============================================================================
"""

import os
import json
import time
import datetime
from typing import Dict, Any, List, Optional
import gspread
from oauth2client.service_account import ServiceAccountCredentials
from config import SystemConfig
from core.base_agent import BaseAgent, AgentResponse
from core.logger import app_logger
from modules.dept_04_administracion_finanzas.payment_gateways import BCVExchangeRateProvider


# Constantes fiscales vigentes Venezuela 2026
IVA_ALICUOTA = 0.16          # 16% IVA General
RETENCION_IVA_75 = 0.75      # 75% retención IVA agentes de retención ordinarios
RETENCION_IVA_100 = 1.00     # 100% retención IVA contribuyentes especiales
EMISOR_RIF = getattr(SystemConfig, "EMISOR_RIF", "V-13508338-7")
EMISOR_NOMBRE = getattr(SystemConfig, "EMISOR_NOMBRE", "Inversiones Reinaldo Golindano Romero")

# Nombres de hojas en Google Sheets
HOJA_LIBRO_VENTAS = "Libro_Ventas_2026"
HOJA_RETENCIONES = "Control_Retenciones_IVA"
HOJA_LIBRO_COMPRAS = "Libro_Compras_2026"
HOJA_TABLERO = "Tablero_PreCierre_Mensual"

# Encabezados oficiales de cada hoja
HEADERS_LIBRO_VENTAS = [
    "Fecha_Emision", "N_Factura", "N_Control", "Cliente", "RIF_Cliente",
    "Monto_Total_USD", "Tasa_BCV_Dia", "Total_Bs", "Base_Imponible_Bs",
    "IVA_Debito_16pct_Bs", "Es_Agente_Retencion", "Estado_Pago",
    "Fecha_Cobro", "ID_Retencion_Vinculada", "Observaciones"
]

HEADERS_RETENCIONES = [
    "ID_Retencion", "N_Factura_Vinculada", "RIF_Agente_Retencion",
    "Nombre_Agente", "Pct_Retencion_IVA", "Monto_IVA_Total_Bs",
    "Monto_IVA_Retenido_Bs", "N_Comprobante_Retencion",
    "Fecha_Recepcion_Comprobante", "Neto_Liquido_Real_Bs",
    "Estado_Comprobante", "Observaciones"
]

HEADERS_LIBRO_COMPRAS = [
    "Fecha", "Proveedor", "RIF_Proveedor", "N_Factura_Proveedor",
    "N_Control_Proveedor", "Base_Imponible_Bs", "IVA_Credito_16pct_Bs",
    "Total_Pagado_Bs", "Total_Pagado_USD", "Tasa_BCV_Dia",
    "Tipo_Compra", "Deducible_ISLR", "Observaciones"
]


class SeniatFiscalAgent(BaseAgent):
    """
    Agente Fiscal SENIAT — Gestiona los libros contables oficiales bimoneda
    según la normativa venezolana vigente (SNAT/2026/00093).
    """

    def __init__(self):
        super().__init__(
            agent_id="seniat_fiscal",
            name="Agente Fiscal SENIAT",
            department="Administración y Finanzas",
            description=(
                "Módulo de cumplimiento fiscal venezolano. Gestiona Libro de Ventas, "
                "Retenciones IVA, Libro de Compras y Tablero de Pre-Cierre Mensual "
                "según Providencia SNAT/2026/00093."
            ),
        )
        self._sheets_cache: Dict[str, Any] = {}

    # ─── Conexión Google Sheets ───────────────────────────────────────────────

    def _conectar_sheets(self):
        """Conecta con Google Sheets usando las credenciales del sistema."""
        scope = [
            "https://spreadsheets.google.com/feeds",
            "https://www.googleapis.com/auth/drive",
        ]
        env_creds = (
            os.getenv("SERVICE_ACCOUNT_JSON")
            or os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")
            or os.getenv("GOOGLE_CREDENTIALS")
        )
        if env_creds:
            try:
                key_dict = json.loads(env_creds)
                creds = ServiceAccountCredentials.from_json_keyfile_dict(key_dict, scope)
                return gspread.authorize(creds)
            except Exception as e:
                app_logger.warning(f"[SENIAT] Error con credenciales de entorno: {e}")

        rutas = [
            os.getenv("GOOGLE_APPLICATION_CREDENTIALS", ""),
            os.path.join(getattr(SystemConfig, "BASE_DIR", "."), "service_account.json"),
            "service_account.json",
            "/etc/secrets/service_account.json",
        ]
        for ruta in rutas:
            if ruta and os.path.exists(ruta):
                creds = ServiceAccountCredentials.from_json_keyfile_name(ruta, scope)
                return gspread.authorize(creds)
        raise FileNotFoundError("No se encontró service_account.json para Google Sheets.")

    def _obtener_hoja(self, nombre_spreadsheet: str, nombre_hoja: str, headers: List[str]):
        """
        Obtiene o crea una hoja dentro del spreadsheet. Si la hoja no existe,
        la crea con los encabezados definidos.
        """
        cache_key = f"{nombre_spreadsheet}:{nombre_hoja}"
        if cache_key in self._sheets_cache:
            return self._sheets_cache[cache_key]

        gc = self._conectar_sheets()
        try:
            spreadsheet = gc.open(nombre_spreadsheet)
        except gspread.exceptions.SpreadsheetNotFound:
            app_logger.error(f"[SENIAT] Spreadsheet '{nombre_spreadsheet}' no encontrado en Google Drive.")
            raise

        try:
            hoja = spreadsheet.worksheet(nombre_hoja)
            app_logger.info(f"[SENIAT] Hoja '{nombre_hoja}' encontrada.")
        except gspread.exceptions.WorksheetNotFound:
            app_logger.info(f"[SENIAT] Creando hoja '{nombre_hoja}'...")
            hoja = spreadsheet.add_worksheet(title=nombre_hoja, rows=1000, cols=len(headers) + 2)
            hoja.append_row(headers, value_input_option="USER_ENTERED")
            app_logger.info(f"[SENIAT] Hoja '{nombre_hoja}' creada con {len(headers)} columnas.")

        self._sheets_cache[cache_key] = hoja
        return hoja

    def _get_spreadsheet_name(self) -> str:
        """Retorna el nombre del spreadsheet principal del sistema."""
        return os.getenv("SPREADSHEET_FISCAL", "Inversiones_Reinaldo_Golindano_Fiscal_2026")

    # ─── Libro de Ventas ─────────────────────────────────────────────────────

    def registrar_factura_venta(self, payload: Dict[str, Any]) -> AgentResponse:
        """
        Registra una factura emitida en el Libro de Ventas bimoneda.
        Calcula automáticamente Base Imponible e IVA Débito Fiscal al 16%.
        """
        # Obtener tasa BCV oficial del día
        bcv_data = BCVExchangeRateProvider.get_official_rate()
        tasa_bcv = float(bcv_data.get("rate", SystemConfig.DEFAULT_BCV_RATE))

        # Datos de la factura
        fecha_emision = payload.get("fecha_emision") or datetime.date.today().strftime("%Y-%m-%d")
        n_factura = payload.get("n_factura", "").strip()
        n_control = payload.get("n_control", "").strip()
        cliente = payload.get("cliente", "").strip()
        rif_cliente = payload.get("rif_cliente", "").strip()
        monto_usd = float(payload.get("monto_total_usd", 0.0))
        es_agente_retencion = payload.get("es_agente_retencion", False)
        estado_pago = payload.get("estado_pago", "Contado").strip()
        fecha_cobro = payload.get("fecha_cobro", "")
        observaciones = payload.get("observaciones", "")

        # Validaciones básicas
        if not n_factura:
            return AgentResponse(success=False, message="N° de Factura es obligatorio.")
        if not cliente or not rif_cliente:
            return AgentResponse(success=False, message="Cliente y RIF del Cliente son obligatorios.")
        if monto_usd <= 0:
            return AgentResponse(success=False, message="Monto total en USD debe ser mayor a cero.")

        # Cálculos fiscales bimoneda
        total_bs = round(monto_usd * tasa_bcv, 2)
        base_imponible_bs = round(total_bs / 1.16, 2)  # Base = Total / (1 + IVA)
        iva_debito_bs = round(base_imponible_bs * IVA_ALICUOTA, 2)

        fila = [
            fecha_emision,
            n_factura,
            n_control,
            cliente,
            rif_cliente,
            monto_usd,
            tasa_bcv,
            total_bs,
            base_imponible_bs,
            iva_debito_bs,
            "Sí" if es_agente_retencion else "No",
            estado_pago,
            fecha_cobro,
            "",  # ID_Retencion_Vinculada (se llena al registrar retención)
            observaciones,
        ]

        try:
            ss_name = self._get_spreadsheet_name()
            hoja = self._obtener_hoja(ss_name, HOJA_LIBRO_VENTAS, HEADERS_LIBRO_VENTAS)
            hoja.append_row(fila, value_input_option="USER_ENTERED")
            app_logger.info(f"[SENIAT] Factura {n_factura} registrada en Libro de Ventas.")
        except Exception as e:
            return AgentResponse(success=False, message=f"Error escribiendo en Google Sheets: {e}")

        resultado = {
            "n_factura": n_factura,
            "cliente": cliente,
            "rif_cliente": rif_cliente,
            "fecha_emision": fecha_emision,
            "monto_total_usd": monto_usd,
            "tasa_bcv_dia": tasa_bcv,
            "total_bs": total_bs,
            "base_imponible_bs": base_imponible_bs,
            "iva_debito_16pct_bs": iva_debito_bs,
            "es_agente_retencion": es_agente_retencion,
            "estado_pago": estado_pago,
        }
        return AgentResponse(
            success=True,
            data=resultado,
            message=(
                f"Factura {n_factura} registrada. "
                f"Total Bs: {total_bs:,.2f} | Base Imponible: {base_imponible_bs:,.2f} Bs | "
                f"IVA Débito: {iva_debito_bs:,.2f} Bs (Tasa BCV: {tasa_bcv:,.2f})"
            ),
        )

    # ─── Control de Retenciones IVA ──────────────────────────────────────────

    def registrar_retencion_iva(self, payload: Dict[str, Any]) -> AgentResponse:
        """
        Registra la retención de IVA recibida de un agente de retención.
        Calcula el Neto Líquido Real recibido en banco (Total Factura - IVA Retenido).
        Vincula con la factura en el Libro de Ventas actualizando el campo ID_Retencion_Vinculada.
        """
        n_factura_vinculada = payload.get("n_factura_vinculada", "").strip()
        rif_agente = payload.get("rif_agente_retencion", "").strip()
        nombre_agente = payload.get("nombre_agente", "").strip()
        pct_retencion_str = payload.get("pct_retencion_iva", "75%")
        n_comprobante = payload.get("n_comprobante_retencion", "").strip()
        fecha_recepcion = payload.get("fecha_recepcion_comprobante") or datetime.date.today().strftime("%Y-%m-%d")
        total_bs_factura = float(payload.get("total_bs_factura", 0.0))
        observaciones = payload.get("observaciones", "")

        if not n_factura_vinculada:
            return AgentResponse(success=False, message="N° de Factura Vinculada es obligatorio.")
        if total_bs_factura <= 0:
            return AgentResponse(success=False, message="Total Bs de la factura debe ser mayor a cero.")

        # Determinar porcentaje de retención
        pct_num = 75.0
        if "100" in str(pct_retencion_str):
            pct_num = 100.0
        pct_retencion = pct_num / 100.0

        # Cálculos de retención
        iva_total_bs = round((total_bs_factura / 1.16) * IVA_ALICUOTA, 2)
        monto_iva_retenido_bs = round(iva_total_bs * pct_retencion, 2)
        neto_liquido_real_bs = round(total_bs_factura - monto_iva_retenido_bs, 2)

        id_retencion = f"RET-{n_factura_vinculada}-{int(time.time())}"
        estado_comprobante = "Recibido" if n_comprobante else "Pendiente"

        fila = [
            id_retencion,
            n_factura_vinculada,
            rif_agente,
            nombre_agente,
            f"{pct_num:.0f}%",
            iva_total_bs,
            monto_iva_retenido_bs,
            n_comprobante,
            fecha_recepcion,
            neto_liquido_real_bs,
            estado_comprobante,
            observaciones,
        ]

        try:
            ss_name = self._get_spreadsheet_name()
            hoja_ret = self._obtener_hoja(ss_name, HOJA_RETENCIONES, HEADERS_RETENCIONES)
            hoja_ret.append_row(fila, value_input_option="USER_ENTERED")

            # Vincular retención en el Libro de Ventas
            hoja_vtas = self._obtener_hoja(ss_name, HOJA_LIBRO_VENTAS, HEADERS_LIBRO_VENTAS)
            todos = hoja_vtas.get_all_values()
            for idx, row in enumerate(todos):
                if idx == 0:
                    continue  # saltar encabezado
                if str(row[1]).strip() == n_factura_vinculada:
                    # Columna N (índice 13) = ID_Retencion_Vinculada
                    hoja_vtas.update_cell(idx + 1, 14, id_retencion)
                    break

            app_logger.info(f"[SENIAT] Retención {id_retencion} registrada para factura {n_factura_vinculada}.")
        except Exception as e:
            return AgentResponse(success=False, message=f"Error registrando retención: {e}")

        return AgentResponse(
            success=True,
            data={
                "id_retencion": id_retencion,
                "n_factura_vinculada": n_factura_vinculada,
                "pct_retencion": f"{pct_num:.0f}%",
                "iva_total_bs": iva_total_bs,
                "monto_iva_retenido_bs": monto_iva_retenido_bs,
                "neto_liquido_real_bs": neto_liquido_real_bs,
                "estado_comprobante": estado_comprobante,
            },
            message=(
                f"Retención registrada — ID: {id_retencion} | "
                f"IVA Retenido: {monto_iva_retenido_bs:,.2f} Bs ({pct_num:.0f}%) | "
                f"Neto Líquido Real en Banco: {neto_liquido_real_bs:,.2f} Bs"
            ),
        )

    # ─── Libro de Compras ────────────────────────────────────────────────────

    def registrar_compra_proveedor(self, payload: Dict[str, Any]) -> AgentResponse:
        """
        Registra una factura de compra/gasto en el Libro de Compras.
        Calcula el Crédito Fiscal IVA recuperable al 16%.
        """
        bcv_data = BCVExchangeRateProvider.get_official_rate()
        tasa_bcv = float(bcv_data.get("rate", SystemConfig.DEFAULT_BCV_RATE))

        fecha = payload.get("fecha") or datetime.date.today().strftime("%Y-%m-%d")
        proveedor = payload.get("proveedor", "").strip()
        rif_proveedor = payload.get("rif_proveedor", "").strip()
        n_factura = payload.get("n_factura_proveedor", "").strip()
        n_control = payload.get("n_control_proveedor", "").strip()
        total_pagado_bs = float(payload.get("total_pagado_bs", 0.0))
        total_pagado_usd = float(payload.get("total_pagado_usd", 0.0))
        tipo_compra = payload.get("tipo_compra", "Gasto Operativo").strip()
        deducible_islr = payload.get("deducible_islr", True)
        observaciones = payload.get("observaciones", "")

        if not proveedor:
            return AgentResponse(success=False, message="Nombre del Proveedor es obligatorio.")

        # Si sólo se tiene USD, convertir a Bs
        if total_pagado_bs <= 0 and total_pagado_usd > 0:
            total_pagado_bs = round(total_pagado_usd * tasa_bcv, 2)
        # Si sólo se tiene Bs, convertir a USD
        if total_pagado_usd <= 0 and total_pagado_bs > 0:
            total_pagado_usd = round(total_pagado_bs / tasa_bcv, 2)

        # Cálculos de crédito fiscal
        base_imponible_bs = round(total_pagado_bs / 1.16, 2)
        iva_credito_bs = round(base_imponible_bs * IVA_ALICUOTA, 2)

        fila = [
            fecha,
            proveedor,
            rif_proveedor,
            n_factura,
            n_control,
            base_imponible_bs,
            iva_credito_bs,
            total_pagado_bs,
            total_pagado_usd,
            tasa_bcv,
            tipo_compra,
            "Sí" if deducible_islr else "No",
            observaciones,
        ]

        try:
            ss_name = self._get_spreadsheet_name()
            hoja = self._obtener_hoja(ss_name, HOJA_LIBRO_COMPRAS, HEADERS_LIBRO_COMPRAS)
            hoja.append_row(fila, value_input_option="USER_ENTERED")
            app_logger.info(f"[SENIAT] Compra de {proveedor} registrada en Libro de Compras.")
        except Exception as e:
            return AgentResponse(success=False, message=f"Error escribiendo en Libro de Compras: {e}")

        return AgentResponse(
            success=True,
            data={
                "fecha": fecha,
                "proveedor": proveedor,
                "total_pagado_bs": total_pagado_bs,
                "base_imponible_bs": base_imponible_bs,
                "iva_credito_16pct_bs": iva_credito_bs,
                "tipo_compra": tipo_compra,
            },
            message=(
                f"Compra de {proveedor} registrada. "
                f"Crédito Fiscal IVA: {iva_credito_bs:,.2f} Bs | "
                f"Base Imponible: {base_imponible_bs:,.2f} Bs"
            ),
        )

    # ─── Tablero de Pre-Cierre Mensual ───────────────────────────────────────

    def calcular_preCierre_mensual(self, year: int = None, month: int = None) -> AgentResponse:
        """
        Consolida todos los datos fiscales del mes para el tablero del contador.
        Calcula posición de IVA, flujo de caja real vs contable y genera alertas.
        """
        from datetime import timezone, timedelta
        VENEZUELA_TZ = timezone(timedelta(hours=-4))
        now_vz = datetime.datetime.now(VENEZUELA_TZ)
        year = year or now_vz.year
        month = month or now_vz.month
        periodo_str = f"{year}-{month:02d}"

        try:
            ss_name = self._get_spreadsheet_name()
            hoja_vtas = self._obtener_hoja(ss_name, HOJA_LIBRO_VENTAS, HEADERS_LIBRO_VENTAS)
            hoja_ret = self._obtener_hoja(ss_name, HOJA_RETENCIONES, HEADERS_RETENCIONES)
            hoja_comp = self._obtener_hoja(ss_name, HOJA_LIBRO_COMPRAS, HEADERS_LIBRO_COMPRAS)
        except Exception as e:
            return AgentResponse(success=False, message=f"Error conectando a Google Sheets: {e}")

        # ── Procesar Libro de Ventas ──
        ventas_rows = hoja_vtas.get_all_values()[1:]  # saltar encabezado
        total_debito_fiscal_bs = 0.0
        total_ventas_bs = 0.0
        total_base_imponible_ventas_bs = 0.0
        facturas_sin_comprobante = []
        facturas_credito_pendiente = []

        for row in ventas_rows:
            if len(row) < 10:
                continue
            fecha_str = str(row[0])[:7]  # YYYY-MM
            if fecha_str != periodo_str:
                continue
            try:
                total_bs_fac = float(str(row[7]).replace(",", "") or 0)
                base_imp_bs = float(str(row[8]).replace(",", "") or 0)
                iva_deb_bs = float(str(row[9]).replace(",", "") or 0)
                es_agente_ret = str(row[10]).strip().lower() in ("sí", "si", "yes", "true")
                estado_pago = str(row[11]).strip()
                id_ret_vinculada = str(row[13]).strip()
                n_factura = str(row[1]).strip()

                total_debito_fiscal_bs += iva_deb_bs
                total_ventas_bs += total_bs_fac
                total_base_imponible_ventas_bs += base_imp_bs

                # Alerta: agente de retención sin comprobante cargado
                if es_agente_ret and not id_ret_vinculada:
                    facturas_sin_comprobante.append(n_factura)

                # Alerta: facturas a crédito sin fecha de cobro
                if estado_pago == "Crédito" and not str(row[12]).strip():
                    facturas_credito_pendiente.append(n_factura)
            except (ValueError, IndexError):
                continue

        # ── Procesar Retenciones IVA ──
        ret_rows = hoja_ret.get_all_values()[1:]
        total_retenciones_iva_bs = 0.0
        retenciones_pendientes = []

        for row in ret_rows:
            if len(row) < 11:
                continue
            id_ret = str(row[0]).strip()
            n_fac = str(row[1]).strip()
            estado_comp = str(row[10]).strip()

            # Verificar si la retención es del período (por la factura vinculada)
            try:
                monto_ret = float(str(row[6]).replace(",", "") or 0)
                total_retenciones_iva_bs += monto_ret
                if estado_comp == "Pendiente":
                    retenciones_pendientes.append({"id": id_ret, "factura": n_fac})
            except ValueError:
                continue

        # ── Procesar Libro de Compras ──
        comp_rows = hoja_comp.get_all_values()[1:]
        total_credito_fiscal_bs = 0.0
        total_compras_bs = 0.0

        for row in comp_rows:
            if len(row) < 7:
                continue
            fecha_str = str(row[0])[:7]
            if fecha_str != periodo_str:
                continue
            try:
                credito_bs = float(str(row[6]).replace(",", "") or 0)
                total_comp_bs = float(str(row[7]).replace(",", "") or 0)
                total_credito_fiscal_bs += credito_bs
                total_compras_bs += total_comp_bs
            except ValueError:
                continue

        # ── Cálculo de Cuota Tributaria ──
        cuota_tributaria_neta_bs = round(
            total_debito_fiscal_bs - total_credito_fiscal_bs - total_retenciones_iva_bs, 2
        )
        excedente_credito_fiscal = max(0.0, -cuota_tributaria_neta_bs)
        cuota_a_pagar = max(0.0, cuota_tributaria_neta_bs)

        # ── Flujo de Caja Real vs Contable ──
        cobrado_en_banco_bs = round(total_ventas_bs - total_retenciones_iva_bs, 2)
        utilidad_bruta_contable_bs = round(total_base_imponible_ventas_bs - total_compras_bs, 2)
        delta_flujo_vs_contable_bs = round(cobrado_en_banco_bs - utilidad_bruta_contable_bs, 2)

        resumen = {
            "periodo": periodo_str,
            "posicion_iva": {
                "total_debito_fiscal_bs": round(total_debito_fiscal_bs, 2),
                "total_credito_fiscal_bs": round(total_credito_fiscal_bs, 2),
                "total_retenciones_iva_bs": round(total_retenciones_iva_bs, 2),
                "cuota_tributaria_neta_bs": round(cuota_a_pagar, 2),
                "excedente_credito_fiscal_bs": round(excedente_credito_fiscal, 2),
                "estado": "CUOTA A PAGAR" if cuota_a_pagar > 0 else "EXCEDENTE A FAVOR",
            },
            "flujo_caja": {
                "total_ventas_bs": round(total_ventas_bs, 2),
                "cobrado_en_banco_bs": cobrado_en_banco_bs,
                "total_compras_bs": round(total_compras_bs, 2),
                "utilidad_bruta_contable_bs": utilidad_bruta_contable_bs,
                "delta_flujo_vs_contable_bs": delta_flujo_vs_contable_bs,
            },
            "alertas": {
                "facturas_sin_comprobante_retencion": facturas_sin_comprobante,
                "count_sin_comprobante": len(facturas_sin_comprobante),
                "facturas_credito_sin_fecha_cobro": facturas_credito_pendiente,
                "count_credito_pendiente": len(facturas_credito_pendiente),
                "retenciones_comprobante_pendiente": retenciones_pendientes,
                "count_comprobantes_pendientes": len(retenciones_pendientes),
            },
        }

        # Escribir tablero en Google Sheets
        try:
            self._escribir_tablero_preCierre(resumen)
        except Exception as e:
            app_logger.warning(f"[SENIAT] No se pudo actualizar el tablero en Sheets: {e}")

        estado_iva = resumen["posicion_iva"]["estado"]
        monto_iva_msg = cuota_a_pagar if cuota_a_pagar > 0 else excedente_credito_fiscal
        return AgentResponse(
            success=True,
            data=resumen,
            message=(
                f"Pre-Cierre {periodo_str} calculado. "
                f"Posición IVA: {estado_iva} Bs {monto_iva_msg:,.2f} | "
                f"⚠️ {len(facturas_sin_comprobante)} facturas sin comprobante de retención."
            ),
        )

    def _escribir_tablero_preCierre(self, resumen: Dict[str, Any]) -> None:
        """Escribe o actualiza el Tablero de Pre-Cierre en Google Sheets."""
        ss_name = self._get_spreadsheet_name()
        gc = self._conectar_sheets()
        try:
            spreadsheet = gc.open(ss_name)
        except Exception:
            return

        try:
            hoja = spreadsheet.worksheet(HOJA_TABLERO)
        except gspread.exceptions.WorksheetNotFound:
            hoja = spreadsheet.add_worksheet(title=HOJA_TABLERO, rows=50, cols=4)

        periodo = resumen["periodo"]
        pos = resumen["posicion_iva"]
        flujo = resumen["flujo_caja"]
        alertas = resumen["alertas"]

        filas = [
            ["TABLERO DE PRE-CIERRE MENSUAL", "", "", ""],
            [f"Período: {periodo}", "", f"Generado: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}", ""],
            ["", "", "", ""],
            ["═══ POSICIÓN DE IVA ═══", "", "", ""],
            ["Total Débito Fiscal (IVA cobrado)", "Bs", pos["total_debito_fiscal_bs"], ""],
            ["Total Crédito Fiscal (IVA proveedores)", "Bs", pos["total_credito_fiscal_bs"], ""],
            ["Total Retenciones IVA (comprobantes)", "Bs", pos["total_retenciones_iva_bs"], ""],
            ["Cuota Tributaria Neta a Pagar", "Bs", pos["cuota_tributaria_neta_bs"], ""],
            ["Excedente Crédito Fiscal a Favor", "Bs", pos["excedente_credito_fiscal_bs"], ""],
            ["Estado de IVA", "", pos["estado"], ""],
            ["", "", "", ""],
            ["═══ FLUJO DE CAJA REAL ═══", "", "", ""],
            ["Total Ventas Facturadas", "Bs", flujo["total_ventas_bs"], ""],
            ["Cobrado Efectivamente en Banco", "Bs", flujo["cobrado_en_banco_bs"], ""],
            ["Total Compras / Gastos", "Bs", flujo["total_compras_bs"], ""],
            ["Utilidad Bruta Contable", "Bs", flujo["utilidad_bruta_contable_bs"], ""],
            ["Delta Flujo vs. Contable", "Bs", flujo["delta_flujo_vs_contable_bs"], ""],
            ["", "", "", ""],
            ["⚠️ ALERTAS DE CUMPLIMIENTO", "", "", ""],
            ["Facturas sin comprobante de retención", alertas["count_sin_comprobante"],
             ", ".join(alertas["facturas_sin_comprobante_retencion"]) or "Ninguna", ""],
            ["Facturas a crédito sin fecha de cobro", alertas["count_credito_pendiente"],
             ", ".join(alertas["facturas_credito_sin_fecha_cobro"]) or "Ninguna", ""],
            ["Comprobantes de retención pendientes", alertas["count_comprobantes_pendientes"], "", ""],
        ]

        # Limpiar y reescribir el tablero
        hoja.clear()
        hoja.update("A1", filas, value_input_option="USER_ENTERED")
        app_logger.info(f"[SENIAT] Tablero de Pre-Cierre {periodo} actualizado en Sheets.")

    # ─── Dispatcher de Tareas ────────────────────────────────────────────────

    def execute(self, task_type: str, payload: Dict[str, Any]) -> AgentResponse:
        app_logger.info(f"[SENIAT] Ejecutando tarea: {task_type}")

        if task_type == "registrar_factura_venta":
            return self.registrar_factura_venta(payload)
        elif task_type == "registrar_retencion_iva":
            return self.registrar_retencion_iva(payload)
        elif task_type == "registrar_compra_proveedor":
            return self.registrar_compra_proveedor(payload)
        elif task_type == "calcular_pre_cierre":
            year = payload.get("year")
            month = payload.get("month")
            return self.calcular_preCierre_mensual(year=year, month=month)
        else:
            return AgentResponse(
                success=False,
                message=f"Tarea '{task_type}' no reconocida por el Agente Fiscal SENIAT.",
            )
