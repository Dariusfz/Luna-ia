import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Form, Input, Modal, Select, Switch, message } from 'antd'
import { useEffect } from 'react'

import { ApiError } from '../api/cliente'
import {
  crearSede,
  editarSede,
  listarSedes,
  type DatosSede,
  type Sede,
} from '../api/recursos'
import CampoTelefono from './CampoTelefono'

type Props = {
  abierto: boolean
  sede: Sede | null
  onCerrar: () => void
  puedeActivar?: boolean
}

/** Crear o editar una sede (solo admin). Si `sede` viene, se edita. */
export default function FormSede({ abierto, sede, onCerrar, puedeActivar = true }: Props) {
  const [form] = Form.useForm<DatosSede>()
  const cliente = useQueryClient()
  const editando = sede !== null
  const bloquearActivacion =
    editando && sede !== null && !sede.activa && !puedeActivar

  const { data: sedes } = useQuery({
    queryKey: ['sedes', 'true'],
    queryFn: () => listarSedes('true'),
    enabled: abierto && !editando,
  })

  useEffect(() => {
    if (abierto) {
      form.setFieldsValue({
        nombre: sede?.nombre ?? '',
        direccion: sede?.direccion ?? '',
        telefono: sede?.telefono ?? '',
        activa: sede?.activa ?? true,
        copiar_horarios_de: null,
      })
    }
  }, [abierto, sede, form])

  const guardar = useMutation({
    mutationFn: (datos: DatosSede) => (editando ? editarSede(sede.id, datos) : crearSede(datos)),
    onSuccess: (_, datos) => {
      const copio = !editando && datos.copiar_horarios_de
      message.success(
        editando
          ? 'Sede actualizada'
          : copio
            ? 'Sede creada con los horarios copiados'
            : 'Sede creada. Configura sus horarios en Configuración → Horarios.',
      )
      cliente.invalidateQueries({ queryKey: ['sedes'] })
      cliente.invalidateQueries({ queryKey: ['horarios'] })
      cliente.invalidateQueries({ queryKey: ['disponibilidad'] })
      cliente.invalidateQueries({ queryKey: ['acceso'] })
      onCerrar()
    },
    onError: (e) => {
      message.error(e instanceof ApiError ? e.message : 'No se pudo guardar la sede.')
    },
  })

  return (
    <Modal
      title={editando ? 'Editar sede' : 'Nueva sede'}
      open={abierto}
      onCancel={onCerrar}
      onOk={() => form.submit()}
      okText="Guardar"
      cancelText="Cancelar"
      confirmLoading={guardar.isPending}
      destroyOnHidden
    >
      <Form<DatosSede> form={form} layout="vertical" requiredMark={false} onFinish={(v) => guardar.mutate(v)}>
        <Form.Item name="nombre" label="Nombre de la sede" rules={[{ required: true, message: 'Escribe el nombre' }]}>
          <Input />
        </Form.Item>
        <Form.Item name="direccion" label="Dirección">
          <Input />
        </Form.Item>
        <Form.Item name="telefono" label="Teléfono">
          <CampoTelefono />
        </Form.Item>
        {!editando && (
          <Form.Item
            name="copiar_horarios_de"
            label="Horarios de la nueva sede"
            extra="Puedes copiar los turnos de una sede existente o dejarlo vacío para configurarlos uno por uno después."
          >
            <Select
              allowClear
              placeholder="No copiar (configurar después)"
              options={sedes?.results.map((item) => ({
                value: item.id,
                label: item.nombre,
              }))}
            />
          </Form.Item>
        )}
        {editando && (
          <Form.Item
            name="activa"
            label="Activa"
            valuePropName="checked"
            extra={
              bloquearActivacion
                ? 'Tu plan ya alcanzó el máximo de sedes activas. Desactiva otra sede o cambia de plan para activar esta.'
                : undefined
            }
          >
            <Switch disabled={bloquearActivacion} />
          </Form.Item>
        )}
      </Form>
    </Modal>
  )
}
