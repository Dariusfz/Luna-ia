import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Form, Input, Modal, Switch, message } from 'antd'
import { useEffect } from 'react'

import { ApiError } from '../api/cliente'
import {
  actualizarLugarExterno,
  crearLugarExterno,
  type DatosLugarExterno,
  type LugarExterno,
} from '../api/externas'

type Props = {
  abierto: boolean
  lugar: LugarExterno | null
  onCerrar: () => void
}

export default function FormLugarExterno({ abierto, lugar, onCerrar }: Props) {
  const [form] = Form.useForm<DatosLugarExterno>()
  const cliente = useQueryClient()
  const editando = lugar !== null

  useEffect(() => {
    if (!abierto) return
    if (lugar) {
      form.setFieldsValue({
        nombre: lugar.nombre,
        direccion: lugar.direccion,
        contacto: lugar.contacto,
        observaciones: lugar.observaciones,
        activo: lugar.activo,
      })
    } else {
      form.resetFields()
      form.setFieldsValue({ activo: true })
    }
  }, [abierto, lugar, form])

  const guardar = useMutation({
    mutationFn: (datos: DatosLugarExterno) =>
      editando
        ? actualizarLugarExterno(lugar.id, datos)
        : crearLugarExterno(datos),
    onSuccess: () => {
      message.success(editando ? 'Clínica externa actualizada' : 'Clínica externa creada')
      cliente.invalidateQueries({ queryKey: ['lugares-externos'] })
      onCerrar()
    },
    onError: (e) => {
      if (e instanceof ApiError && Object.keys(e.campos).length > 0) {
        form.setFields(
          Object.entries(e.campos).map(([nombre, error]) => ({
            name: nombre as keyof DatosLugarExterno,
            errors: [error],
          })),
        )
      }
      message.error(e instanceof ApiError ? e.message : 'No se pudo guardar la clínica externa.')
    },
  })

  return (
    <Modal
      title={editando ? 'Editar clínica externa' : 'Nueva clínica externa'}
      open={abierto}
      onCancel={onCerrar}
      onOk={() => form.submit()}
      okText="Guardar"
      cancelText="Cancelar"
      confirmLoading={guardar.isPending}
      destroyOnHidden
    >
      <Form<DatosLugarExterno>
        form={form}
        layout="vertical"
        requiredMark={false}
        onFinish={(valores) => guardar.mutate(valores)}
      >
        <Form.Item
          name="nombre"
          label="Nombre de la clínica o lugar"
          rules={[{ required: true, whitespace: true, message: 'Escribe el nombre' }]}
        >
          <Input placeholder="Ej.: Clínica Dental San José" />
        </Form.Item>
        <Form.Item name="direccion" label="Dirección">
          <Input />
        </Form.Item>
        <Form.Item name="contacto" label="Contacto">
          <Input placeholder="Nombre o teléfono de la persona de contacto" />
        </Form.Item>
        <Form.Item name="observaciones" label="Observaciones">
          <Input.TextArea rows={2} />
        </Form.Item>
        {editando && (
          <Form.Item name="activo" label="Activa" valuePropName="checked">
            <Switch />
          </Form.Item>
        )}
      </Form>
    </Modal>
  )
}
