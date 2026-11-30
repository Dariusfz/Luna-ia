import { api } from './cliente'
import type { FiltroActivo, Paginado } from './recursos'

export type JornadaExterna = {
  id: number
  doctor: number
  doctor_nombre: string
  lugar: number
  lugar_nombre: string
  tipo_trabajo: number
  tipo_trabajo_nombre: string
  fecha: string
  hora_inicio: string
  hora_fin: string
  monto_cobrado: string
  observaciones: string
  creada: string
}

export type DatosJornadaExterna = {
  doctor: number
  lugar: number
  tipo_trabajo: number
  fecha: string
  hora_inicio: string
  hora_fin: string
  monto_cobrado?: number
  observaciones?: string
}

export type FiltrosJornadas = {
  doctor?: number | null
  lugar?: number | null
  tipo_trabajo?: number | null
  desde?: string
  hasta?: string
  q?: string
}

function queryString(params: Record<string, string | number | null | undefined>): string {
  const partes = Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`)
  return partes.length ? `?${partes.join('&')}` : ''
}

export const listarJornadasExternas = (pagina: number, filtros: FiltrosJornadas = {}) =>
  api<Paginado<JornadaExterna>>(
    `/jornadas-externas/${queryString({ page: pagina, ...filtros })}`,
  )

export const crearJornadaExterna = (datos: DatosJornadaExterna) =>
  api<JornadaExterna>('/jornadas-externas/', { method: 'POST', json: datos })

export const actualizarJornadaExterna = (id: number, datos: Partial<DatosJornadaExterna>) =>
  api<JornadaExterna>(`/jornadas-externas/${id}/`, { method: 'PATCH', json: datos })

export type LugarExterno = {
  id: number
  nombre: string
  direccion: string
  contacto: string
  activo: boolean
  observaciones: string
}

export type DatosLugarExterno = {
  nombre: string
  direccion?: string
  contacto?: string
  activo?: boolean
  observaciones?: string
}

export const listarLugaresExternos = (activo: FiltroActivo = 'todos') =>
  api<Paginado<LugarExterno>>(`/lugares-externos/${queryString({ activo })}`)

export const crearLugarExterno = (datos: DatosLugarExterno) =>
  api<LugarExterno>('/lugares-externos/', { method: 'POST', json: datos })

export const actualizarLugarExterno = (id: number, datos: Partial<DatosLugarExterno>) =>
  api<LugarExterno>(`/lugares-externos/${id}/`, { method: 'PATCH', json: datos })
