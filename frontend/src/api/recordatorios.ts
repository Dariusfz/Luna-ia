import { api } from './cliente'

export type EstadoRecordatorio =
  | 'pendiente'
  | 'enviando'
  | 'enviado'
  | 'confirmado'
  | 'no_asistira'
  | 'reprogramar'
  | 'error'
  | 'sin_telefono'

export interface CitaRecordatorio {
  atencion_id: number
  recordatorio_id: number | null
  paciente: string
  telefono: string
  fecha: string
  hora: string
  hora_fin: string
  sede: string
  doctor: string
  tratamiento: string
  estado_cita: 'pendiente' | 'confirmada' | 'completada' | 'cancelada'
  estado: EstadoRecordatorio
  enviado: string | null
  respondido: string | null
  respuesta: string
  mensaje: string
}

export interface ResumenRecordatorios {
  enviados: number
  confirmados: number
  no_asistiran: number
  reprogramar: number
  pendientes: number
  sin_telefono: number
}

export interface PanelRecordatorios {
  fecha: string
  total: number
  resumen: ResumenRecordatorios
  citas: CitaRecordatorio[]
}

export interface DetalleEnvio {
  atencion_id: number
  recordatorio_id: number | null
  paciente: string
  hora: string
  sede: string
  estado: string
  motivo: string
}

export interface ResultadoEnvioIndividual {
  atencion_id: number
  recordatorio_id: number | null
  estado: EstadoRecordatorio
  motivo: string
  enviado_ahora: boolean
  fecha: string
  paciente: string
  hora: string
  sede: string
}

export interface ResultadoEnvio {
  fecha: string
  total: number
  enviados: number
  omitidos: number
  errores: number
  sin_telefono: number
  citas: DetalleEnvio[]
  deshabilitado?: boolean
}

export interface ResultadoResumenAdmin {
  fecha: string
  citas: number
  enviados: number
  texto: string
  error?: string
}

const fechaQuery = (fecha: string) => `?fecha=${encodeURIComponent(fecha)}`

export const obtenerRecordatorios = (fecha: string) =>
  api<PanelRecordatorios>(`/agente/panel/recordatorios/${fechaQuery(fecha)}`)

export const enviarRecordatorios = (fecha: string) =>
  api<ResultadoEnvio>('/agente/panel/recordatorios/enviar/', {
    method: 'POST',
    json: { fecha },
  })

/** Envía el recordatorio de una sola cita. `forzar` reenvía uno ya enviado. */
export const enviarRecordatorioIndividual = (
  atencionId: number,
  fecha: string,
  forzar = false,
) =>
  api<ResultadoEnvioIndividual>(`/agente/panel/recordatorios/${atencionId}/enviar/`, {
    method: 'POST',
    json: { fecha, forzar },
  })

export const enviarResumenAdmin = (fecha: string) =>
  api<ResultadoResumenAdmin>('/agente/panel/recordatorios/resumen/', {
    method: 'POST',
    json: { fecha },
  })
