import { api } from './cliente'

export type Ciclo = 'mensual' | 'anual'

export type EstadoSuscripcion = 'prueba' | 'activa' | 'morosa' | 'vencida' | 'cancelada'

export type Plan = {
  id: number
  codigo: string
  nombre: string
  descripcion: string
  precio_mensual: string
  precio_anual: string
  moneda: string
  limite_sedes: number
  limite_usuarios: number
  limite_tokens_llm: number
  limite_almacenamiento_gb: number
  caracteristicas: string[]
  modulos: string[]
  modulos_detalle: { codigo: string; nombre: string; descripcion: string }[]
  orden: number
}

export type Suscripcion = {
  id: number
  organizacion_nombre: string
  plan: Plan | null
  estado: EstadoSuscripcion
  estado_nombre: string
  estado_efectivo: EstadoSuscripcion
  acceso_permitido: boolean
  dias_restantes: number | null
  ciclo_actual: '' | 'mensual' | 'anual'
  puede_cambiar: boolean
  periodo_inicio: string | null
  periodo_fin: string | null
  prueba_hasta: string | null
  cancelar_al_final: boolean
  pasarela: string
  tarjeta_marca: string
  tarjeta_ultimos4: string
  tarjeta_expira: string
  actualizada: string
}

export type FacturaSuscripcion = {
  id: number
  numero: string
  periodo_inicio: string | null
  periodo_fin: string | null
  subtotal: string
  impuesto: string
  total: string
  moneda: string
  estado: 'pendiente' | 'pagada' | 'fallida' | 'reembolsada'
  estado_nombre: string
  url_pdf: string
  creada: string
}

export type RespuestaCheckout = {
  url: string | null
  manual: boolean
  detail?: string
}

export type ConfigPago = {
  token: string
  ambiente: 'sandbox' | 'production'
  /** ID de cliente en Paddle (ctm_...) para Paddle Retain. Null si aún no existe. */
  cliente_id: string | null
  url_exito: string
  url_cancelar: string
}

export type PreviewCambio = {
  total_inmediato: string
  credito_aplicado: string
  monto_a_pagar: string
  credito_generado: string
  moneda: string
  siguiente_total: string
  siguiente_moneda: string
  renovacion_total: string
  sin_cobro?: boolean
}

export type OpcionSede = { id: number; nombre: string }

export type ConflictoLimites = {
  codigo: string
  detail: string
  sedes?: {
    limite: number
    uso: number
    opciones: OpcionSede[]
    seleccionadas: number[]
  }
  usuarios?: { limite: number; uso: number }
  almacenamiento?: { limite_gb: number; uso_bytes: number }
}

export type SaldoCredito = {
  moneda: string
  disponible: string
  reservado: string
  usado: string
}

export type Acceso = {
  estado: EstadoSuscripcion
  estado_efectivo: EstadoSuscripcion
  acceso_permitido: boolean
  plan: { id: number; nombre: string } | null
  modulos: string[]
  modulos_detalle: { codigo: string; nombre: string; descripcion: string }[]
  limites: { sedes: number; usuarios: number; tokens: number; almacenamiento_gb: number }
  uso: { sedes: number; usuarios: number; almacenamiento_bytes: number }
  almacenamiento: {
    limite_gb: number
    limite_bytes: number
    usado_bytes: number
    disponible_bytes: number
    porcentaje: number
    puede_subir: boolean
  }
  puede_agregar_sede: boolean
  puede_agregar_usuario: boolean
}

export const listarPlanes = () => api<Plan[]>('/suscripciones/planes/')

export const obtenerSuscripcionActual = () =>
  api<Suscripcion>('/suscripciones/actual/')

export const obtenerAcceso = () => api<Acceso>('/suscripciones/acceso/')

export const iniciarCheckout = (plan: number, ciclo: Ciclo) =>
  api<RespuestaCheckout>('/suscripciones/checkout/', {
    method: 'POST',
    json: { plan, ciclo },
  })

export const abrirPortalPago = () =>
  api<{ url: string }>('/suscripciones/portal/', { method: 'POST' })

export const previsualizarCambioPlan = (
  plan: number,
  ciclo: Ciclo,
  sedesConservar?: number[],
) =>
  api<PreviewCambio>('/suscripciones/cambio/preview/', {
    method: 'POST',
    json: { plan, ciclo, sedes_conservar: sedesConservar },
  })

export const cambiarPlan = (
  plan: number,
  ciclo: Ciclo,
  sedesConservar?: number[],
) =>
  api<Suscripcion>('/suscripciones/cambio/', {
    method: 'POST',
    json: { plan, ciclo, sedes_conservar: sedesConservar },
  })

export const listarSaldosCredito = () =>
  api<{ saldos: SaldoCredito[] }>('/suscripciones/credito/')

export const activarSuscripcionManual = (plan: number, ciclo: Ciclo) =>
  api<Suscripcion>('/suscripciones/activar/', {
    method: 'POST',
    json: { plan, ciclo },
  })

export const listarFacturasSuscripcion = () =>
  api<FacturaSuscripcion[]>('/suscripciones/facturas/')

export const obtenerConfigPago = () =>
  api<ConfigPago>('/suscripciones/config/')
