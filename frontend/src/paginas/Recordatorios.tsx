import {
  BellOutlined,
  CheckCircleOutlined,
  ClockCircleOutlined,
  CloseCircleOutlined,
  PhoneOutlined,
  ReloadOutlined,
  SendOutlined,
  SyncOutlined,
} from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  App,
  Button,
  Card,
  Col,
  DatePicker,
  Popconfirm,
  Row,
  Space,
  Statistic,
  Table,
  Tag,
  Tooltip,
  Typography,
} from 'antd'
import type { TableProps } from 'antd'
import dayjs, { type Dayjs } from 'dayjs'
import { useState } from 'react'

import { obtenerUsuarioActual } from '../api/auth'
import {
  enviarRecordatorioIndividual,
  enviarRecordatorios,
  enviarResumenAdmin,
  obtenerRecordatorios,
  type CitaRecordatorio,
  type EstadoRecordatorio,
} from '../api/recordatorios'

const COLOR_ESTADO: Record<EstadoRecordatorio, string> = {
  pendiente: 'default',
  enviando: 'processing',
  enviado: 'blue',
  confirmado: 'green',
  no_asistira: 'red',
  reprogramar: 'orange',
  error: 'volcano',
  sin_telefono: 'default',
}

const ETIQUETA_ESTADO: Record<EstadoRecordatorio, string> = {
  pendiente: 'Sin enviar',
  enviando: 'Enviando',
  enviado: 'Enviado',
  confirmado: 'Confirmó',
  no_asistira: 'No asistirá',
  reprogramar: 'Quiere reprogramar',
  error: 'Error',
  sin_telefono: 'Sin teléfono',
}

function fechaLocal(fecha: Date): string {
  const mes = String(fecha.getMonth() + 1).padStart(2, '0')
  const dia = String(fecha.getDate()).padStart(2, '0')
  return `${fecha.getFullYear()}-${mes}-${dia}`
}

function manana(): string {
  const base = new Date()
  base.setDate(base.getDate() + 1)
  return fechaLocal(base)
}

function formatoFecha(fecha: string): string {
  return new Date(`${fecha}T12:00:00`).toLocaleDateString('es-HN', {
    weekday: 'long',
    day: '2-digit',
    month: 'long',
    year: 'numeric',
  })
}

export default function Recordatorios() {
  const { message } = App.useApp()
  const cliente = useQueryClient()
  const [fecha, setFecha] = useState(manana)

  const { data: usuario } = useQuery({ queryKey: ['me'], queryFn: obtenerUsuarioActual })
  const { data, isPending, isFetching, refetch } = useQuery({
    queryKey: ['recordatorios', fecha],
    queryFn: () => obtenerRecordatorios(fecha),
  })

  const enviar = useMutation({
    mutationFn: () => enviarRecordatorios(fecha),
    onSuccess: (resultado) => {
      if (resultado.deshabilitado) {
        message.warning('Los recordatorios están desactivados en la configuración del servidor.')
        return
      }
      const partes = [
        `${resultado.enviados} enviado(s)`,
        `${resultado.omitidos} omitido(s)`,
        `${resultado.sin_telefono} sin teléfono`,
      ]
      if (resultado.errores) partes.push(`${resultado.errores} con error`)
      message.success(`Recordatorios de ${formatoFecha(fecha)}: ${partes.join(' · ')}`)
      cliente.invalidateQueries({ queryKey: ['recordatorios', fecha] })
    },
    onError: (error: Error) => message.error(error.message),
  })

  const resumen = useMutation({
    mutationFn: () => enviarResumenAdmin(fecha),
    onSuccess: (resultado) => {
      message.success(
        `Resumen de ${resultado.citas} cita(s) enviado a ${resultado.enviados} número(s) del administrador.`,
      )
    },
    onError: (error: Error) => message.error(error.message),
  })

  const enviarUno = useMutation({
    mutationFn: ({ id, forzar }: { id: number; forzar: boolean }) =>
      enviarRecordatorioIndividual(id, fecha, forzar),
    onSuccess: (resultado) => {
      if (resultado.enviado_ahora) {
        message.success(`Recordatorio enviado a ${resultado.paciente}.`)
      } else if (resultado.estado === 'enviado') {
        message.info(`El recordatorio de ${resultado.paciente} ya se había enviado.`)
      } else {
        message.warning(resultado.motivo || 'No se pudo enviar el recordatorio.')
      }
      cliente.invalidateQueries({ queryKey: ['recordatorios', fecha] })
    },
    onError: (error: Error) => message.error(error.message),
  })

  const esAdmin = Boolean(usuario?.es_admin)

  const columnas: TableProps<CitaRecordatorio>['columns'] = [
    {
      title: 'Hora',
      dataIndex: 'hora',
      key: 'hora',
      width: 90,
      render: (hora: string, fila) => (
        <Space size={4}>
          <ClockCircleOutlined />
          {hora}
          <Typography.Text type="secondary">- {fila.hora_fin}</Typography.Text>
        </Space>
      ),
    },
    { title: 'Paciente', dataIndex: 'paciente', key: 'paciente' },
    {
      title: 'Teléfono',
      dataIndex: 'telefono',
      key: 'telefono',
      render: (telefono: string) =>
        telefono ? (
          <Space size={4}>
            <PhoneOutlined />
            {telefono}
          </Space>
        ) : (
          <Typography.Text type="danger">Sin teléfono</Typography.Text>
        ),
    },
    { title: 'Sede', dataIndex: 'sede', key: 'sede' },
    { title: 'Doctor', dataIndex: 'doctor', key: 'doctor' },
    { title: 'Tratamiento', dataIndex: 'tratamiento', key: 'tratamiento' },
    {
      title: 'Recordatorio',
      dataIndex: 'estado',
      key: 'estado',
      render: (estado: EstadoRecordatorio) => (
        <Tag color={COLOR_ESTADO[estado]}>{ETIQUETA_ESTADO[estado]}</Tag>
      ),
    },
    {
      title: 'Respuesta',
      dataIndex: 'respuesta',
      key: 'respuesta',
      render: (respuesta: string, fila) =>
        respuesta ? (
          <Tooltip title={fila.respondido ? `Respondido: ${new Date(fila.respondido).toLocaleString('es-HN')}` : ''}>
            <Typography.Text>{respuesta}</Typography.Text>
          </Tooltip>
        ) : (
          <Typography.Text type="secondary">—</Typography.Text>
        ),
    },
  ]

  const columnasAcciones: TableProps<CitaRecordatorio>['columns'] = esAdmin
    ? [
        {
          title: 'Acciones',
          key: 'acciones',
          width: 140,
          render: (_, fila) => {
            const cargando =
              enviarUno.isPending && enviarUno.variables?.id === fila.atencion_id
            if (!fila.telefono) {
              return (
                <Tooltip title="El paciente no tiene teléfono registrado">
                  <Button size="small" disabled>
                    Sin teléfono
                  </Button>
                </Tooltip>
              )
            }
            if (fila.estado === 'enviando') {
              return (
                <Button size="small" disabled loading>
                  Enviando
                </Button>
              )
            }
            if (
              fila.estado === 'confirmado' ||
              fila.estado === 'no_asistira' ||
              fila.estado === 'reprogramar'
            ) {
              return (
                <Tooltip title="El paciente ya respondió este recordatorio">
                  <Button size="small" disabled>
                    Respondió
                  </Button>
                </Tooltip>
              )
            }
            if (fila.estado === 'enviado') {
              return (
                <Popconfirm
                  title="Este recordatorio ya se envió"
                  description="¿Quieres reenviarlo al paciente?"
                  okText="Sí, reenviar"
                  cancelText="Cancelar"
                  onConfirm={() =>
                    enviarUno.mutate({ id: fila.atencion_id, forzar: true })
                  }
                >
                  <Button size="small" loading={cargando}>
                    Reenviar
                  </Button>
                </Popconfirm>
              )
            }
            return (
              <Button
                size="small"
                type="primary"
                icon={<SendOutlined />}
                loading={cargando}
                onClick={() =>
                  enviarUno.mutate({ id: fila.atencion_id, forzar: false })
                }
              >
                Enviar
              </Button>
            )
          },
        },
      ]
    : []

  const resumenDatos = data?.resumen
  const hayCitas = (data?.total ?? 0) > 0

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Space wrap style={{ justifyContent: 'space-between', width: '100%' }}>
        <div>
          <Typography.Title level={3} style={{ marginBottom: 0 }}>
            Recordatorios de citas
          </Typography.Title>
          <Typography.Text type="secondary">
            Mensajes de WhatsApp un día antes para confirmar asistencia y aviso diario al administrador.
          </Typography.Text>
        </div>
        <Space wrap>
          <DatePicker
            allowClear={false}
            value={dayjs(fecha)}
            onChange={(valor: Dayjs | null) => valor && setFecha(valor.format('YYYY-MM-DD'))}
            format="DD/MM/YYYY"
          />
          <Button onClick={() => setFecha(fechaLocal(new Date()))}>Hoy</Button>
          <Button type="primary" ghost onClick={() => setFecha(manana())}>
            Mañana
          </Button>
          <Tooltip title="Actualizar la lista">
            <Button icon={<ReloadOutlined />} loading={isFetching} onClick={() => refetch()} />
          </Tooltip>
        </Space>
      </Space>

      <Alert
        type="info"
        showIcon
        icon={<BellOutlined />}
        message={`Citas del ${formatoFecha(fecha)}`}
        description={
          'n8n envía los recordatorios todos los días a las 4:00 p.m. y luego el resumen al administrador. ' +
          'El paciente responde 1 (sí asistiré), 2 (no podré) o 3 (cambiar fecha u hora); la respuesta se ' +
          'registra aquí y, si confirma, la cita pasa a confirmada. Usa el botón Enviar de cada fila para ' +
          'mandar solo una cita, o «Enviar a todos los pendientes» para las que faltan.'
        }
      />

      <Row gutter={[16, 16]}>
        <Col xs={12} sm={8} md={4}>
          <Card size="small">
            <Statistic title="Citas" value={data?.total ?? 0} prefix={<ClockCircleOutlined />} />
          </Card>
        </Col>
        <Col xs={12} sm={8} md={4}>
          <Card size="small">
            <Statistic
              title="Sin respuesta"
              value={resumenDatos?.enviados ?? 0}
              prefix={<SendOutlined />}
              valueStyle={{ color: '#1677ff' }}
            />
          </Card>
        </Col>
        <Col xs={12} sm={8} md={4}>
          <Card size="small">
            <Statistic
              title="Confirmaron"
              value={resumenDatos?.confirmados ?? 0}
              prefix={<CheckCircleOutlined />}
              valueStyle={{ color: '#389e0d' }}
            />
          </Card>
        </Col>
        <Col xs={12} sm={8} md={4}>
          <Card size="small">
            <Statistic
              title="No asistirán"
              value={resumenDatos?.no_asistiran ?? 0}
              prefix={<CloseCircleOutlined />}
              valueStyle={{ color: '#cf1322' }}
            />
          </Card>
        </Col>
        <Col xs={12} sm={8} md={4}>
          <Card size="small">
            <Statistic
              title="Reprogramar"
              value={resumenDatos?.reprogramar ?? 0}
              prefix={<SyncOutlined />}
              valueStyle={{ color: '#d46b08' }}
            />
          </Card>
        </Col>
        <Col xs={12} sm={8} md={4}>
          <Card size="small">
            <Statistic
              title="Sin teléfono"
              value={resumenDatos?.sin_telefono ?? 0}
              valueStyle={{ color: '#8c8c8c' }}
            />
          </Card>
        </Col>
      </Row>

      <Space wrap>
        <Popconfirm
          title="¿Enviar los recordatorios?"
          description={`Se enviará un WhatsApp a todas las citas pendientes del ${formatoFecha(fecha)}. No se reenvía a quien ya recibió o respondió. Para mandar solo una, usa el botón Enviar de esa fila.`}
          okText="Sí, enviar"
          cancelText="Cancelar"
          onConfirm={() => enviar.mutate()}
          disabled={!esAdmin || !hayCitas}
        >
          <Button
            type="primary"
            icon={<SendOutlined />}
            loading={enviar.isPending}
            disabled={!esAdmin || !hayCitas}
          >
            Enviar a todos los pendientes
          </Button>
        </Popconfirm>
        <Popconfirm
          title="¿Enviar el resumen al administrador?"
          description={`Se enviará por WhatsApp el detalle de las ${data?.total ?? 0} cita(s) de ${formatoFecha(fecha)}.`}
          okText="Sí, enviar"
          cancelText="Cancelar"
          onConfirm={() => resumen.mutate()}
          disabled={!esAdmin}
        >
          <Button icon={<BellOutlined />} loading={resumen.isPending} disabled={!esAdmin}>
            Enviar resumen al admin
          </Button>
        </Popconfirm>
        {!esAdmin && (
          <Typography.Text type="secondary">
            Solo el administrador puede disparar los envíos.
          </Typography.Text>
        )}
      </Space>

      <Table<CitaRecordatorio>
        rowKey="atencion_id"
        loading={isPending}
        columns={[...columnas, ...columnasAcciones]}
        dataSource={data?.citas ?? []}
        pagination={false}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: 'No hay citas para esta fecha.' }}
      />
    </Space>
  )
}
