"""
=============================================================================
SISTEMA DE GESTIÓN DE INVERSIONES REINALDO GOLINDANO
Departamento: ADMINISTRACIÓN Y FINANZAS
Módulo: scans_preview_view.py
Descripción: Vista gráfica CustomTkinter para la inspección, previsualización OCR
             con Gemini Vision, edición interactiva y confirmación definitiva de
             documentos escaneados (Facturas de Venta, Retenciones IVA y Comprobantes).
             Permite seleccionar o ajustar los Caminos 1 al 4 antes de asentar
             en Libro Mayor, CxC, Retenciones y 'Lista de Clientes' en Google Sheets.
=============================================================================
"""

import os
import re
import shutil
import threading
from datetime import datetime
from tkinter import ttk, messagebox, filedialog
from typing import Dict, Any, List, Optional
from PIL import Image

import customtkinter as ctk

from config import SystemConfig
from core.logger import app_logger
from ui.theme import Theme
from modules.dept_04_administracion_finanzas.document_scanner_engine import (
    DocumentScannerEngine,
    normalizar_rif,
    DOC_TYPE_FACTURA_VENTA,
    DOC_TYPE_RETENCION_IVA,
    DOC_TYPE_COMPROBANTE_PAGO,
    DOC_TYPE_DESCONOCIDO
)
from modules.dept_04_administracion_finanzas.accounting_agent import AccountingAgent
from modules.dept_04_administracion_finanzas.payment_gateways import BCVExchangeRateProvider


class ScansPreviewView(ctk.CTkFrame):
    """
    Vista de Previsualización y Confirmación Interactiva de Documentos Escaneados.
    Garantiza que ningún dato sea asentado en libros contables ni en Google Sheets
    sin la revisión y confirmación explícita del usuario.
    """

    def __init__(
        self,
        master,
        agent: Optional[AccountingAgent] = None,
        scanner_engine: Optional[DocumentScannerEngine] = None,
        on_back_callback=None
    ):
        super().__init__(master, fg_color=Theme.BG_DARK)
        self.agent = agent or AccountingAgent()
        self.scanner_engine = scanner_engine or DocumentScannerEngine()
        self.on_back_callback = on_back_callback

        # Caché de análisis en memoria para evitar reconsultar Gemini innecesariamente
        self._analysis_cache: Dict[str, Dict[str, Any]] = {}
        self._pending_files: List[Dict[str, Any]] = []
        self._selected_file_path: Optional[str] = None
        self._current_ctk_image: Optional[ctk.CTkImage] = None
        self._updating_currency: bool = False

        # Variables de control
        self.var_tipo_doc = ctk.StringVar(value=DOC_TYPE_FACTURA_VENTA)
        self.var_camino_seleccionado = ctk.IntVar(value=3)
        self.var_es_agente_ret = ctk.BooleanVar(value=False)
        self.var_pct_retencion = ctk.StringVar(value="75%")
        self.var_categoria_cliente = ctk.StringVar(value="Empresarial")
        self.var_metodo_pago = ctk.StringVar(value="Transferencia / Pago Móvil")

        self._init_ui()
        self._refrescar_lista_pendientes()

    # ─── Construcción de Interfaz Gráfica ─────────────────────────────────────

    def _init_ui(self):
        # 1. Cabecera Corporativa
        header_frame = ctk.CTkFrame(self, fg_color=Theme.CARD_BG, corner_radius=10)
        header_frame.pack(fill="x", padx=15, pady=(15, 8))

        title_box = ctk.CTkFrame(header_frame, fg_color="transparent")
        title_box.pack(side="left", padx=15, pady=10)

        ctk.CTkLabel(
            title_box,
            text="📥 BANDEJA DE DOCUMENTOS ESCANEADOS (OCR & FACTURACIÓN)",
            font=Theme.FONT_TITLE,
            text_color=Theme.TEXT_MAIN
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_box,
            text="Revisión interactiva, clasificación y confirmación segura de documentos administrativos antes de asentar",
            font=Theme.FONT_SMALL,
            text_color=Theme.TEXT_MUTED
        ).pack(anchor="w")

        # Botones de Acción en Cabecera
        header_actions = ctk.CTkFrame(header_frame, fg_color="transparent")
        header_actions.pack(side="right", padx=15, pady=10)

        ctk.CTkButton(
            header_actions,
            text="📁 Importar Documento",
            width=150,
            height=32,
            font=Theme.FONT_BODY_BOLD,
            fg_color=Theme.PRIMARY,
            hover_color=Theme.PRIMARY_HOVER,
            command=self._importar_archivo_manual
        ).pack(side="left", padx=5)

        ctk.CTkButton(
            header_actions,
            text="🔄 Refrescar",
            width=100,
            height=32,
            font=Theme.FONT_BODY_BOLD,
            fg_color=Theme.CARD_BORDER,
            hover_color=Theme.CARD_BG,
            command=self._refrescar_lista_pendientes
        ).pack(side="left", padx=5)

        if self.on_back_callback:
            ctk.CTkButton(
                header_actions,
                text="⬅️ Volver",
                width=90,
                height=32,
                font=Theme.FONT_BODY_BOLD,
                fg_color=Theme.CARD_BORDER,
                hover_color=Theme.DANGER,
                command=self.on_back_callback
            ).pack(side="left", padx=5)

        # 2. Contenedor Principal (Panel Izquierdo + Panel Derecho)
        main_content = ctk.CTkFrame(self, fg_color="transparent")
        main_content.pack(fill="both", expand=True, padx=15, pady=(0, 15))

        # ─── Panel Izquierdo: Lista de Archivos y Previsualizador de Imagen ────
        left_panel = ctk.CTkFrame(main_content, fg_color=Theme.CARD_BG, width=350, corner_radius=10)
        left_panel.pack(side="left", fill="y", padx=(0, 10))
        left_panel.pack_propagate(False)

        # Cabecera de Lista
        list_header = ctk.CTkFrame(left_panel, fg_color="transparent")
        list_header.pack(fill="x", padx=12, pady=(12, 6))

        self.label_total_pendientes = ctk.CTkLabel(
            list_header,
            text="📂 Bandeja de Pendientes (0)",
            font=Theme.FONT_SUBTITLE,
            text_color=Theme.TEXT_MAIN
        )
        self.label_total_pendientes.pack(side="left")

        # Scrollable Frame para la lista de archivos
        self.scroll_files = ctk.CTkScrollableFrame(left_panel, fg_color=Theme.BG_DARK, height=220)
        self.scroll_files.pack(fill="x", padx=10, pady=(0, 10))

        # Sub-panel de Previsualización Visual (Thumbnail)
        preview_header = ctk.CTkFrame(left_panel, fg_color="transparent")
        preview_header.pack(fill="x", padx=12, pady=(6, 4))

        ctk.CTkLabel(
            preview_header,
            text="🖼️ Vista Previa del Documento",
            font=Theme.FONT_BODY_BOLD,
            text_color=Theme.TEXT_MUTED
        ).pack(side="left")

        btn_ver_grande = ctk.CTkButton(
            preview_header,
            text="🔍 Abrir en Visor",
            width=110,
            height=24,
            font=Theme.FONT_SMALL,
            fg_color=Theme.CARD_BORDER,
            hover_color=Theme.PRIMARY,
            command=self._abrir_archivo_externo
        )
        btn_ver_grande.pack(side="right")

        self.preview_container = ctk.CTkFrame(left_panel, fg_color=Theme.BG_DARK, corner_radius=8)
        self.preview_container.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        self.label_preview_img = ctk.CTkLabel(
            self.preview_container,
            text="Seleccione un documento para visualizarlo",
            font=Theme.FONT_BODY,
            text_color=Theme.TEXT_MUTED
        )
        self.label_preview_img.pack(fill="both", expand=True, padx=8, pady=8)

        # ─── Panel Derecho: Ficha de Inspección, Edición y Confirmación ───────
        right_panel = ctk.CTkFrame(main_content, fg_color=Theme.CARD_BG, corner_radius=10)
        right_panel.pack(side="right", fill="both", expand=True)

        self.scroll_form = ctk.CTkScrollableFrame(
            right_panel,
            fg_color="transparent",
            scrollbar_button_color=Theme.CARD_BORDER,
            scrollbar_button_hover_color=Theme.PRIMARY
        )
        self.scroll_form.pack(fill="both", expand=True, padx=10, pady=10)

        self._build_form_content(self.scroll_form)
        self._bind_smooth_scroll(self.scroll_form)
        self._bind_smooth_scroll(self.scroll_files)

    def _build_form_content(self, container):
        """Construye las secciones del formulario editable de confirmación."""
        # SECCIÓN 1: Clasificación y Diagnóstico IA
        sec1 = ctk.CTkFrame(container, fg_color=Theme.BG_DARK, corner_radius=8)
        sec1.pack(fill="x", pady=(0, 10), padx=5)

        sec1_title = ctk.CTkFrame(sec1, fg_color="transparent")
        sec1_title.pack(fill="x", padx=12, pady=(10, 4))

        ctk.CTkLabel(
            sec1_title,
            text="1. TIPO DE DOCUMENTO DETECTADO POR IA",
            font=Theme.FONT_SUBTITLE,
            text_color=Theme.TEXT_MAIN
        ).pack(side="left")

        self.label_confianza_ia = ctk.CTkLabel(
            sec1_title,
            text="Confianza: --",
            font=Theme.FONT_SMALL,
            text_color=Theme.TEXT_MUTED
        )
        self.label_confianza_ia.pack(side="right")

        # Selector de Tipo de Documento
        tipo_box = ctk.CTkFrame(sec1, fg_color="transparent")
        tipo_box.pack(fill="x", padx=12, pady=(0, 10))

        self.seg_tipo_doc = ctk.CTkSegmentedButton(
            tipo_box,
            values=[DOC_TYPE_FACTURA_VENTA, DOC_TYPE_RETENCION_IVA, DOC_TYPE_COMPROBANTE_PAGO, DOC_TYPE_DESCONOCIDO],
            variable=self.var_tipo_doc,
            selected_color=Theme.PRIMARY,
            selected_hover_color=Theme.PRIMARY_HOVER,
            command=self._on_tipo_doc_changed
        )
        self.seg_tipo_doc.pack(fill="x")

        self.label_observaciones_ia = ctk.CTkLabel(
            sec1,
            text="Ningún documento seleccionado. Seleccione un archivo de la bandeja izquierda.",
            font=Theme.FONT_SMALL,
            text_color=Theme.TEXT_MUTED,
            justify="left",
            wraplength=650
        )
        self.label_observaciones_ia.pack(fill="x", padx=12, pady=(0, 10), anchor="w")

        # SECCIÓN 2: Selector del Camino Administrativo (1 al 4)
        sec2 = ctk.CTkFrame(container, fg_color=Theme.BG_DARK, corner_radius=8)
        sec2.pack(fill="x", pady=(0, 10), padx=5)

        ctk.CTkLabel(
            sec2,
            text="2. CAMINO ADMINISTRATIVO DE PROCESAMIENTO",
            font=Theme.FONT_SUBTITLE,
            text_color=Theme.TEXT_MAIN
        ).pack(anchor="w", padx=12, pady=(10, 4))

        self.label_camino_motivo = ctk.CTkLabel(
            sec2,
            text="Recomendación IA: Seleccione un documento para evaluar.",
            font=Theme.FONT_BODY,
            text_color=Theme.CYAN,
            justify="left",
            wraplength=650
        )
        self.label_camino_motivo.pack(anchor="w", padx=12, pady=(0, 8))

        # Opciones de Camino 1 al 4
        caminos_frame = ctk.CTkFrame(sec2, fg_color="transparent")
        caminos_frame.pack(fill="x", padx=12, pady=(0, 10))

        caminos = [
            (1, "Camino 1: Pago Previo -> Factura posterior (Cruza y no duplica ingreso)"),
            (2, "Camino 2: Factura a Crédito -> Cuenta por Cobrar (CxC) pendiente"),
            (3, "Camino 3: Venta Directa en Caliente (Asienta ingreso neto + retención inmediata)"),
            (4, "Camino 4: Retención Tardía posterior (Vincula comprobante sin duplicar venta)")
        ]

        for val, desc in caminos:
            r = ctk.CTkRadioButton(
                caminos_frame,
                text=desc,
                value=val,
                variable=self.var_camino_seleccionado,
                font=Theme.FONT_BODY,
                text_color=Theme.TEXT_MAIN,
                command=self._on_camino_changed
            )
            r.pack(anchor="w", pady=3)

        # Sub-panel de opciones dinámicas según el camino seleccionado
        self.frame_dynamic_camino = ctk.CTkFrame(sec2, fg_color=Theme.CARD_BG, corner_radius=6)
        self.frame_dynamic_camino.pack(fill="x", padx=12, pady=(0, 10))
        self._build_dynamic_camino_fields()

        # SECCIÓN 3: Datos de la Factura / Documento (Editables)
        sec3 = ctk.CTkFrame(container, fg_color=Theme.BG_DARK, corner_radius=8)
        sec3.pack(fill="x", pady=(0, 10), padx=5)

        ctk.CTkLabel(
            sec3,
            text="3. DATOS FISCALES Y CONTABLES (EDITABLES)",
            font=Theme.FONT_SUBTITLE,
            text_color=Theme.TEXT_MAIN
        ).pack(anchor="w", padx=12, pady=(10, 8))

        grid3 = ctk.CTkFrame(sec3, fg_color="transparent")
        grid3.pack(fill="x", padx=12, pady=(0, 10))

        # Fila 1: N° Factura, N° Control, Fecha Emisión (3 columnas responsivas)
        row_doc = ctk.CTkFrame(grid3, fg_color="transparent")
        row_doc.pack(fill="x", pady=(0, 6))
        row_doc.columnconfigure((0, 1, 2), weight=1, uniform="doc3")

        ctk.CTkLabel(row_doc, text="N° Factura:", font=Theme.FONT_BODY_BOLD, text_color=Theme.TEXT_MUTED).grid(row=0, column=0, sticky="w", padx=4, pady=(0, 2))
        self.entry_n_factura = ctk.CTkEntry(row_doc, font=Theme.FONT_BODY)
        self.entry_n_factura.grid(row=1, column=0, sticky="ew", padx=4)

        ctk.CTkLabel(row_doc, text="N° Control:", font=Theme.FONT_BODY_BOLD, text_color=Theme.TEXT_MUTED).grid(row=0, column=1, sticky="w", padx=4, pady=(0, 2))
        self.entry_n_control = ctk.CTkEntry(row_doc, font=Theme.FONT_BODY)
        self.entry_n_control.grid(row=1, column=1, sticky="ew", padx=4)

        ctk.CTkLabel(row_doc, text="Fecha Emisión:", font=Theme.FONT_BODY_BOLD, text_color=Theme.TEXT_MUTED).grid(row=0, column=2, sticky="w", padx=4, pady=(0, 2))
        self.entry_fecha_emision = ctk.CTkEntry(row_doc, font=Theme.FONT_BODY)
        self.entry_fecha_emision.grid(row=1, column=2, sticky="ew", padx=4)

        # Fila 2: Cliente / Razón Social y RIF (Normalizado) (2 columnas responsivas)
        row_cli = ctk.CTkFrame(grid3, fg_color="transparent")
        row_cli.pack(fill="x", pady=(0, 6))
        row_cli.columnconfigure(0, weight=2)
        row_cli.columnconfigure(1, weight=1)

        ctk.CTkLabel(row_cli, text="Cliente / Razón Social:", font=Theme.FONT_BODY_BOLD, text_color=Theme.TEXT_MUTED).grid(row=0, column=0, sticky="w", padx=4, pady=(0, 2))
        self.entry_cliente = ctk.CTkEntry(row_cli, font=Theme.FONT_BODY)
        self.entry_cliente.grid(row=1, column=0, sticky="ew", padx=4)

        ctk.CTkLabel(row_cli, text="RIF (Normalizado):", font=Theme.FONT_BODY_BOLD, text_color=Theme.TEXT_MUTED).grid(row=0, column=1, sticky="w", padx=4, pady=(0, 2))
        self.entry_rif = ctk.CTkEntry(row_cli, font=Theme.FONT_BODY)
        self.entry_rif.grid(row=1, column=1, sticky="ew", padx=4)
        self.entry_rif.bind("<FocusOut>", self._on_rif_focus_out)

        # Fila 3: Total USD ($), Tasa BCV (Bs) y Total Bs (Bs) (3 columnas responsivas, bidireccional)
        row_tot = ctk.CTkFrame(grid3, fg_color="transparent")
        row_tot.pack(fill="x", pady=(0, 2))
        row_tot.columnconfigure((0, 1, 2), weight=1, uniform="tot3")

        ctk.CTkLabel(row_tot, text="Total USD ($):", font=Theme.FONT_BODY_BOLD, text_color=Theme.TEXT_MUTED).grid(row=0, column=0, sticky="w", padx=4, pady=(0, 2))
        self.entry_monto_usd = ctk.CTkEntry(row_tot, font=Theme.FONT_BODY)
        self.entry_monto_usd.grid(row=1, column=0, sticky="ew", padx=4)
        self.entry_monto_usd.bind("<KeyRelease>", self._recalcular_totales_bs)

        ctk.CTkLabel(row_tot, text="Tasa BCV (Bs):", font=Theme.FONT_BODY_BOLD, text_color=Theme.TEXT_MUTED).grid(row=0, column=1, sticky="w", padx=4, pady=(0, 2))
        self.entry_tasa_bcv = ctk.CTkEntry(row_tot, font=Theme.FONT_BODY)
        self.entry_tasa_bcv.grid(row=1, column=1, sticky="ew", padx=4)
        self.entry_tasa_bcv.bind("<KeyRelease>", self._recalcular_totales_bs)

        ctk.CTkLabel(row_tot, text="Total Bs (Bs):", font=Theme.FONT_BODY_BOLD, text_color=Theme.TEXT_MUTED).grid(row=0, column=2, sticky="w", padx=4, pady=(0, 2))
        self.entry_total_bs = ctk.CTkEntry(row_tot, font=Theme.FONT_BODY, state="normal")
        self.entry_total_bs.grid(row=1, column=2, sticky="ew", padx=4)
        self.entry_total_bs.bind("<KeyRelease>", self._recalcular_usd_desde_bs)

        # Fila 4: Switch Agente Retención y Retenciones
        ret_box = ctk.CTkFrame(sec3, fg_color="transparent")
        ret_box.pack(fill="x", padx=12, pady=(4, 10))

        self.switch_retencion = ctk.CTkSwitch(
            ret_box,
            text="Cliente es Agente de Retención (Contribuyente Especial)",
            variable=self.var_es_agente_ret,
            font=Theme.FONT_BODY_BOLD,
            progress_color=Theme.PRIMARY,
            command=self._toggle_campos_retencion
        )
        self.switch_retencion.pack(anchor="w", pady=(0, 6))

        self.ret_fields_frame = ctk.CTkFrame(ret_box, fg_color=Theme.CARD_BG, corner_radius=6)
        self.ret_fields_frame.pack(fill="x", pady=(0, 4))
        self.ret_fields_frame.columnconfigure((0, 1, 2), weight=1, uniform="ret3")

        ctk.CTkLabel(self.ret_fields_frame, text="% Retención:", font=Theme.FONT_SMALL, text_color=Theme.TEXT_MUTED).grid(row=0, column=0, padx=8, pady=(6, 2), sticky="w")
        self.opt_pct_ret = ctk.CTkOptionMenu(
            self.ret_fields_frame,
            values=["75%", "100%"],
            variable=self.var_pct_retencion,
            font=Theme.FONT_SMALL,
            command=lambda _v=None: self._recalcular_totales_bs()
        )
        self.opt_pct_ret.grid(row=1, column=0, padx=8, pady=(0, 8), sticky="ew")

        ctk.CTkLabel(self.ret_fields_frame, text="N° Comprobante:", font=Theme.FONT_SMALL, text_color=Theme.TEXT_MUTED).grid(row=0, column=1, padx=8, pady=(6, 2), sticky="w")
        self.entry_n_comprobante = ctk.CTkEntry(self.ret_fields_frame, font=Theme.FONT_SMALL)
        self.entry_n_comprobante.grid(row=1, column=1, padx=8, pady=(0, 8), sticky="ew")

        ctk.CTkLabel(self.ret_fields_frame, text="IVA Retenido Bs:", font=Theme.FONT_SMALL, text_color=Theme.TEXT_MUTED).grid(row=0, column=2, padx=8, pady=(6, 2), sticky="w")
        self.entry_monto_ret_bs = ctk.CTkEntry(self.ret_fields_frame, font=Theme.FONT_SMALL)
        self.entry_monto_ret_bs.grid(row=1, column=2, padx=8, pady=(0, 8), sticky="ew")

        # SECCIÓN 4: Datos para Sincronización en 'Lista de Clientes' (8 columnas oficiales)
        sec4 = ctk.CTkFrame(container, fg_color=Theme.BG_DARK, corner_radius=8)
        sec4.pack(fill="x", pady=(0, 10), padx=5)

        ctk.CTkLabel(
            sec4,
            text="4. INFORMACIÓN PARA 'LISTA DE CLIENTES' (GOOGLE SHEETS)",
            font=Theme.FONT_SUBTITLE,
            text_color=Theme.TEXT_MAIN
        ).pack(anchor="w", padx=12, pady=(10, 4))

        ctk.CTkLabel(
            sec4,
            text="🛡️ Protección estricta: Si el cliente ya existe, se preservan intactos Contacto y Teléfono sin sobreescribir.",
            font=Theme.FONT_SMALL,
            text_color=Theme.SUCCESS,
            wraplength=580,
            justify="left"
        ).pack(anchor="w", padx=12, pady=(0, 8))

        grid4 = ctk.CTkFrame(sec4, fg_color="transparent")
        grid4.pack(fill="x", padx=12, pady=(0, 10))
        grid4.columnconfigure((0, 1, 2), weight=1, uniform="cli3")

        ctk.CTkLabel(grid4, text="Contacto:", font=Theme.FONT_BODY_BOLD, text_color=Theme.TEXT_MUTED).grid(row=0, column=0, sticky="w", padx=4, pady=(0, 2))
        self.entry_contacto = ctk.CTkEntry(grid4, font=Theme.FONT_BODY)
        self.entry_contacto.grid(row=1, column=0, sticky="ew", padx=4, pady=(0, 6))

        ctk.CTkLabel(grid4, text="Teléfono:", font=Theme.FONT_BODY_BOLD, text_color=Theme.TEXT_MUTED).grid(row=0, column=1, sticky="w", padx=4, pady=(0, 2))
        self.entry_telefono = ctk.CTkEntry(grid4, font=Theme.FONT_BODY)
        self.entry_telefono.grid(row=1, column=1, sticky="ew", padx=4, pady=(0, 6))

        ctk.CTkLabel(grid4, text="Categoría:", font=Theme.FONT_BODY_BOLD, text_color=Theme.TEXT_MUTED).grid(row=0, column=2, sticky="w", padx=4, pady=(0, 2))
        self.opt_categoria = ctk.CTkOptionMenu(
            grid4,
            values=["Empresarial", "Industrial", "Particular", "Taller"],
            variable=self.var_categoria_cliente,
            font=Theme.FONT_BODY
        )
        self.opt_categoria.grid(row=1, column=2, sticky="ew", padx=4, pady=(0, 6))

        ctk.CTkLabel(grid4, text="Dirección:", font=Theme.FONT_BODY_BOLD, text_color=Theme.TEXT_MUTED).grid(row=2, column=0, columnspan=3, sticky="w", padx=4, pady=(0, 2))
        self.entry_direccion = ctk.CTkEntry(grid4, font=Theme.FONT_BODY)
        self.entry_direccion.grid(row=3, column=0, columnspan=3, sticky="ew", padx=4, pady=(0, 4))

        # SECCIÓN 5: Observaciones y Barra de Confirmación
        sec5 = ctk.CTkFrame(container, fg_color=Theme.BG_DARK, corner_radius=8)
        sec5.pack(fill="x", pady=(0, 15), padx=5)

        ctk.CTkLabel(
            sec5,
            text="Observaciones Generales:",
            font=Theme.FONT_BODY_BOLD,
            text_color=Theme.TEXT_MUTED
        ).pack(anchor="w", padx=12, pady=(10, 4))

        self.entry_observaciones = ctk.CTkEntry(sec5, font=Theme.FONT_BODY)
        self.entry_observaciones.pack(fill="x", padx=12, pady=(0, 12))

        # Barra de Botones de Confirmación y Descarte
        btn_bar = ctk.CTkFrame(sec5, fg_color="transparent")
        btn_bar.pack(fill="x", padx=12, pady=(0, 12))

        self.btn_confirmar = ctk.CTkButton(
            btn_bar,
            text="✅ Confirmar y Asentar Operación",
            height=42,
            font=Theme.FONT_TITLE,
            fg_color=Theme.SUCCESS,
            hover_color=Theme.SUCCESS_HOVER,
            command=self._confirmar_y_asentar
        )
        self.btn_confirmar.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self.btn_reanalizar = ctk.CTkButton(
            btn_bar,
            text="🔄 Reanalizar con IA",
            width=160,
            height=42,
            font=Theme.FONT_BODY_BOLD,
            fg_color=Theme.PURPLE,
            hover_color=Theme.PURPLE_HOVER,
            command=self._forzar_reanalisis_ia
        )
        self.btn_reanalizar.pack(side="left", padx=4)

        self.btn_descartar = ctk.CTkButton(
            btn_bar,
            text="📦 Descartar / Archivar",
            width=170,
            height=42,
            font=Theme.FONT_BODY_BOLD,
            fg_color=Theme.CARD_BORDER,
            hover_color=Theme.DANGER,
            command=self._descartar_documento
        )
        self.btn_descartar.pack(side="right", padx=(8, 0))

        self.label_status_accion = ctk.CTkLabel(
            sec5,
            text="Listo para procesar.",
            font=Theme.FONT_SMALL,
            text_color=Theme.TEXT_MUTED
        )
        self.label_status_accion.pack(padx=12, pady=(0, 8), anchor="w")

    def _build_dynamic_camino_fields(self):
        """Construye campos complementarios dinámicos según el camino administrativo seleccionado."""
        for w in self.frame_dynamic_camino.winfo_children():
            w.destroy()

        camino = self.var_camino_seleccionado.get()

        if camino == 1:
            # Camino 1: Cruce con ingreso previo
            ctk.CTkLabel(
                self.frame_dynamic_camino,
                text="🔗 Cruce con Libro Mayor: Ingrese ID de transacción previa (TRX-...) o déjelo vacío para cruce automático por Cliente/Monto:",
                font=Theme.FONT_SMALL,
                text_color=Theme.TEXT_MUTED
            ).pack(anchor="w", padx=10, pady=(6, 2))

            box = ctk.CTkFrame(self.frame_dynamic_camino, fg_color="transparent")
            box.pack(fill="x", padx=10, pady=(0, 6))

            self.entry_trx_previa_id = ctk.CTkEntry(box, placeholder_text="Ej: TRX-1732620000000", width=220, font=Theme.FONT_SMALL)
            self.entry_trx_previa_id.pack(side="left", padx=(0, 10))

            btn_sugerir_trx = ctk.CTkButton(
                box,
                text="🔍 Buscar Coincidencias en Caja",
                width=200,
                height=26,
                font=Theme.FONT_SMALL,
                fg_color=Theme.CARD_BORDER,
                hover_color=Theme.PRIMARY,
                command=self._buscar_coincidencias_caja
            )
            btn_sugerir_trx.pack(side="left")

        elif camino == 2:
            # Camino 2: Factura a crédito
            ctk.CTkLabel(
                self.frame_dynamic_camino,
                text="📅 Parámetros de Cuenta por Cobrar (CxC):",
                font=Theme.FONT_SMALL,
                text_color=Theme.TEXT_MUTED
            ).pack(anchor="w", padx=10, pady=(6, 2))

            box = ctk.CTkFrame(self.frame_dynamic_camino, fg_color="transparent")
            box.pack(fill="x", padx=10, pady=(0, 6))

            ctk.CTkLabel(box, text="Fecha Vencimiento (YYYY-MM-DD):", font=Theme.FONT_SMALL, text_color=Theme.TEXT_MUTED).pack(side="left", padx=(0, 6))
            now_str = datetime.now().strftime("%Y-%m-%d")
            self.entry_vencimiento_cxc = ctk.CTkEntry(box, width=130, font=Theme.FONT_SMALL)
            self.entry_vencimiento_cxc.insert(0, now_str)
            self.entry_vencimiento_cxc.pack(side="left")

        elif camino == 3:
            # Camino 3: Venta directa / mostrador
            ctk.CTkLabel(
                self.frame_dynamic_camino,
                text="💵 Parámetros de Liquidación Inmediata de Caja:",
                font=Theme.FONT_SMALL,
                text_color=Theme.TEXT_MUTED
            ).pack(anchor="w", padx=10, pady=(6, 2))

            box = ctk.CTkFrame(self.frame_dynamic_camino, fg_color="transparent")
            box.pack(fill="x", padx=10, pady=(0, 6))

            ctk.CTkLabel(box, text="Método de Pago Recibido:", font=Theme.FONT_SMALL, text_color=Theme.TEXT_MUTED).pack(side="left", padx=(0, 8))
            self.opt_metodo_pago = ctk.CTkOptionMenu(
                box,
                values=["Transferencia / Pago Móvil", "Efectivo USD", "Efectivo Bs", "Binance USDT", "Zelle"],
                variable=self.var_metodo_pago,
                width=200,
                font=Theme.FONT_SMALL
            )
            self.opt_metodo_pago.pack(side="left")

        elif camino == 4:
            # Camino 4: Retención tardía
            ctk.CTkLabel(
                self.frame_dynamic_camino,
                text="📑 Vinculación de Retención Tardía con Factura Emitida:",
                font=Theme.FONT_SMALL,
                text_color=Theme.TEXT_MUTED
            ).pack(anchor="w", padx=10, pady=(6, 2))

            box = ctk.CTkFrame(self.frame_dynamic_camino, fg_color="transparent")
            box.pack(fill="x", padx=10, pady=(0, 6))

            ctk.CTkLabel(box, text="N° Factura Vinculada:", font=Theme.FONT_SMALL, text_color=Theme.TEXT_MUTED).pack(side="left", padx=(0, 6))
            self.entry_factura_vinculada = ctk.CTkEntry(box, width=150, font=Theme.FONT_SMALL)
            self.entry_factura_vinculada.pack(side="left", padx=(0, 10))

            btn_verif_fac = ctk.CTkButton(
                box,
                text="🔍 Verificar en Libro de Ventas",
                width=190,
                height=26,
                font=Theme.FONT_SMALL,
                fg_color=Theme.CARD_BORDER,
                hover_color=Theme.PRIMARY,
                command=self._verificar_factura_en_libro_ventas
            )
            btn_verif_fac.pack(side="left")

    # ─── Lógica de Gestión de Archivos y Lista de Pendientes ──────────────────

    def _refrescar_lista_pendientes(self):
        """Lee la carpeta 01_pendientes y refresca los botones en el panel izquierdo."""
        for w in self.scroll_files.winfo_children():
            w.destroy()

        self._pending_files = self.scanner_engine.list_pending_documents()
        total = len(self._pending_files)
        self.label_total_pendientes.configure(text=f"📂 Bandeja de Pendientes ({total})")

        if total == 0:
            ctk.CTkLabel(
                self.scroll_files,
                text="Bandeja limpia.\nNo hay documentos pendientes.",
                font=Theme.FONT_SMALL,
                text_color=Theme.TEXT_MUTED
            ).pack(pady=20)
            self._limpiar_formulario()
            self._selected_file_path = None
            self.label_preview_img.configure(image=None, text="Sin documentos en 01_pendientes")
            return

        for idx, item in enumerate(self._pending_files):
            fpath = item["path"]
            fname = item["filename"]
            fsize = item.get("size_kb", 0)

            card = ctk.CTkFrame(self.scroll_files, fg_color=Theme.CARD_BG, corner_radius=6)
            card.pack(fill="x", pady=3, padx=2)

            btn = ctk.CTkButton(
                card,
                text=f"📄 {fname}\n({fsize:.1f} KB)",
                font=Theme.FONT_SMALL,
                fg_color="transparent",
                hover_color=Theme.CARD_BORDER,
                text_color=Theme.TEXT_MAIN,
                anchor="w",
                command=lambda p=fpath: self._seleccionar_documento(p)
            )
            btn.pack(fill="x", padx=4, pady=4)

        # Seleccionar automáticamente el primer archivo si ninguno estaba activo
        if self._selected_file_path and os.path.exists(self._selected_file_path):
            self._seleccionar_documento(self._selected_file_path)
        elif self._pending_files:
            self._seleccionar_documento(self._pending_files[0]["path"])

    def _importar_archivo_manual(self):
        """Permite importar un archivo de imagen o PDF desde el explorador a 01_pendientes."""
        file_selected = filedialog.askopenfilename(
            title="Seleccionar Documento Escaneado",
            filetypes=[
                ("Documentos Administrativos", "*.jpg *.jpeg *.png *.webp *.pdf"),
                ("Imágenes", "*.jpg *.jpeg *.png *.webp"),
                ("Archivos PDF", "*.pdf"),
                ("Todos los archivos", "*.*")
            ]
        )
        if not file_selected:
            return

        pend_dir = self.scanner_engine.get_pendientes_dir()
        base_name = os.path.basename(file_selected)
        dest_path = os.path.join(pend_dir, base_name)

        # Evitar sobreescritura accidental agregando timestamp si ya existe
        if os.path.exists(dest_path):
            name, ext = os.path.splitext(base_name)
            base_name = f"{name}_{int(datetime.now().timestamp())}{ext}"
            dest_path = os.path.join(pend_dir, base_name)

        try:
            shutil.copy2(file_selected, dest_path)
            messagebox.showinfo("Documento Importado", f"El archivo fue copiado exitosamente a la bandeja de entrada:\n{base_name}")
            self._refrescar_lista_pendientes()
            self._seleccionar_documento(dest_path)
        except Exception as e:
            messagebox.showerror("Error al Importar", f"No se pudo copiar el archivo:\n{e}")

    # ─── Selección y Análisis de Documento ────────────────────────────────────

    def _seleccionar_documento(self, file_path: str):
        """Carga la vista previa visual e inicia el análisis OCR con IA si aún no se ha analizado."""
        if not file_path or not os.path.exists(file_path):
            return

        self._selected_file_path = file_path
        self._mostrar_preview_imagen(file_path)

        # Si ya está en caché de la sesión, cargar directamente
        if file_path in self._analysis_cache:
            self._cargar_datos_en_formulario(self._analysis_cache[file_path])
        else:
            self._iniciar_analisis_ia_en_segundo_plano(file_path)

    def _mostrar_preview_imagen(self, file_path: str):
        """Escala y muestra la miniatura de la imagen del documento en el panel izquierdo."""
        ext = os.path.splitext(file_path)[1].lower()
        if ext == ".pdf":
            self.label_preview_img.configure(
                image=None,
                text=f"📄 DOCUMENTO PDF\n\n{os.path.basename(file_path)}\n\n(Use 'Abrir en Visor' para inspeccionar páginas)"
            )
            return

        try:
            pil_img = Image.open(file_path)
            max_w, max_h = 340, 280
            w, h = pil_img.size
            ratio = min(max_w / max(w, 1), max_h / max(h, 1))
            new_w = max(1, int(w * ratio))
            new_h = max(1, int(h * ratio))

            resized = pil_img.resize((new_w, new_h), Image.Resampling.LANCZOS)
            ctk_img = ctk.CTkImage(light_image=resized, dark_image=resized, size=(new_w, new_h))
            self._current_ctk_image = ctk_img
            self.label_preview_img.configure(image=ctk_img, text="")
        except Exception as e:
            self.label_preview_img.configure(image=None, text=f"No se pudo renderizar la imagen:\n{e}")

    def _abrir_archivo_externo(self):
        """Abre el archivo original con la aplicación predeterminada del sistema operativo."""
        if self._selected_file_path and os.path.exists(self._selected_file_path):
            try:
                os.startfile(self._selected_file_path)
            except Exception as e:
                messagebox.showerror("Error", f"No se pudo abrir el archivo:\n{e}")
        else:
            messagebox.showwarning("Aviso", "No hay ningún documento seleccionado.")

    def _iniciar_analisis_ia_en_segundo_plano(self, file_path: str):
        """Ejecuta el OCR y clasificación inteligente en segundo plano sin congelar la interfaz."""
        self.label_status_accion.configure(
            text=f"⏳ Analizando '{os.path.basename(file_path)}' con Gemini Vision...",
            text_color=Theme.CYAN
        )
        self.btn_confirmar.configure(state="disabled")
        self.btn_reanalizar.configure(state="disabled")

        def _worker():
            try:
                resultado = self.scanner_engine.analyze_document(file_path)
                self.after(0, self._on_analisis_finalizado, file_path, resultado)
            except Exception as e:
                app_logger.error(f"[ScansPreview] Error en hilo de análisis: {e}")
                self.after(0, self._on_analisis_error, str(e))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_analisis_finalizado(self, file_path: str, resultado: Dict[str, Any]):
        """Callback ejecutado en el hilo principal cuando el análisis termina."""
        self.btn_confirmar.configure(state="normal")
        self.btn_reanalizar.configure(state="normal")

        if not resultado.get("success"):
            err = resultado.get("error", "Error desconocido")
            self.label_status_accion.configure(text=f"❌ Error en análisis: {err}", text_color=Theme.DANGER)
            messagebox.showwarning("Análisis Incompleto", f"No se pudo completar el análisis automático:\n{err}\n\nPuede ingresar los datos manualmente.")
            return

        self._analysis_cache[file_path] = resultado
        self._cargar_datos_en_formulario(resultado)
        self.label_status_accion.configure(text="✅ Análisis completado. Revise y confirme los datos.", text_color=Theme.SUCCESS)

    def _on_analisis_error(self, err_msg: str):
        self.btn_confirmar.configure(state="normal")
        self.btn_reanalizar.configure(state="normal")
        self.label_status_accion.configure(text=f"❌ Error: {err_msg}", text_color=Theme.DANGER)

    def _forzar_reanalisis_ia(self):
        """Limpia el caché del documento seleccionado y vuelve a consultar a la IA."""
        if not self._selected_file_path:
            return
        if self._selected_file_path in self._analysis_cache:
            del self._analysis_cache[self._selected_file_path]
        self._iniciar_analisis_ia_en_segundo_plano(self._selected_file_path)

    # ─── Llenado y Sincronización del Formulario ──────────────────────────────

    def _cargar_datos_en_formulario(self, analisis: Dict[str, Any]):
        """Vuelca los datos extraídos por la IA en los campos del formulario."""
        datos = analisis.get("datos", {})
        tipo_doc = analisis.get("tipo_documento", DOC_TYPE_FACTURA_VENTA)
        camino_sug = analisis.get("camino_sugerido", 3)
        camino_motivo = analisis.get("camino_motivo", "")
        confianza = analisis.get("confianza_extraccion", 0.0)
        obs_ia = analisis.get("observaciones_ia", "")

        # 1. Tipo de documento
        self.var_tipo_doc.set(tipo_doc)
        self.label_confianza_ia.configure(text=f"Confianza: {confianza * 100:.0f}%")
        self.label_observaciones_ia.configure(text=obs_ia or "Extracción exitosa.")

        # 2. Camino recomendado
        self.var_camino_seleccionado.set(camino_sug)
        self.label_camino_motivo.configure(text=f"🎯 Sugerencia IA (Camino {camino_sug}): {camino_motivo}")
        self._build_dynamic_camino_fields()

        # 3. Campos fiscales
        self._set_entry_text(self.entry_n_factura, str(datos.get("n_factura") or ""))
        self._set_entry_text(self.entry_n_control, str(datos.get("n_control") or ""))

        fecha_emision = datos.get("fecha_emision") or datetime.now().strftime("%Y-%m-%d")
        self._set_entry_text(self.entry_fecha_emision, str(fecha_emision)[:10])

        self._set_entry_text(self.entry_cliente, str(datos.get("cliente_nombre") or ""))
        self._set_entry_text(self.entry_rif, normalizar_rif(datos.get("cliente_rif") or ""))

        monto_usd = float(datos.get("monto_total_usd", 0.0))
        tasa_bcv = float(datos.get("tasa_bcv", analisis.get("tasa_bcv_aplicada", SystemConfig.DEFAULT_BCV_RATE)))
        total_bs = float(datos.get("monto_total_bs", round(monto_usd * tasa_bcv, 2)))

        self._set_entry_text(self.entry_monto_usd, f"{monto_usd:.2f}" if monto_usd > 0 else "")
        self._set_entry_text(self.entry_tasa_bcv, f"{tasa_bcv:.2f}")
        self._set_entry_text(self.entry_total_bs, f"{total_bs:.2f}" if total_bs > 0 else "")

        # 4. Retención
        es_ret = bool(datos.get("es_agente_retencion", False))
        self.var_es_agente_ret.set(es_ret)
        pct_ret = str(datos.get("pct_retencion_iva", "75%"))
        self.var_pct_retencion.set(pct_ret if "%" in pct_ret else f"{pct_ret}%")
        self._set_entry_text(self.entry_n_comprobante, str(datos.get("n_comprobante_retencion") or ""))
        monto_ret_bs = float(datos.get("monto_iva_retenido_bs", 0.0))
        self._set_entry_text(self.entry_monto_ret_bs, f"{monto_ret_bs:.2f}" if monto_ret_bs > 0 else "")
        self._toggle_campos_retencion()

        # 5. Lista de Clientes
        self._set_entry_text(self.entry_contacto, str(datos.get("cliente_contacto") or ""))
        self._set_entry_text(self.entry_telefono, str(datos.get("cliente_telefono") or ""))
        self._set_entry_text(self.entry_direccion, str(datos.get("cliente_direccion") or ""))
        cat = str(datos.get("cliente_categoria") or "Empresarial")
        if cat in ["Empresarial", "Industrial", "Particular", "Taller"]:
            self.var_categoria_cliente.set(cat)

        self._set_entry_text(self.entry_observaciones, f"Escaneo procesado desde {os.path.basename(analisis.get('file_path', ''))}")

        # Si Camino 1 vino sugerido con coincidencia previa, rellenarlo
        coincidencias = analisis.get("coincidencias_locales", {})
        if camino_sug == 1 and hasattr(self, "entry_trx_previa_id"):
            trx_sug = coincidencias.get("id_transaccion_sugerida", "")
            if trx_sug:
                self._set_entry_text(self.entry_trx_previa_id, trx_sug)

        # Si Camino 4, setear factura vinculada
        if camino_sug == 4 and hasattr(self, "entry_factura_vinculada"):
            fac_vinc = datos.get("n_factura_vinculada") or datos.get("n_factura", "")
            self._set_entry_text(self.entry_factura_vinculada, fac_vinc)

    def _set_entry_text(self, entry_widget: ctk.CTkEntry, text: str):
        """Helper para actualizar el contenido de un CTkEntry sin conflicto."""
        entry_widget.delete(0, "end")
        if text:
            entry_widget.insert(0, str(text))

    def _limpiar_formulario(self):
        """Limpia todos los campos del formulario."""
        for e in [
            self.entry_n_factura, self.entry_n_control, self.entry_fecha_emision,
            self.entry_cliente, self.entry_rif, self.entry_monto_usd,
            self.entry_tasa_bcv, self.entry_total_bs, self.entry_n_comprobante,
            self.entry_monto_ret_bs, self.entry_contacto, self.entry_telefono,
            self.entry_direccion, self.entry_observaciones
        ]:
            e.delete(0, "end")
        self.var_tipo_doc.set(DOC_TYPE_FACTURA_VENTA)
        self.var_camino_seleccionado.set(3)
        self.var_es_agente_ret.set(False)
        self._toggle_campos_retencion()
        self._build_dynamic_camino_fields()

    def _on_tipo_doc_changed(self, new_val: str):
        """Ajusta automáticamente el camino sugerido si el usuario reclasifica el documento."""
        if new_val == DOC_TYPE_RETENCION_IVA:
            self.var_camino_seleccionado.set(4)
            self.var_es_agente_ret.set(True)
        elif new_val == DOC_TYPE_COMPROBANTE_PAGO:
            self.var_camino_seleccionado.set(1)
        self._build_dynamic_camino_fields()
        self._toggle_campos_retencion()

    def _on_camino_changed(self):
        """Reconstruye los campos dinámicos al cambiar de camino."""
        self._build_dynamic_camino_fields()

    def _toggle_campos_retencion(self):
        """Muestra u oculta los campos de retención según el switch."""
        if self.var_es_agente_ret.get():
            self.ret_fields_frame.pack(fill="x", pady=(0, 4))
        else:
            self.ret_fields_frame.pack_forget()

    def _on_rif_focus_out(self, event=None):
        """Normaliza automáticamente el RIF al perder el foco."""
        actual = self.entry_rif.get().strip()
        if actual:
            norm = normalizar_rif(actual)
            self._set_entry_text(self.entry_rif, norm)

    def _bind_smooth_scroll(self, scroll_frame: ctk.CTkScrollableFrame):
        """Habilita el desplazamiento vertical fluido con la rueda del mouse sobre el panel."""
        def _on_mousewheel(event):
            try:
                canvas = scroll_frame._parent_canvas
                delta = -1 * int(event.delta / 120) if event.delta else 0
                if delta:
                    canvas.yview_scroll(delta, "units")
            except Exception:
                pass

        scroll_frame.bind("<Enter>", lambda _e: scroll_frame.bind_all("<MouseWheel>", _on_mousewheel), add="+")
        scroll_frame.bind("<Leave>", lambda _e: scroll_frame.unbind_all("<MouseWheel>"), add="+")

    def _recalcular_totales_bs(self, event=None):
        """Calcula Total Bs en tiempo real a partir de Monto USD y Tasa BCV (sin bucles)."""
        if self._updating_currency:
            return
        self._updating_currency = True
        try:
            usd_str = self.entry_monto_usd.get().replace(",", ".").strip()
            bcv_str = self.entry_tasa_bcv.get().replace(",", ".").strip()
            if usd_str and bcv_str:
                usd = float(usd_str)
                bcv = float(bcv_str)
                tot_bs = round(usd * bcv, 2)
                self._set_entry_text(self.entry_total_bs, f"{tot_bs:.2f}")

                # Recalcular retención estimada si aplica
                if self.var_es_agente_ret.get():
                    pct = 0.75 if "75" in self.var_pct_retencion.get() else 1.0
                    iva_total = (tot_bs / 1.16) * 0.16
                    ret_bs = round(iva_total * pct, 2)
                    self._set_entry_text(self.entry_monto_ret_bs, f"{ret_bs:.2f}")
        except Exception:
            pass
        finally:
            self._updating_currency = False

    def _recalcular_usd_desde_bs(self, event=None):
        """Calcula Total USD en tiempo real cuando el usuario edita Total Bs manualmente (sin bucles)."""
        if self._updating_currency:
            return
        self._updating_currency = True
        try:
            bs_str = self.entry_total_bs.get().replace(",", ".").strip()
            bcv_str = self.entry_tasa_bcv.get().replace(",", ".").strip()
            if bs_str and bcv_str:
                tot_bs = float(bs_str)
                bcv = float(bcv_str)
                if bcv > 0:
                    usd = round(tot_bs / bcv, 2)
                    self._set_entry_text(self.entry_monto_usd, f"{usd:.2f}")

                    # Recalcular retención estimada si aplica
                    if self.var_es_agente_ret.get():
                        pct = 0.75 if "75" in self.var_pct_retencion.get() else 1.0
                        iva_total = (tot_bs / 1.16) * 0.16
                        ret_bs = round(iva_total * pct, 2)
                        self._set_entry_text(self.entry_monto_ret_bs, f"{ret_bs:.2f}")
        except Exception:
            pass
        finally:
            self._updating_currency = False

    def _buscar_coincidencias_caja(self):
        """Busca en el Libro Mayor transacciones candidatas a cruce por cliente y monto."""
        cliente = self.entry_cliente.get().strip()
        rif = self.entry_rif.get().strip()
        try:
            monto_usd = float(self.entry_monto_usd.get().replace(",", ".").strip())
        except Exception:
            monto_usd = 0.0

        ledger = self.agent._load_ledger()
        candidatos = []
        for trx in reversed(ledger):
            if trx.get("type") != "Ingreso":
                continue
            if trx.get("facturado") is True:
                continue

            trx_usd = float(trx.get("amount_usd", 0.0))
            desc = str(trx.get("description", "")).lower()

            coincide_monto = abs(trx_usd - monto_usd) <= 2.0 if monto_usd > 0 else False
            coincide_cliente = (rif != "N/A" and rif.lower() in desc) or (cliente and cliente.lower() in desc)

            if coincide_monto or coincide_cliente:
                candidatos.append(trx)

        if not candidatos:
            messagebox.showinfo("Búsqueda de Caja", "No se encontraron transacciones pendientes de cruce que coincidan.")
            return

        opciones = "\n".join([f"• ID: {t['id']} | Fecha: {t.get('date', '')[:10]} | ${t.get('amount_usd'):,.2f} USD | {t.get('description')}" for t in candidatos[:5]])
        sugerido = candidatos[0]["id"]
        if hasattr(self, "entry_trx_previa_id"):
            self._set_entry_text(self.entry_trx_previa_id, sugerido)
        messagebox.showinfo("Coincidencias Encontradas", f"Se encontraron las siguientes operaciones previas:\n\n{opciones}\n\nSe asignó automáticamente la más reciente ({sugerido}).")

    def _verificar_factura_en_libro_ventas(self):
        """Consulta el Libro de Ventas en Sheets para verificar si la factura previa existe."""
        n_fac = self.entry_factura_vinculada.get().strip() if hasattr(self, "entry_factura_vinculada") else ""
        if not n_fac:
            messagebox.showwarning("Aviso", "Ingrese el N° de Factura Vinculada a buscar.")
            return

        fiscal_agent = self.agent.get_fiscal_agent()
        factura = fiscal_agent.buscar_factura_en_libro_ventas(n_fac)
        if factura:
            messagebox.showinfo(
                "Factura Verificada en Libro de Ventas",
                f"✅ Factura encontrada en Google Sheets:\n\n"
                f"• N° Factura: {factura.get('n_factura')}\n"
                f"• Cliente: {factura.get('cliente')}\n"
                f"• Total Bs: {factura.get('total_bs'):,.2f} Bs\n"
                f"• Base Imponible: {factura.get('base_imponible_bs'):,.2f} Bs\n"
                f"• Estado: {factura.get('estado_pago')}"
            )
            # Rellenar datos automáticamente
            self._set_entry_text(self.entry_cliente, factura.get("cliente", ""))
            self._set_entry_text(self.entry_rif, factura.get("rif_cliente", ""))
            self._set_entry_text(self.entry_monto_usd, f"{factura.get('monto_total_usd', 0.0):.2f}")
            self._set_entry_text(self.entry_total_bs, f"{factura.get('total_bs', 0.0):.2f}")
            self._recalcular_totales_bs()
        else:
            messagebox.showwarning("No Encontrada", f"La factura N° {n_fac} no fue encontrada en el Libro de Ventas.")

    # ─── Confirmación y Asentamiento Definitivo (Seguridad de Datos) ──────────

    def _confirmar_y_asentar(self):
        """
        Ejecuta la confirmación explícita con el usuario antes de registrar en libros
        o en Google Sheets, y mueve el archivo a 02_procesados.
        """
        if not self._selected_file_path or not os.path.exists(self._selected_file_path):
            messagebox.showwarning("Aviso", "No hay ningún documento seleccionado para asentar.")
            return

        camino = self.var_camino_seleccionado.get()
        n_factura = self.entry_n_factura.get().strip()
        cliente = self.entry_cliente.get().strip()
        rif = self.entry_rif.get().strip() or "N/A"

        # Validación básica de obligatoriedad según el camino
        if camino in [1, 2, 3] and not n_factura:
            messagebox.showwarning("Dato Requerido", "El N° de Factura es obligatorio para procesar este documento.")
            self.entry_n_factura.focus()
            return

        if camino == 4:
            n_fac_vinc = self.entry_factura_vinculada.get().strip() if hasattr(self, "entry_factura_vinculada") else ""
            if not n_fac_vinc:
                messagebox.showwarning("Dato Requerido", "Debe indicar el N° de Factura Vinculada para la Retención Tardía.")
                return
            n_factura = n_fac_vinc

        if not cliente:
            messagebox.showwarning("Dato Requerido", "El Nombre del Cliente / Razón Social es obligatorio.")
            self.entry_cliente.focus()
            return

        try:
            monto_usd = float(self.entry_monto_usd.get().replace(",", ".").strip() or "0.0")
        except Exception:
            monto_usd = 0.0

        if monto_usd <= 0 and camino != 4:
            messagebox.showwarning("Monto Inválido", "El monto total en USD debe ser mayor a 0.")
            self.entry_monto_usd.focus()
            return

        # Diálogo de Confirmación Explícita
        msg_confirm = (
            f"¿Desea asentar definitivamente este documento bajo el CAMINO {camino}?\n\n"
            f"• Archivo: {os.path.basename(self._selected_file_path)}\n"
            f"• N° Factura: {n_factura}\n"
            f"• Cliente: {cliente} (RIF: {rif})\n"
            f"• Monto: ${monto_usd:,.2f} USD\n"
            f"• Camino: {camino}\n\n"
            f"Al confirmar:\n"
            f"1. Se registrará en Libro de Ventas bimoneda y/o CxC.\n"
            f"2. Se sincronizará en la hoja oficial 'Lista de Clientes' de Google Sheets.\n"
            f"3. El documento se moverá a '02_procesados' con trazabilidad inmutable."
        )

        if not messagebox.askyesno("Confirmar Asentamiento Definitivo", msg_confirm):
            return

        # Preparar payload
        n_control = self.entry_n_control.get().strip()
        fecha_emision = self.entry_fecha_emision.get().strip()
        es_ret = self.var_es_agente_ret.get()
        pct_ret = self.var_pct_retencion.get()
        n_comp = self.entry_n_comprobante.get().strip()
        contacto = self.entry_contacto.get().strip()
        telefono = self.entry_telefono.get().strip()
        direccion = self.entry_direccion.get().strip()
        categoria = self.var_categoria_cliente.get()
        obs = self.entry_observaciones.get().strip()

        payload = {
            "n_factura": n_factura,
            "n_control": n_control,
            "fecha_emision": fecha_emision,
            "cliente": cliente,
            "rif_cliente": rif,
            "monto_total_usd": monto_usd,
            "es_agente_retencion": es_ret,
            "contacto": contacto,
            "telefono": telefono,
            "direccion": direccion,
            "categoria": categoria,
            "observaciones": obs
        }

        if es_ret:
            payload["retencion_inmediata"] = {
                "pct_retencion_iva": pct_ret,
                "n_comprobante_retencion": n_comp
            }

        if camino == 1:
            id_trx = self.entry_trx_previa_id.get().strip() if hasattr(self, "entry_trx_previa_id") else ""
            payload["id_transaccion_previa"] = id_trx
        elif camino == 2:
            venc = self.entry_vencimiento_cxc.get().strip() if hasattr(self, "entry_vencimiento_cxc") else ""
            payload["fecha_vencimiento"] = venc
        elif camino == 3:
            payload["payment_method"] = self.var_metodo_pago.get()
        elif camino == 4:
            payload["n_factura_vinculada"] = n_factura
            payload["n_comprobante_retencion"] = n_comp
            payload["pct_retencion_iva"] = pct_ret
            payload["nombre_agente"] = cliente
            payload["rif_agente_retencion"] = rif

        # Ejecutar en segundo plano
        self._iniciar_asentamiento_thread(camino, payload, self._selected_file_path)

    def _iniciar_asentamiento_thread(self, camino: int, payload: Dict[str, Any], file_path: str):
        """Asienta el documento a través del agente contable y mueve el archivo en segundo plano."""
        self.btn_confirmar.configure(state="disabled")
        self.btn_descartar.configure(state="disabled")
        self.label_status_accion.configure(
            text="⏳ Conectando con Google Sheets y asentando registros fiscales...",
            text_color=Theme.CYAN
        )

        def _worker():
            try:
                if camino == 1:
                    res = self.agent.procesar_camino_1_factura_pago_previo(payload)
                elif camino == 2:
                    res = self.agent.procesar_camino_2_factura_credito_cxc(payload)
                elif camino == 3:
                    res = self.agent.procesar_camino_3_venta_directa_retencion(payload)
                elif camino == 4:
                    res = self.agent.procesar_camino_4_retencion_tardia(payload)
                else:
                    raise ValueError(f"Camino {camino} no reconocido.")

                if not res.success:
                    self.after(0, self._on_asentamiento_fallido, res.message)
                    return

                # Mover el archivo a 02_procesados con auditoría
                ok_move, nuevo_path = self.scanner_engine.move_file_to_processed(
                    file_path=file_path,
                    camino_usado=camino,
                    metadata=res.data
                )

                self.after(0, self._on_asentamiento_exitoso, camino, res.message, nuevo_path)

            except Exception as e:
                app_logger.error(f"[ScansPreview] Error asentando camino {camino}: {e}")
                self.after(0, self._on_asentamiento_fallido, str(e))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_asentamiento_exitoso(self, camino: int, msg: str, nuevo_path: str):
        self.btn_confirmar.configure(state="normal")
        self.btn_descartar.configure(state="normal")
        self.label_status_accion.configure(text="✅ Operación asentada y archivo movido a procesados.", text_color=Theme.SUCCESS)

        # Eliminar del caché de análisis
        if self._selected_file_path in self._analysis_cache:
            del self._analysis_cache[self._selected_file_path]

        messagebox.showinfo(
            "Operación Asentada con Éxito",
            f"El documento fue procesado bajo el CAMINO {camino} satisfactoriamente.\n\n"
            f"• Detalle: {msg}\n"
            f"• Archivo movido a: 02_procesados\n"
            f"• 'Lista de Clientes' actualizada en Google Sheets."
        )

        self._refrescar_lista_pendientes()

    def _on_asentamiento_fallido(self, err_msg: str):
        self.btn_confirmar.configure(state="normal")
        self.btn_descartar.configure(state="normal")
        self.label_status_accion.configure(text=f"❌ Error al asentar: {err_msg}", text_color=Theme.DANGER)
        messagebox.showerror(
            "Error al Asentar",
            f"No se pudo completar el asentamiento contable/fiscal:\n\n{err_msg}\n\nEl archivo NO fue movido de 01_pendientes."
        )

    # ─── Descarte / Archivado de Documentos ───────────────────────────────────

    def _descartar_documento(self):
        """Mueve el documento seleccionado a 03_archivados sin tocar registros contables."""
        if not self._selected_file_path or not os.path.exists(self._selected_file_path):
            messagebox.showwarning("Aviso", "No hay ningún documento seleccionado para descartar.")
            return

        filename = os.path.basename(self._selected_file_path)
        confirm = messagebox.askyesno(
            "Confirmar Descarte",
            f"¿Desea descartar y archivar el archivo '{filename}'?\n\n"
            f"• El archivo será movido a '03_archivados'.\n"
            f"• NO se modificará ningún registro contable, fiscal ni en Google Sheets."
        )
        if not confirm:
            return

        motivo = "Descartado manualmente por el usuario desde la vista de previsualización"
        ok, nuevo_path = self.scanner_engine.move_file_to_archived(self._selected_file_path, motivo=motivo)
        if ok:
            if self._selected_file_path in self._analysis_cache:
                del self._analysis_cache[self._selected_file_path]
            messagebox.showinfo("Documento Archivado", f"El archivo fue movido a '03_archivados':\n{os.path.basename(nuevo_path)}")
            self._refrescar_lista_pendientes()
        else:
            messagebox.showerror("Error", f"No se pudo archivar el archivo: {nuevo_path}")


class ScansPreviewModal(ctk.CTkToplevel):
    """
    Ventana flotante / Modal independiente para la previsualización y confirmación
    de documentos escaneados, usable desde cualquier módulo o botón del sistema.
    """

    def __init__(
        self,
        master,
        agent: Optional[AccountingAgent] = None,
        scanner_engine: Optional[DocumentScannerEngine] = None,
        on_close_callback=None
    ):
        super().__init__(master)
        self.title("Bandeja de Documentos Escaneados — Inversiones Reinaldo Golindano")
        self.geometry("1180x780")
        self.minsize(980, 650)
        self.configure(fg_color=Theme.BG_DARK)
        self.on_close_callback = on_close_callback

        self.view = ScansPreviewView(
            self,
            agent=agent,
            scanner_engine=scanner_engine,
            on_back_callback=self._cerrar
        )
        self.view.pack(fill="both", expand=True)
        self.protocol("WM_DELETE_WINDOW", self._cerrar)

    def _cerrar(self):
        if self.on_close_callback:
            try:
                self.on_close_callback()
            except Exception:
                pass
        self.destroy()
