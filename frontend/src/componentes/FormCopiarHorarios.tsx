import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, Checkbox, Form, Modal, Select, message } from 'antd'
import { useEffect } from 'react'

import { ApiError } from '../api/cliente'
import { copiarHorarios, type DatosCopiaHorarios } from '../api/configuracion'
import type { Sede } from '../api/recursos'

type Props = {
  abierto: boolean
  origen: number | null
  sedes: Sede[]
  onCerrar: () => void
}

type Valores = {
  destinos: number[]
  reemplazar: boolean
}

/** Copia los turnos de una sede a otras, para no configurarlos uno por uno. */
export default function FormCopiarHorarios({ abierto, origen, sedes, onCerrar }: Props) {
  const [form] = Form.useForm<Valores>()
  const cliente = useQueryClient()

  const destinosPosibles = sedes.filter((sede) => sede.id !== origen)
  const sedeOrigen = sedes.find((sede) => sede.id === origen)

  useEffect(() => {
    if (!abierto) return
    form.setFieldsValue({
      destinos: destinosPosibles.map((sede) => sede.id),
      reemplazar: false,
    })
  }, [abierto, origen]) // eslint-disable-line react-hooks/exhaustive-deps

  const copiar = useMutation({
    mutationFn: (datos: DatosCopiaHorarios) => copiarHorarios(datos),
    onSuccess: (resultado) => {
      const partes = [`Se copiaron los turnos a ${resultado.copiados.length} sede(s).`]
      if (resultado.omitidos.length) {
        partes.push(
          `${resultado.omitidos.length} sede(s) ya tenían horarios y se omitieron.`,
        )
      }
      if (resultado.reemplazados.length) {
        partes.push(
          `${resultado.reemplazados.length} sede(s) tenían horarios reemplazados.`,
        )
      }
      message.success(partes.join(' '))
      cliente.invalidateQueries({ queryKey: ['horarios'] })
      cliente.invalidateQueries({ queryKey: ['disponibilidad'] })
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
      message.error(e instanceof ApiError ? e.message : 'No se pudieron copiar los horarios.')
    },
  })

  return (
    <Modal
      title="Copiar horarios a otras sedes"
      open={abierto}
      onCancel={onCerrar}
      onOk={() => form.submit()}
      okText="Copiar horarios"
      cancelText="Cancelar"
      confirmLoading={copiar.isPending}
      destroyOnHidden
      width={560}
    >
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message={`Se copiarán los turnos de ${sedeOrigen?.nombre ?? 'la sede seleccionada'}.`}
        description="Deja seleccionadas todas las sedes para aplicar el mismo horario en toda la clínica."
      />
      <Form<Valores>
        form={form}
        layout="vertical"
        requiredMark={false}
        onFinish={(valores) =>
          origen &&
          copiar.mutate({
            origen,
            destinos: valores.destinos,
            reemplazar: valores.reemplazar,
          })
        }
      >
        <Form.Item
          name="destinos"
          label="Sedes de destino"
          rules={[{ required: true, message: 'Selecciona al menos una sede' }]}
        >
          <Select
            mode="multiple"
            placeholder="Elige las sedes"
            options={destinosPosibles.map((sede) => ({
              value: sede.id,
              label: sede.nombre,
            }))}
          />
        </Form.Item>
        <Form.Item name="reemplazar" valuePropName="checked">
          <Checkbox>
            Reemplazar los horarios que ya tengan las sedes de destino
          </Checkbox>
        </Form.Item>
        <Alert
          type="warning"
          showIcon
          message="Si no marcas reemplazar, las sedes que ya tengan horarios se omitirán."
        />
      </Form>
    </Modal>
  )
}
