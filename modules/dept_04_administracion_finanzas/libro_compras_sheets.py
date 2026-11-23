"""
=============================================================================
SISTEMA DE GESTIÓN DE INVERSIONES REINALDO GOLINDANO
Módulo: libro_compras_sheets.py
Descripción: Interfaz de acceso y consulta al Libro de Compras en Google Sheets.
             Crédito Fiscal IVA recuperable según SNAT/2026/00093.
=============================================================================
"""

from typing import List, Dict, Any
from core.logger import app_logger


def filtrar_compras_por_periodo(
    hoja,
    year: int,
    month: int,
) -> List[Dict[str, Any]]:
    """
    Filtra y retorna las filas del Libro de Compras para un período específico.
    """
    headers = [
        "fecha", "proveedor", "rif_proveedor", "n_factura_proveedor",
        "n_control_proveedor", "base_imponible_bs", "iva_credito_16pct_bs",
        "total_pagado_bs", "total_pagado_usd", "tasa_bcv_dia",
        "tipo_compra", "deducible_islr", "observaciones",
    ]
    periodo_str = f"{year}-{month:02d}"
    all_rows = hoja.get_all_values()
    resultado = []

    for row in all_rows[1:]:
        if not row:
            continue
        fecha_str = str(row[0])[:7] if row else ""
        if fecha_str != periodo_str:
            continue
        padded = row + [""] * (len(headers) - len(row))
        resultado.append(dict(zip(headers, padded)))

    return resultado


def calcular_totales_compras(filas: List[Dict[str, Any]]) -> Dict[str, float]:
    """
    Calcula los totales del Libro de Compras: crédito fiscal total y compras por tipo.
    """
    total_base_bs = 0.0
    total_iva_credito_bs = 0.0
    total_pagado_bs = 0.0
    total_mercancias_bs = 0.0
    total_gastos_bs = 0.0

    for f in filas:
        try:
            base = float(str(f.get("base_imponible_bs", 0)).replace(",", "") or 0)
            credito = float(str(f.get("iva_credito_16pct_bs", 0)).replace(",", "") or 0)
            pagado = float(str(f.get("total_pagado_bs", 0)).replace(",", "") or 0)
            tipo = str(f.get("tipo_compra", "")).strip()

            total_base_bs += base
            total_iva_credito_bs += credito
            total_pagado_bs += pagado

            if "mercancía" in tipo.lower() or "mercancia" in tipo.lower():
                total_mercancias_bs += pagado
            else:
                total_gastos_bs += pagado
        except (ValueError, TypeError):
            continue

    return {
        "total_base_imponible_bs": round(total_base_bs, 2),
        "total_iva_credito_bs": round(total_iva_credito_bs, 2),
        "total_pagado_bs": round(total_pagado_bs, 2),
        "total_mercancias_bs": round(total_mercancias_bs, 2),
        "total_gastos_operativos_bs": round(total_gastos_bs, 2),
        "count_compras": len(filas),
    }


def calcular_credito_fiscal_por_tipo(filas: List[Dict[str, Any]]) -> Dict[str, float]:
    """
    Separa el crédito fiscal IVA por tipo de compra:
    - Mercancía para reventa (100% recuperable)
    - Gasto operativo (recuperable según proporcionalidad)
    """
    credito_mercancias = 0.0
    credito_gastos = 0.0

    for f in filas:
        try:
            credito = float(str(f.get("iva_credito_16pct_bs", 0)).replace(",", "") or 0)
            tipo = str(f.get("tipo_compra", "")).strip().lower()
            if "mercancía" in tipo or "mercancia" in tipo:
                credito_mercancias += credito
            else:
                credito_gastos += credito
        except (ValueError, TypeError):
            continue

    return {
        "credito_fiscal_mercancias_bs": round(credito_mercancias, 2),
        "credito_fiscal_gastos_operativos_bs": round(credito_gastos, 2),
        "credito_fiscal_total_bs": round(credito_mercancias + credito_gastos, 2),
    }
