"""
=============================================================================
SISTEMA DE GESTIÓN DE INVERSIONES REINALDO GOLINDANO
Departamento: ADMINISTRACIÓN Y FINANZAS
Módulo: seniat_fiscal_view.py
Descripción: Vista gráfica CustomTkinter para la gestión tributaria y fiscal:
             - Libro de Ventas Bimoneda con tasa oficial BCV
             - Control de Retenciones de IVA (75% / 100%) y comprobantes
             - Libro de Compras y Crédito Fiscal (Proveedores)
             - Tablero de Pre-Cierre Mensual consolidado para el contador
             Normativa SENIAT Providencias SNAT/2026/00080 y SNAT/2026/00093.
=============================================================================
"""

import threading
import tkinter as tk
from datetime import datetime, date
from tkinter import ttk, messagebox
import customtkinter as ctk

from ui.theme import Theme
from modules.dept_04_administracion_finanzas.seniat_fiscal_agent import SeniatFiscalAgent
from modules.dept_04_administracion_finanzas.payment_gateways import BCVExchangeRateProvider
from modules.dept_04_administracion_finanzas import libro_ventas_sheets, libro_compras_sheets, cierre_mensual_sheets


class SeniatFiscalView(ctk.CTkFrame):
    """
    Vista Integral de Cumplimiento Administrativo y Fiscal SENIAT 2026.
    Diseñada para dar seguimiento estricto a las operaciones bimoneda y entregar
    un cierre contable mensual impecable.
    """

    def __init__(self, master, agent: SeniatFiscalAgent = None, on_back_callback = None):
        super().__init__(master, fg_color=Theme.BG_DARK)
        self.agent = agent or SeniatFiscalAgent()
        self.on_back_callback = on_back_callback

        now = datetime.now()
        self.current_year = now.year
        self.current_month = now.month

        self._init_ui()

    def _init_ui(self):
        # ── 1. Cabecera Corporativa y Fiscal ──
        header_frame = ctk.CTkFrame(self, fg_color=Theme.CARD_BG, corner_radius=10)
        header_frame.pack(fill="x", padx=15, pady=(15, 8))

        title_box = ctk.CTkFrame(header_frame, fg_color="transparent")
        title_box.pack(side="left", padx=15, pady=10)

        ctk.CTkLabel(
            title_box,
            text="⚖️ MÓDULO FISCAL Y TRIBUTARIO SENIAT 2026",
            font=Theme.FONT_TITLE,
            text_color=Theme.TEXT_MAIN
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_box,
            text="Inversiones Reinaldo Golindano | RIF: V-13508338-7 • Providencias SNAT/2026/00080 y 00093",
            font=Theme.FONT_SMALL,
            text_color=Theme.TEXT_MUTED
        ).pack(anchor="w")

        # Botón Volver al Libro Mayor
        btn_back = ctk.CTkButton(
            header_frame,
            text="⬅️ Volver a Finanzas",
            width=150,
            height=32,
            font=Theme.FONT_BODY_BOLD,
            fg_color=Theme.CARD_BORDER,
            hover_color=Theme.PRIMARY,
            command=self._volver
        )
        btn_back.pack(side="right", padx=15, pady=10)

        # ── 2. Pestañas de Navegación Fiscal (Segmented Button o Tabview) ──
        self.tabview = ctk.CTkTabview(
            self,
            fg_color=Theme.CARD_BG,
            segmented_button_selected_color=Theme.PRIMARY,
            segmented_button_selected_hover_color=Theme.PRIMARY_HOVER,
            segmented_button_unselected_color=Theme.BG_DARK,
            text_color=Theme.TEXT_MAIN
        )
        self.tabview.pack(fill="both", expand=True, padx=15, pady=(0, 15))

        self.tab_ventas = self.tabview.add("📗 Libro de Ventas (Bimoneda)")
        self.tab_retenciones = self.tabview.add("📑 Control de Retenciones IVA")
        self.tab_compras = self.tabview.add("📕 Libro de Compras (Proveedores)")
        self.tab_precierre = self.tabview.add("📊 Tablero Pre-Cierre Mensual")

        # Construir contenido de cada pestaña
        self._build_tab_ventas()
        self._build_tab_retenciones()
        self._build_tab_compras()
        self._build_tab_precierre()

    def _volver(self):
        if self.on_back_callback:
            self.on_back_callback()

    # ═════════════════════════════════════════════════════════════════════════
    # PESTAÑA 1: LIBRO DE VENTAS BIMONEDA
    # ═════════════════════════════════════════════════════════════════════════
    def _build_tab_ventas(self):
        top_bar = ctk.CTkFrame(self.tab_ventas, fg_color="transparent")
        top_bar.pack(fill="x", padx=10, pady=10)

        ctk.CTkLabel(
            top_bar,
            text="Facturas Emitidas con Base Imponible e IVA Débito Fiscal (16%)",
            font=Theme.FONT_BODY_BOLD,
            text_color=Theme.TEXT_MAIN
        ).pack(side="left")

        btn_nueva_factura = ctk.CTkButton(
            top_bar,
            text="+ Registrar Factura de Venta",
            font=Theme.FONT_BODY_BOLD,
            fg_color="#10b981",
            hover_color="#059669",
            command=self._dialogo_nueva_factura_venta
        )
        btn_nueva_factura.pack(side="right")

        # Tabla de Ventas
        cols = ("fecha", "factura", "control", "cliente", "rif", "usd", "bcv", "total_bs", "base_bs", "iva_bs", "retencion")
        self.tree_ventas = ttk.Treeview(self.tab_ventas, columns=cols, show="headings", height=12)
        
        headers = {
            "fecha": "Fecha", "factura": "N° Factura", "control": "N° Control",
            "cliente": "Cliente", "rif": "RIF Cliente", "usd": "Total ($)",
            "bcv": "Tasa BCV", "total_bs": "Total (Bs)", "base_bs": "Base Imp. (Bs)",
            "iva_bs": "IVA Débito (Bs)", "retencion": "Agente Ret."
        }
        for c, h in headers.items():
            self.tree_ventas.heading(c, text=h)
            self.tree_ventas.column(c, width=105, anchor="center")
        self.tree_ventas.column("cliente", width=180, anchor="w")

        scrollbar_v = ttk.Scrollbar(self.tab_ventas, orient="vertical", command=self.tree_ventas.yview)
        self.tree_ventas.configure(yscrollcommand=scrollbar_v.set)
        
        self.tree_ventas.pack(side="left", fill="both", expand=True, padx=(10, 0), pady=10)
        scrollbar_v.pack(side="right", fill="y", padx=(0, 10), pady=10)

    def _dialogo_nueva_factura_venta(self):
        dlg = ctk.CTkToplevel(self)
        dlg.title("Registrar Factura de Venta Bimoneda")
        dlg.geometry("450x520")
        dlg.resizable(False, False)
        dlg.grab_set()

        ctk.CTkLabel(dlg, text="Nueva Factura Emitida", font=Theme.FONT_SUBTITLE, text_color=Theme.TEXT_MAIN).pack(pady=(15, 10))

        # Campos
        fields = [
            ("N° Factura (ej: FAC-2026-0001):", "n_factura"),
            ("N° Control SENIAT:", "n_control"),
            ("Razón Social / Cliente:", "cliente"),
            ("RIF Cliente (V/J/G-XXXXXXXX-X):", "rif_cliente"),
            ("Monto Total en Divisas ($ USD):", "monto_usd"),
        ]
        entries = {}
        for label_text, key in fields:
            ctk.CTkLabel(dlg, text=label_text, font=Theme.FONT_SMALL, text_color=Theme.TEXT_MUTED).pack(anchor="w", padx=25)
            e = ctk.CTkEntry(dlg, width=400)
            e.pack(padx=25, pady=(2, 6))
            entries[key] = e

        # Agente de Retención checkbox
        var_agente = ctk.BooleanVar(value=False)
        chk = ctk.CTkCheckBox(dlg, text="¿El cliente es Agente de Retención Especial (75% / 100%)?", variable=var_agente)
        chk.pack(anchor="w", padx=25, pady=8)

        def guardar():
            try:
                usd = float(entries["monto_usd"].get().strip())
                payload = {
                    "n_factura": entries["n_factura"].get().strip(),
                    "n_control": entries["n_control"].get().strip(),
                    "cliente": entries["cliente"].get().strip(),
                    "rif_cliente": entries["rif_cliente"].get().strip(),
                    "monto_total_usd": usd,
                    "es_agente_retencion": var_agente.get(),
                }
                
                # Ejecutar en segundo plano
                def _task():
                    res = self.agent.registrar_factura_venta(payload)
                    if res.success:
                        self.after(0, lambda: self._on_factura_guardada(res.data, dlg))
                    else:
                        self.after(0, lambda: messagebox.showerror("Error", res.message))

                threading.Thread(target=_task, daemon=True).start()
            except ValueError:
                messagebox.showerror("Error", "Monto USD debe ser un número válido.")

        btn = ctk.CTkButton(dlg, text="Emitir y Guardar en Sheets", fg_color=Theme.PRIMARY, hover_color=Theme.PRIMARY_HOVER, command=guardar)
        btn.pack(pady=15)

    def _on_factura_guardada(self, data, dlg):
        dlg.destroy()
        messagebox.showinfo("Factura Registrada", f"Factura {data['n_factura']} registrada con éxito.\nTotal Bs: {data['total_bs']:,.2f}\nIVA Débito: {data['iva_debito_16pct_bs']:,.2f} Bs")
        self.tree_ventas.insert("", "end", values=(
            data["fecha_emision"], data["n_factura"], "N/A", data["cliente"],
            data["rif_cliente"], f"${data['monto_total_usd']:,.2f}", f"{data['tasa_bcv_dia']:,.2f}",
            f"{data['total_bs']:,.2f} Bs", f"{data['base_imponible_bs']:,.2f} Bs",
            f"{data['iva_debito_16pct_bs']:,.2f} Bs", "Sí" if data["es_agente_retencion"] else "No"
        ))

    # ═════════════════════════════════════════════════════════════════════════
    # PESTAÑA 2: CONTROL DE RETENCIONES IVA
    # ═════════════════════════════════════════════════════════════════════════
    def _build_tab_retenciones(self):
        top_bar = ctk.CTkFrame(self.tab_retenciones, fg_color="transparent")
        top_bar.pack(fill="x", padx=10, pady=10)

        ctk.CTkLabel(
            top_bar,
            text="Control de Comprobantes de Retención y Neto Líquido Recibido en Banco",
            font=Theme.FONT_BODY_BOLD,
            text_color=Theme.TEXT_MAIN
        ).pack(side="left")

        btn_nueva_ret = ctk.CTkButton(
            top_bar,
            text="+ Cargar Retención de Cliente",
            font=Theme.FONT_BODY_BOLD,
            fg_color="#0284c7",
            hover_color="#0369a1",
            command=self._dialogo_nueva_retencion
        )
        btn_nueva_ret.pack(side="right")

        cols = ("id_ret", "factura", "agente", "pct", "iva_total", "iva_retenido", "comprobante", "neto_banco", "estado")
        self.tree_ret = ttk.Treeview(self.tab_retenciones, columns=cols, show="headings", height=12)

        headers = {
            "id_ret": "ID Retención", "factura": "N° Factura", "agente": "Agente Retención",
            "pct": "% Ret.", "iva_total": "IVA Total (Bs)", "iva_retenido": "IVA Retenido (Bs)",
            "comprobante": "N° Comprobante", "neto_banco": "Neto en Banco (Bs)", "estado": "Estado"
        }
        for c, h in headers.items():
            self.tree_ret.heading(c, text=h)
            self.tree_ret.column(c, width=120, anchor="center")
        self.tree_ret.column("agente", width=180, anchor="w")

        scrollbar_r = ttk.Scrollbar(self.tab_retenciones, orient="vertical", command=self.tree_ret.yview)
        self.tree_ret.configure(yscrollcommand=scrollbar_r.set)
        
        self.tree_ret.pack(side="left", fill="both", expand=True, padx=(10, 0), pady=10)
        scrollbar_r.pack(side="right", fill="y", padx=(0, 10), pady=10)

    def _dialogo_nueva_retencion(self):
        dlg = ctk.CTkToplevel(self)
        dlg.title("Cargar Comprobante de Retención IVA")
        dlg.geometry("450x480")
        dlg.resizable(False, False)
        dlg.grab_set()

        ctk.CTkLabel(dlg, text="Registrar Retención Recibida", font=Theme.FONT_SUBTITLE, text_color=Theme.TEXT_MAIN).pack(pady=(15, 10))

        fields = [
            ("N° Factura Vinculada:", "n_factura"),
            ("RIF del Agente de Retención:", "rif_agente"),
            ("Monto Total Factura en Bs:", "total_bs"),
            ("N° de Comprobante de Retención:", "n_comprobante"),
        ]
        entries = {}
        for label_text, key in fields:
            ctk.CTkLabel(dlg, text=label_text, font=Theme.FONT_SMALL, text_color=Theme.TEXT_MUTED).pack(anchor="w", padx=25)
            e = ctk.CTkEntry(dlg, width=400)
            e.pack(padx=25, pady=(2, 6))
            entries[key] = e

        ctk.CTkLabel(dlg, text="% Porcentaje de Retención:", font=Theme.FONT_SMALL, text_color=Theme.TEXT_MUTED).pack(anchor="w", padx=25)
        combo_pct = ctk.CTkComboBox(dlg, values=["75%", "100%"], width=400, state="readonly")
        combo_pct.set("75%")
        combo_pct.pack(padx=25, pady=(2, 6))

        def guardar():
            try:
                tot_bs = float(entries["total_bs"].get().strip())
                payload = {
                    "n_factura_vinculada": entries["n_factura"].get().strip(),
                    "rif_agente_retencion": entries["rif_agente"].get().strip(),
                    "total_bs_factura": tot_bs,
                    "n_comprobante_retencion": entries["n_comprobante"].get().strip(),
                    "pct_retencion_iva": combo_pct.get(),
                }
                def _task():
                    res = self.agent.registrar_retencion_iva(payload)
                    if res.success:
                        self.after(0, lambda: self._on_retencion_guardada(res.data, dlg))
                    else:
                        self.after(0, lambda: messagebox.showerror("Error", res.message))

                threading.Thread(target=_task, daemon=True).start()
            except ValueError:
                messagebox.showerror("Error", "Total Factura en Bs debe ser numérico.")

        btn = ctk.CTkButton(dlg, text="Asentar Retención", fg_color=Theme.PRIMARY, hover_color=Theme.PRIMARY_HOVER, command=guardar)
        btn.pack(pady=15)

    def _on_retencion_guardada(self, data, dlg):
        dlg.destroy()
        messagebox.showinfo(
            "Retención Registrada",
            f"Retención asentada exitosamente.\n\n"
            f"• IVA Retenido: {data['monto_iva_retenido_bs']:,.2f} Bs ({data['pct_retencion']})\n"
            f"• Neto Líquido Recibido en Banco: {data['neto_liquido_real_bs']:,.2f} Bs"
        )
        self.tree_ret.insert("", "end", values=(
            data["id_retencion"], data["n_factura_vinculada"], "Agente Registrado",
            data["pct_retencion"], f"{data['iva_total_bs']:,.2f} Bs",
            f"{data['monto_iva_retenido_bs']:,.2f} Bs", "Cargado",
            f"{data['neto_liquido_real_bs']:,.2f} Bs", data["estado_comprobante"]
        ))

    # ═════════════════════════════════════════════════════════════════════════
    # PESTAÑA 3: LIBRO DE COMPRAS (PROVEEDORES)
    # ═════════════════════════════════════════════════════════════════════════
    def _build_tab_compras(self):
        top_bar = ctk.CTkFrame(self.tab_compras, fg_color="transparent")
        top_bar.pack(fill="x", padx=10, pady=10)

        ctk.CTkLabel(
            top_bar,
            text="Facturas de Compras y Gastos con IVA Crédito Fiscal (16%) Deducible",
            font=Theme.FONT_BODY_BOLD,
            text_color=Theme.TEXT_MAIN
        ).pack(side="left")

        btn_nueva_compra = ctk.CTkButton(
            top_bar,
            text="+ Registrar Factura de Proveedor",
            font=Theme.FONT_BODY_BOLD,
            fg_color="#f59e0b",
            hover_color="#d97706",
            command=self._dialogo_nueva_compra
        )
        btn_nueva_compra.pack(side="right")

        cols = ("fecha", "proveedor", "rif", "factura", "control", "base_bs", "iva_cred_bs", "total_bs", "tipo")
        self.tree_compras = ttk.Treeview(self.tab_compras, columns=cols, show="headings", height=12)

        headers = {
            "fecha": "Fecha", "proveedor": "Proveedor", "rif": "RIF Proveedor",
            "factura": "N° Factura", "control": "N° Control", "base_bs": "Base Imp. (Bs)",
            "iva_cred_bs": "Crédito IVA (Bs)", "total_bs": "Total Pagado (Bs)", "tipo": "Tipo de Compra"
        }
        for c, h in headers.items():
            self.tree_compras.heading(c, text=h)
            self.tree_compras.column(c, width=120, anchor="center")
        self.tree_compras.column("proveedor", width=180, anchor="w")

        scrollbar_c = ttk.Scrollbar(self.tab_compras, orient="vertical", command=self.tree_compras.yview)
        self.tree_compras.configure(yscrollcommand=scrollbar_c.set)
        
        self.tree_compras.pack(side="left", fill="both", expand=True, padx=(10, 0), pady=10)
        scrollbar_c.pack(side="right", fill="y", padx=(0, 10), pady=10)

    def _dialogo_nueva_compra(self):
        dlg = ctk.CTkToplevel(self)
        dlg.title("Registrar Compra de Proveedor")
        dlg.geometry("450x520")
        dlg.resizable(False, False)
        dlg.grab_set()

        ctk.CTkLabel(dlg, text="Nueva Compra / Gasto Operativo", font=Theme.FONT_SUBTITLE, text_color=Theme.TEXT_MAIN).pack(pady=(15, 10))

        fields = [
            ("Nombre del Proveedor:", "proveedor"),
            ("RIF Proveedor:", "rif_proveedor"),
            ("N° Factura Proveedor:", "n_factura"),
            ("N° Control Proveedor:", "n_control"),
            ("Total Pagado (Bs):", "total_bs"),
        ]
        entries = {}
        for label_text, key in fields:
            ctk.CTkLabel(dlg, text=label_text, font=Theme.FONT_SMALL, text_color=Theme.TEXT_MUTED).pack(anchor="w", padx=25)
            e = ctk.CTkEntry(dlg, width=400)
            e.pack(padx=25, pady=(2, 6))
            entries[key] = e

        ctk.CTkLabel(dlg, text="Tipo de Compra:", font=Theme.FONT_SMALL, text_color=Theme.TEXT_MUTED).pack(anchor="w", padx=25)
        combo_tipo = ctk.CTkComboBox(dlg, values=["Mercancía para reventa", "Gasto Operativo"], width=400, state="readonly")
        combo_tipo.set("Mercancía para reventa")
        combo_tipo.pack(padx=25, pady=(2, 6))

        def guardar():
            try:
                tot_bs = float(entries["total_bs"].get().strip())
                payload = {
                    "proveedor": entries["proveedor"].get().strip(),
                    "rif_proveedor": entries["rif_proveedor"].get().strip(),
                    "n_factura_proveedor": entries["n_factura"].get().strip(),
                    "n_control_proveedor": entries["n_control"].get().strip(),
                    "total_pagado_bs": tot_bs,
                    "tipo_compra": combo_tipo.get(),
                }
                def _task():
                    res = self.agent.registrar_compra_proveedor(payload)
                    if res.success:
                        self.after(0, lambda: self._on_compra_guardada(res.data, dlg))
                    else:
                        self.after(0, lambda: messagebox.showerror("Error", res.message))

                threading.Thread(target=_task, daemon=True).start()
            except ValueError:
                messagebox.showerror("Error", "Total Pagado en Bs debe ser numérico.")

        btn = ctk.CTkButton(dlg, text="Guardar en Libro de Compras", fg_color=Theme.PRIMARY, hover_color=Theme.PRIMARY_HOVER, command=guardar)
        btn.pack(pady=15)

    def _on_compra_guardada(self, data, dlg):
        dlg.destroy()
        messagebox.showinfo(
            "Compra Registrada",
            f"Factura de {data['proveedor']} guardada con éxito.\n"
            f"Crédito Fiscal IVA (16%): {data['iva_credito_16pct_bs']:,.2f} Bs"
        )
        self.tree_compras.insert("", "end", values=(
            data["fecha"], data["proveedor"], "V/J-...", "FAC-PROV", "N/A",
            f"{data['base_imponible_bs']:,.2f} Bs", f"{data['iva_credito_16pct_bs']:,.2f} Bs",
            f"{data['total_pagado_bs']:,.2f} Bs", data["tipo_compra"]
        ))

    # ═════════════════════════════════════════════════════════════════════════
    # PESTAÑA 4: TABLERO DE PRE-CIERRE MENSUAL (PARA EL CONTADOR)
    # ═════════════════════════════════════════════════════════════════════════
    def _build_tab_precierre(self):
        # Barra superior con selector de período y botón de consolidación
        top_bar = ctk.CTkFrame(self.tab_precierre, fg_color="transparent")
        top_bar.pack(fill="x", padx=15, pady=10)

        ctk.CTkLabel(
            top_bar,
            text="Resumen Tributario y Financiero para Cierre Contable Oficial",
            font=Theme.FONT_BODY_BOLD,
            text_color=Theme.TEXT_MAIN
        ).pack(side="left")

        btn_consolidar = ctk.CTkButton(
            top_bar,
            text="🔄 Consolidar Pre-Cierre del Mes",
            font=Theme.FONT_BODY_BOLD,
            fg_color="#7c3aed",
            hover_color="#6d28d9",
            command=self.calcular_precierre
        )
        btn_consolidar.pack(side="right")

        # Contenedor de Tarjetas del Pre-Cierre
        cards_frame = ctk.CTkFrame(self.tab_precierre, fg_color="transparent")
        cards_frame.pack(fill="x", padx=15, pady=5)
        cards_frame.grid_columnconfigure((0, 1, 2, 3), weight=1)

        # 1. Débito Fiscal
        self.card_debito = ctk.CTkFrame(cards_frame, fg_color=Theme.CARD_BG, corner_radius=8, border_width=1, border_color=Theme.CARD_BORDER)
        self.card_debito.grid(row=0, column=0, padx=5, sticky="ew")
        ctk.CTkLabel(self.card_debito, text="TOTAL DÉBITO FISCAL (IVA)", font=Theme.FONT_SMALL, text_color=Theme.TEXT_MUTED).pack(pady=(8, 2))
        self.lbl_debito = ctk.CTkLabel(self.card_debito, text="0.00 Bs", font=Theme.FONT_SUBTITLE, text_color=Theme.SUCCESS)
        self.lbl_debito.pack(pady=(0, 8))

        # 2. Crédito Fiscal
        self.card_credito = ctk.CTkFrame(cards_frame, fg_color=Theme.CARD_BG, corner_radius=8, border_width=1, border_color=Theme.CARD_BORDER)
        self.card_credito.grid(row=0, column=1, padx=5, sticky="ew")
        ctk.CTkLabel(self.card_credito, text="CRÉDITO FISCAL (PROVEEDORES)", font=Theme.FONT_SMALL, text_color=Theme.TEXT_MUTED).pack(pady=(8, 2))
        self.lbl_credito = ctk.CTkLabel(self.card_credito, text="0.00 Bs", font=Theme.FONT_SUBTITLE, text_color=Theme.DANGER)
        self.lbl_credito.pack(pady=(0, 8))

        # 3. Retenciones Acumuladas
        self.card_ret = ctk.CTkFrame(cards_frame, fg_color=Theme.CARD_BG, corner_radius=8, border_width=1, border_color=Theme.CARD_BORDER)
        self.card_ret.grid(row=0, column=2, padx=5, sticky="ew")
        ctk.CTkLabel(self.card_ret, text="RETENCIONES RECIBIDAS", font=Theme.FONT_SMALL, text_color=Theme.TEXT_MUTED).pack(pady=(8, 2))
        self.lbl_ret_acum = ctk.CTkLabel(self.card_ret, text="0.00 Bs", font=Theme.FONT_SUBTITLE, text_color="#0284c7")
        self.lbl_ret_acum.pack(pady=(0, 8))

        # 4. Posición Final de IVA
        self.card_pos_iva = ctk.CTkFrame(cards_frame, fg_color=Theme.CARD_BG, corner_radius=8, border_width=1, border_color=Theme.CARD_BORDER)
        self.card_pos_iva.grid(row=0, column=3, padx=5, sticky="ew")
        ctk.CTkLabel(self.card_pos_iva, text="POSICIÓN FINAL DE IVA", font=Theme.FONT_SMALL, text_color=Theme.TEXT_MUTED).pack(pady=(8, 2))
        self.lbl_pos_iva = ctk.CTkLabel(self.card_pos_iva, text="0.00 Bs", font=Theme.FONT_SUBTITLE, text_color=Theme.PRIMARY)
        self.lbl_pos_iva.pack(pady=(0, 8))

        # Panel de Alertas de Cumplimiento Fiscal y Flujo de Caja
        bottom_frame = ctk.CTkFrame(self.tab_precierre, fg_color="transparent")
        bottom_frame.pack(fill="both", expand=True, padx=15, pady=10)
        bottom_frame.grid_columnconfigure((0, 1), weight=1)

        # Flujo de Caja Real vs Contable
        f_box = ctk.CTkFrame(bottom_frame, fg_color=Theme.CARD_BG, corner_radius=8, border_width=1, border_color=Theme.CARD_BORDER)
        f_box.grid(row=0, column=0, padx=5, sticky="nsew")
        ctk.CTkLabel(f_box, text="💵 Flujo de Caja Real vs Utilidad Contable", font=Theme.FONT_BODY_BOLD, text_color=Theme.TEXT_MAIN).pack(anchor="w", padx=15, pady=10)
        self.lbl_flujo_detalle = ctk.CTkLabel(
            f_box,
            text="Presione 'Consolidar Pre-Cierre' para sincronizar con los libros en la nube.",
            font=Theme.FONT_BODY,
            text_color=Theme.TEXT_MUTED,
            justify="left"
        )
        self.lbl_flujo_detalle.pack(anchor="w", padx=15, pady=(0, 15))

        # Alertas Visuales
        a_box = ctk.CTkFrame(bottom_frame, fg_color=Theme.CARD_BG, corner_radius=8, border_width=1, border_color=Theme.CARD_BORDER)
        a_box.grid(row=0, column=1, padx=5, sticky="nsew")
        ctk.CTkLabel(a_box, text="⚠️ Alertas de Cumplimiento (Agentes de Retención)", font=Theme.FONT_BODY_BOLD, text_color="#f59e0b").pack(anchor="w", padx=15, pady=10)
        self.lbl_alertas_detalle = ctk.CTkLabel(
            a_box,
            text="Monitoreando facturas emitidas sin comprobante fiscal cargado...",
            font=Theme.FONT_BODY,
            text_color=Theme.TEXT_MUTED,
            justify="left"
        )
        self.lbl_alertas_detalle.pack(anchor="w", padx=15, pady=(0, 15))

    def calcular_precierre(self):
        def _task():
            res = self.agent.calcular_preCierre_mensual(self.current_year, self.current_month)
            if res.success:
                self.after(0, lambda: self._render_precierre(res.data))
            else:
                self.after(0, lambda: messagebox.showerror("Error", res.message))

        threading.Thread(target=_task, daemon=True).start()

    def _render_precierre(self, data):
        pos = data["posicion_iva"]
        flujo = data["flujo_caja"]
        alertas = data["alertas"]

        self.lbl_debito.configure(text=f"{pos['total_debito_fiscal_bs']:,.2f} Bs")
        self.lbl_credito.configure(text=f"{pos['total_credito_fiscal_bs']:,.2f} Bs")
        self.lbl_ret_acum.configure(text=f"{pos['total_retenciones_iva_bs']:,.2f} Bs")

        if pos["cuota_tributaria_neta_bs"] > 0:
            self.lbl_pos_iva.configure(text=f"PAGAR: {pos['cuota_tributaria_neta_bs']:,.2f} Bs", text_color=Theme.DANGER)
        else:
            self.lbl_pos_iva.configure(text=f"FAVOR: {pos['excedente_credito_fiscal_bs']:,.2f} Bs", text_color=Theme.SUCCESS)

        # Flujo de caja
        txt_flujo = (
            f"• Total Ventas Facturadas: {flujo['total_ventas_bs']:,.2f} Bs\n"
            f"• Cobrado Efectivo en Banco: {flujo['cobrado_en_banco_bs']:,.2f} Bs\n"
            f"• Compras y Gastos Totales: {flujo['total_compras_bs']:,.2f} Bs\n"
            f"• Utilidad Bruta Contable: {flujo['utilidad_bruta_contable_bs']:,.2f} Bs\n"
            f"• Delta Flujo vs Contable: {flujo['delta_flujo_vs_contable_bs']:,.2f} Bs"
        )
        self.lbl_flujo_detalle.configure(text=txt_flujo, text_color=Theme.TEXT_MAIN)

        # Alertas
        if alertas["count_sin_comprobante"] > 0:
            facs = ", ".join(alertas["facturas_sin_comprobante_retencion"])
            txt_alertas = f"🔴 {alertas['count_sin_comprobante']} Facturas sin comprobante de retención cargado:\n{facs}"
            color = Theme.DANGER
        else:
            txt_alertas = "🟢 Todos los comprobantes de retención han sido cargados al sistema."
            color = Theme.SUCCESS

        self.lbl_alertas_detalle.configure(text=txt_alertas, text_color=color)
        messagebox.showinfo("Pre-Cierre Consolidado", f"Pre-Cierre para {data['periodo']} consolidado exitosamente en Google Sheets.")
