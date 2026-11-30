import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Form, Input, InputNumber, Modal, Select, message } from 'antd'
import { useEffect } from 'react'

import { listarDoctores, listarTiposTrabajo } from '../api/catalogos'
import { ApiError } from '../api/cliente'
import {
  actualizarJornadaExterna,
  crearJornadaExterna,
  listarLugaresExternos,
  type DatosJornadaExterna,
  type JornadaExterna,
} from '../api/externas'
import {
  MONTO_MAXIMO,
  MONTO_MAXIMO_LONGITUD,
  MONTO_MAXIMO_TEXTO,
  formatearMonto,
} from '../constantes/montos'

type Props = {
  abierto: boolean
  jornada: JornadaExterna | null
  onCerrar: () => void
}

type Valores = Omit<DatosJornadaExterna, 'monto_cobrado'> & {
  monto_cobrado: number | null
}

function fechaLocal(fecha: Date): string {
  const mes = String(fecha.getMonth() + 1).padStart(2, '0')
  const dia = String(fecha.getDate()).padStart(2, '0')
  return `${fecha.getFullYear()}-${mes}-${dia}`
}

/** Registro de una visita o trabajo en una clínica externa (solo admin). */
export default function FormJornadaExterna({ abierto, jornada, onCerrar }: Props) {
  const [form] = Form.useForm<Valores>()
  const cliente = useQueryClient()
  const editando = jornada !== null

  const { data: doctores } = useQuery({
    queryKey: ['doctores-externas'],
    queryFn: () => listarDoctores(1, { activo: 'true' }),
    enabled: abierto,
  })
  const { data: lugares } = useQuery({
    queryKey: ['lugares-externos', 'true'],
    queryFn: () => listarLugaresExternos('true'),
    enabled: abierto,
  })
  const { data: tipos } = useQuery({
    queryKey: ['tipos-trabajo', 'true'],
    queryFn: () => listarTiposTrabajo('true'),
    enabled: abierto,
  })
  const tiposExternos = (tipos?.results ?? []).filter(
    (tipo) => tipo.ambito !== 'interno',
  )

  useEffect(() => {
    if (!abierto) return
    if (jornada) {
      form.setFieldsValue({
        doctor: jornada.doctor,
        lugar: jornada.lugar,
        tipo_trabajo: jornada.tipo_trabajo,
        fecha: jornada.fecha,
        hora_inicio: jornada.hora_inicio.slice(0, 5),
        hora_fin: jornada.hora_fin.slice(0, 5),
        monto_cobrado: Number(jornada.monto_cobrado),
        observaciones: jornada.observaciones,
      })
    } else {
      form.resetFields()
      form.setFieldsValue({
        fecha: fechaLocal(new Date()),
        hora_inicio: '09:00',
        hora_fin: '10:00',
        monto_cobrado: 0,
      })
    }
  }, [abierto, jornada, form])

  const guardar = useMutation({
    mutationFn: (datos: DatosJornadaExterna) =>
      editando
        ? actualizarJornadaExterna(jornada.id, datos)
        : crearJornadaExterna(datos),
    onSuccess: () => {
      message.success(editando ? 'Atención externa actualizada' : 'Atención externa registrada')
      cliente.invalidateQueries({ queryKey: ['jornadas-externas'] })
      cliente.invalidateQueries({ queryKey: ['disponibilidad'] })
      cliente.invalidateQueries({ queryKey: ['atenciones'] })
      onCerrar()
    },
    onError: (e) => {
      if (e instanceof ApiError && Object.keys(e.campos).length > 0) {
        form.setFields(
          Object.entries(e.campos).map(([nombre, error]) => ({
            name: nombre as keyof Valores,
            errors: [error],
          })),
        )
      }
      message.error(e instanceof ApiError ? e.message : 'No se pudo guardar la atención externa.')
    },
  })

  function enviar(valores: Valores) {
    guardar.mutate({
      ...valores,
      monto_cobrado: valores.monto_cobrado ?? 0,
      observaciones: valores.observaciones ?? '',
    })
  }

  return (
    <Modal
      title={editando ? 'Editar atención externa' : 'Nueva atención externa'}
      open={abierto}
      onCancel={onCerrar}
      onOk={() => form.submit()}
      okText="Guardar"
      cancelText="Cancelar"
      confirmLoading={guardar.isPending}
      destroyOnHidden
      width={680}
    >
      <Form<Valores>
        form={form}
        layout="vertical"
        requiredMark={false}
        onFinish={enviar}
      >
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', columnGap: 16 }}>
          <Form.Item
            name="doctor"
            label="Doctor"
            rules={[{ required: true, message: 'Elige el doctor' }]}
          >
            <Select
              placeholder="Elige el doctor"
              options={doctores?.results.map((doctor) => ({
                value: doctor.id,
                label: `${doctor.nombres} ${doctor.apellidos}`,
              }))}
            />
          </Form.Item>
          <Form.Item
            name="lugar"
            label="Clínica o lugar externo"
            rules={[{ required: true, message: 'Elige la clínica externa' }]}
          >
            <Select
              placeholder="Elige la clínica externa"
              options={lugares?.results.map((lugar) => ({
                value: lugar.id,
                label: lugar.nombre,
              }))}
            />
          </Form.Item>
          <Form.Item
            name="tipo_trabajo"
            label="Tipo de trabajo"
            rules={[{ required: true, message: 'Elige el tipo de trabajo' }]}
            extra="Solo aparecen los trabajos marcados como externos o ambos."
          >
            <Select
              placeholder="Elige el tipo de trabajo"
              options={tiposExternos.map((tipo) => ({
                value: tipo.id,
                label: tipo.nombre,
              }))}
            />
          </Form.Item>
          <Form.Item
            name="fecha"
            label="Fecha"
            rules={[{ required: true, message: 'Elige la fecha' }]}
          >
            <Input type="date" />
          </Form.Item>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', columnGap: 12 }}>
            <Form.Item
              name="hora_inicio"
              label="Hora inicio"
              rules={[{ required: true, message: 'Requerida' }]}
            >
              <Input type="time" />
            </Form.Item>
            <Form.Item
              name="hora_fin"
              label="Hora fin"
              rules={[
                { required: true, message: 'Requerida' },
                ({ getFieldValue }) => ({
                  validator(_, valor) {
                    const inicio = getFieldValue('hora_inicio')
                    if (!valor || !inicio || valor > inicio) return Promise.resolve()
                    return Promise.reject(new Error('Debe ser posterior a la hora de inicio'))
                  },
                }),
              ]}
            >
              <Input type="time" />
            </Form.Item>
          </div>
          <Form.Item
            name="monto_cobrado"
            label="Cobro por la atención (HNL)"
            rules={[
              {
                type: 'number',
                max: MONTO_MAXIMO,
                message: `El cobro no puede superar ${MONTO_MAXIMO_TEXTO}.`,
              },
            ]}
          >
            <InputNumber
              min={0}
              max={MONTO_MAXIMO}
              maxLength={MONTO_MAXIMO_LONGITUD}
              precision={2}
              step={50}
              prefix="L"
              formatter={formatearMonto}
              style={{ width: '100%' }}
            />
          </Form.Item>
        </div>
        <Form.Item name="observaciones" label="Observaciones">
          <Input.TextArea rows={2} placeholder="Ej.: paciente referido, material utilizado…" />
        </Form.Item>
      </Form>
    </Modal>
  )
}
