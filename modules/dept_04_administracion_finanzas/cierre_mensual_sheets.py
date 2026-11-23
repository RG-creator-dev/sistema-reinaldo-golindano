"""
=============================================================================
SISTEMA DE GESTIÓN DE INVERSIONES REINALDO GOLINDANO
Módulo: cierre_mensual_sheets.py
Descripción: Automatización del cierre mensual fiscal. Se ejecuta el día 1
             de cada mes para consolidar datos y preparar el paquete para
             el contador, según SNAT/2026/00093.
=============================================================================
"""

import os
import json
import datetime
from typing import Dict, Any, Optional
from datetime import timezone, timedelta
from core.logger import app_logger

VENEZUELA_TZ = timezone(timedelta(hours=-4))


def get_venezuela_now() -> datetime.datetime:
    return datetime.datetime.now(VENEZUELA_TZ)


def debe_ejecutar_cierre_mensual() -> bool:
    """
    Retorna True si hoy es día 1 del mes en Venezuela.
    Se usa para disparar el cierre automático desde el scheduler/cron.
    """
    return get_venezuela_now().day == 1


def ejecutar_cierre_mensual_automatico(spreadsheet_name: str = None) -> Dict[str, Any]:
    """
    Función principal de cierre mensual. Se llama desde el scheduler el día 1.
    1. Calcula el mes anterior.
    2. Llama al SeniatFiscalAgent para consolidar el pre-cierre.
    3. Registra el resultado en el log de cierres.
    4. Retorna el resumen para notificación por Telegram.
    """
    from modules.dept_04_administracion_finanzas.seniat_fiscal_agent import SeniatFiscalAgent

    now_vz = get_venezuela_now()
    # Mes a cerrar = mes anterior
    if now_vz.month == 1:
        mes_cierre = 12
        anio_cierre = now_vz.year - 1
    else:
        mes_cierre = now_vz.month - 1
        anio_cierre = now_vz.year

    app_logger.info(
        f"[CIERRE MENSUAL] Iniciando cierre fiscal automático para {anio_cierre}-{mes_cierre:02d}..."
    )

    agente = SeniatFiscalAgent()
    resultado = agente.calcular_preCierre_mensual(year=anio_cierre, month=mes_cierre)

    # Registrar en log de cierres
    _registrar_cierre_en_log(anio_cierre, mes_cierre, resultado.data if resultado.success else {})

    return {
        "periodo_cerrado": f"{anio_cierre}-{mes_cierre:02d}",
        "fecha_ejecucion": now_vz.strftime("%Y-%m-%d %H:%M:%S"),
        "exito": resultado.success,
        "mensaje": resultado.message,
        "resumen": resultado.data,
    }


def _registrar_cierre_en_log(year: int, month: int, resumen: Dict[str, Any]) -> None:
    """Guarda un registro del cierre en el sistema de archivos local."""
    from config import SystemConfig

    log_dir = os.path.join(
        getattr(SystemConfig, "DATA_DIR", "data"),
        "monthly_reports",
        f"{year}-{month:02d}",
    )
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, "cierre_seniat_fiscal.json")

    registro = {
        "sistema": "Inversiones Reinaldo Golindano",
        "normativa": "SNAT/2026/00093",
        "periodo": f"{year}-{month:02d}",
        "fecha_cierre": get_venezuela_now().strftime("%Y-%m-%d %H:%M:%S"),
        "resumen_fiscal": resumen,
    }
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(registro, f, indent=2, ensure_ascii=False)
    app_logger.info(f"[CIERRE MENSUAL] Log guardado en: {log_path}")


def formatear_reporte_telegram(resultado_cierre: Dict[str, Any]) -> str:
    """
    Formatea el resultado del cierre mensual para enviar por Telegram al administrador.
    """
    periodo = resultado_cierre.get("periodo_cerrado", "N/A")
    fecha = resultado_cierre.get("fecha_ejecucion", "")
    resumen = resultado_cierre.get("resumen", {})

    if not resumen:
        return f"⚠️ Cierre {periodo}: Sin datos disponibles."

    pos_iva = resumen.get("posicion_iva", {})
    flujo = resumen.get("flujo_caja", {})
    alertas = resumen.get("alertas", {})

    estado_iva = pos_iva.get("estado", "N/A")
    emoji_iva = "🟢" if "EXCEDENTE" in estado_iva else "🔴"

    msg = (
        f"📊 *CIERRE MENSUAL FISCAL — {periodo}*\n"
        f"_Generado: {fecha}_\n\n"
        f"*POSICIÓN DE IVA:*\n"
        f"  Débito Fiscal: Bs {pos_iva.get('total_debito_fiscal_bs', 0):,.2f}\n"
        f"  Crédito Fiscal: Bs {pos_iva.get('total_credito_fiscal_bs', 0):,.2f}\n"
        f"  Retenciones: Bs {pos_iva.get('total_retenciones_iva_bs', 0):,.2f}\n"
        f"  {emoji_iva} *{estado_iva}:* Bs {max(pos_iva.get('cuota_tributaria_neta_bs', 0), pos_iva.get('excedente_credito_fiscal_bs', 0)):,.2f}\n\n"
        f"*FLUJO DE CAJA:*\n"
        f"  Ventas facturadas: Bs {flujo.get('total_ventas_bs', 0):,.2f}\n"
        f"  Cobrado en banco: Bs {flujo.get('cobrado_en_banco_bs', 0):,.2f}\n"
        f"  Compras / Gastos: Bs {flujo.get('total_compras_bs', 0):,.2f}\n"
        f"  Utilidad Bruta: Bs {flujo.get('utilidad_bruta_contable_bs', 0):,.2f}\n\n"
    )

    if alertas.get("count_sin_comprobante", 0) > 0:
        facs = ", ".join(alertas.get("facturas_sin_comprobante_retencion", []))
        msg += f"⚠️ *{alertas['count_sin_comprobante']} facturas sin comprobante:* {facs}\n"
    if alertas.get("count_credito_pendiente", 0) > 0:
        msg += f"⚠️ *{alertas['count_credito_pendiente']} facturas a crédito sin cobrar*\n"
    if alertas.get("count_sin_comprobante", 0) == 0 and alertas.get("count_credito_pendiente", 0) == 0:
        msg += "✅ Sin alertas de cumplimiento pendientes.\n"

    msg += f"\n_Inversiones Reinaldo Golindano | RIF: V-13508338-7_"
    return msg
