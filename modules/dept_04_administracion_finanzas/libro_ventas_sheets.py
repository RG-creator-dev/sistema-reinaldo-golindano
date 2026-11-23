"""
=============================================================================
SISTEMA DE GESTIÓN DE INVERSIONES REINALDO GOLINDANO
Módulo: libro_ventas_sheets.py
Descripción: Interfaz de acceso y consulta al Libro de Ventas en Google Sheets.
             Proporciona helpers para consultas, filtros y exportaciones
             del Libro de Ventas bimoneda (SNAT/2026/00093).
=============================================================================
"""

from typing import List, Dict, Any, Optional
from core.logger import app_logger


def filtrar_ventas_por_periodo(
    hoja,
    year: int,
    month: int,
) -> List[Dict[str, Any]]:
    """
    Filtra y retorna las filas del Libro de Ventas para un período específico.
    Retorna una lista de dicts con los campos de cada factura.
    """
    headers = [
        "fecha_emision", "n_factura", "n_control", "cliente", "rif_cliente",
        "monto_total_usd", "tasa_bcv_dia", "total_bs", "base_imponible_bs",
        "iva_debito_16pct_bs", "es_agente_retencion", "estado_pago",
        "fecha_cobro", "id_retencion_vinculada", "observaciones",
    ]
    periodo_str = f"{year}-{month:02d}"
    all_rows = hoja.get_all_values()
    resultado = []

    for row in all_rows[1:]:  # saltar encabezado
        if not row:
            continue
        fecha_str = str(row[0])[:7] if row else ""
        if fecha_str != periodo_str:
            continue
        padded = row + [""] * (len(headers) - len(row))
        resultado.append(dict(zip(headers, padded)))

    return resultado


def calcular_totales_ventas(filas: List[Dict[str, Any]]) -> Dict[str, float]:
    """
    Calcula los totales acumulados de las filas del Libro de Ventas.
    """
    total_usd = 0.0
    total_bs = 0.0
    base_imponible_bs = 0.0
    iva_debito_bs = 0.0

    for f in filas:
        try:
            total_usd += float(str(f.get("monto_total_usd", 0)).replace(",", "") or 0)
            total_bs += float(str(f.get("total_bs", 0)).replace(",", "") or 0)
            base_imponible_bs += float(str(f.get("base_imponible_bs", 0)).replace(",", "") or 0)
            iva_debito_bs += float(str(f.get("iva_debito_16pct_bs", 0)).replace(",", "") or 0)
        except (ValueError, TypeError):
            continue

    return {
        "total_monto_usd": round(total_usd, 2),
        "total_bs": round(total_bs, 2),
        "total_base_imponible_bs": round(base_imponible_bs, 2),
        "total_iva_debito_bs": round(iva_debito_bs, 2),
        "count_facturas": len(filas),
    }


def detectar_facturas_sin_comprobante(filas: List[Dict[str, Any]]) -> List[str]:
    """
    Retorna lista de N° de Factura que son de agentes de retención
    pero no tienen un comprobante de retención vinculado.
    """
    pendientes = []
    for f in filas:
        es_ar = str(f.get("es_agente_retencion", "")).strip().lower() in ("sí", "si", "yes", "true")
        id_ret = str(f.get("id_retencion_vinculada", "")).strip()
        if es_ar and not id_ret:
            pendientes.append(f.get("n_factura", "N/A"))
    return pendientes


def generar_numero_factura(hoja, year: int) -> str:
    """
    Genera el próximo número de factura correlativo en formato FAC-YYYY-NNNN.
    Lee el último número de la columna B y suma 1.
    """
    all_values = hoja.col_values(2)  # Columna B: N_Factura
    max_num = 0
    prefijo = f"FAC-{year}-"

    for v in all_values[1:]:  # saltar encabezado
        s = str(v).strip()
        if s.startswith(prefijo):
            try:
                num = int(s.replace(prefijo, ""))
                if num > max_num:
                    max_num = num
            except ValueError:
                pass

    siguiente = max_num + 1
    return f"{prefijo}{siguiente:04d}"
