import {
  CheckCircleFilled,
  CreditCardOutlined,
  SafetyCertificateOutlined,
  SyncOutlined,
} from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Col,
  Collapse,
  Descriptions,
  Empty,
  Modal,
  Popconfirm,
  Row,
  Segmented,
  Select,
  Space,
  Spin,
  Table,
  Tag,
  Typography,
  message,
} from 'antd'
import type { TableProps } from 'antd'
import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'

import { ApiError } from '../api/cliente'
import { obtenerUsuarioActual } from '../api/auth'
import {
  abrirPortalPago,
  activarSuscripcionManual,
  cambiarPlan,
  iniciarCheckout,
  listarFacturasSuscripcion,
  listarPlanes,
  listarSaldosCredito,
  obtenerAcceso,
  obtenerSuscripcionActual,
  previsualizarCambioPlan,
  type Ciclo,
  type ConflictoLimites,
  type EstadoSuscripcion,
  type FacturaSuscripcion,
  type PreviewCambio,
} from '../api/suscripciones'

type DatosCambio = { plan: number; ciclo: Ciclo; sedesConservar?: number[] }

const COLOR_ESTADO: Record<EstadoSuscripcion, string> = {
  prueba: 'blue',
  activa: 'green',
  morosa: 'orange',
  vencida: 'red',
  cancelada: 'default',
}

const ETIQUETA_ESTADO: Record<EstadoSuscripcion, string> = {
  prueba: 'En prueba',
  activa: 'Activa',
  morosa: 'Pago pendiente',
  vencida: 'Vencida',
  cancelada: 'Cancelada',
}

const usd = (valor: string | number) =>
  new Intl.NumberFormat('es-HN', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 2,
  }).format(Number(valor))

const dinero = (valor: string | number, moneda: string) =>
  new Intl.NumberFormat('es-HN', {
    style: 'currency',
    currency: moneda || 'USD',
    minimumFractionDigits: 2,
  }).format(Number(valor))

const fecha = (valor: string | null) => {
  if (!valor) return '—'
  const partes = valor.split('-')
  if (partes.length !== 3) return valor
  const d = new Date(Number(partes[0]), Number(partes[1]) - 1, Number(partes[2]))
  return d.toLocaleDateString('es-HN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  })
}

const tokens = (valor: number) =>
  valor === 0 ? 'Sin límite' : `${valor.toLocaleString('es-HN')} tokens/mes`

const almacenamiento = (bytes: number) =>
  `${(bytes / 1024 ** 3).toLocaleString('es-HN', {
    maximumFractionDigits: 2,
  })} GB`

export default function Suscripcion() {
  const cliente = useQueryClient()
  const navegar = useNavigate()
  const [parametros, setParametros] = useSearchParams()
  const [ciclo, setCiclo] = useState<Ciclo>('mensual')
  const [planManual, setPlanManual] = useState<number | null>(null)
  const [cicloManual, setCicloManual] = useState<Ciclo>('mensual')
  const [cambio, setCambio] = useState<DatosCambio | null>(null)
  const [preview, setPreview] = useState<PreviewCambio | null>(null)
  const [reconciliacion, setReconciliacion] = useState<{
    cambio: DatosCambio
    sedes: NonNullable<ConflictoLimites['sedes']>
    usuarios?: ConflictoLimites['usuarios']
  } | null>(null)
  const [conflictoAlmacenamiento, setConflictoAlmacenamiento] = useState<
    NonNullable<ConflictoLimites['almacenamiento']> | null
  >(null)
  const [sedesSeleccionadas, setSedesSeleccionadas] = useState<number[]>([])

  const { data: me } = useQuery({
    queryKey: ['me'],
    queryFn: obtenerUsuarioActual,
  })
  const esAdmin = me?.es_admin === true

  const { data: suscripcion, isPending } = useQuery({
    queryKey: ['suscripcion'],
    queryFn: obtenerSuscripcionActual,
  })

  const { data: acceso } = useQuery({
    queryKey: ['acceso'],
    queryFn: obtenerAcceso,
    enabled: Boolean(me),
  })

  const { data: planes } = useQuery({
    queryKey: ['suscripcion', 'planes'],
    queryFn: listarPlanes,
  })

  const { data: facturas } = useQuery({
    queryKey: ['suscripcion', 'facturas'],
    queryFn: listarFacturasSuscripcion,
    enabled: esAdmin,
  })

  const { data: creditos } = useQuery({
    queryKey: ['suscripcion', 'credito'],
    queryFn: listarSaldosCredito,
    enabled: esAdmin && Boolean(suscripcion?.puede_cambiar),
  })

  useEffect(() => {
    const pago = parametros.get('pago')
    if (!pago) return
    if (pago === 'exito') {
      message.success('Pago recibido. La suscripción se activará en unos segundos.')
      cliente.invalidateQueries({ queryKey: ['suscripcion'] })
      cliente.invalidateQueries({ queryKey: ['acceso'] })
    } else if (pago === 'cancelado') {
      message.info('El pago se canceló; no se realizó ningún cobro.')
    }
    const copia = new URLSearchParams(parametros)
    copia.delete('pago')
    setParametros(copia, { replace: true })
  }, [parametros, setParametros, cliente])

  function manejarErrorCambio(e: unknown, variables: DatosCambio) {
    if (e instanceof ApiError && e.status === 409) {
      const datos = e.datos as ConflictoLimites | null
      if (datos?.codigo === 'limites_excedidos' && datos.almacenamiento) {
        setConflictoAlmacenamiento(datos.almacenamiento)
        return
      }
      if (datos?.codigo === 'limites_excedidos' && datos.sedes?.opciones?.length) {
        setReconciliacion({
          cambio: variables,
          sedes: datos.sedes,
          usuarios: datos.usuarios,
        })
        setSedesSeleccionadas(datos.sedes.seleccionadas ?? [])
        return
      }
    }
    message.error(
      e instanceof ApiError ? e.message : 'No se pudo cambiar el plan.',
    )
  }

  function confirmarReconciliacion() {
    if (!reconciliacion) return
    if (reconciliacion.usuarios) {
      message.warning(
        'Primero desactiva los usuarios excedentes en Personal y vuelve a intentar.',
      )
      return
    }
    if (sedesSeleccionadas.length !== reconciliacion.sedes.limite) {
      message.warning(
        `Selecciona exactamente ${reconciliacion.sedes.limite} sede(s) para conservar.`,
      )
      return
    }
    const datos = {
      ...reconciliacion.cambio,
      sedesConservar: sedesSeleccionadas,
    }
    setReconciliacion(null)
    previsualizar.mutate(datos)
  }

  function cambiarSeleccionSedes(valores: (string | number)[]) {
    const ids = valores.map(Number)
    if (reconciliacion && ids.length > reconciliacion.sedes.limite) {
      message.warning(
        `Puedes conservar como máximo ${reconciliacion.sedes.limite} sede(s).`,
      )
      return
    }
    setSedesSeleccionadas(ids)
  }

  const pagar = useMutation({
    mutationFn: ({ plan, ciclo }: { plan: number; ciclo: Ciclo }) =>
      iniciarCheckout(plan, ciclo),
    onSuccess: (respuesta) => {
      if (respuesta.url) {
        window.location.href = respuesta.url
        return
      }
      message.info(
        respuesta.detail ??
          'La pasarela está en modo manual. Un administrador debe activar la suscripción.',
      )
    },
    onError: (e) =>
      message.error(
        e instanceof ApiError ? e.message : 'No se pudo iniciar el pago.',
      ),
  })

  const previsualizar = useMutation({
    mutationFn: ({ plan, ciclo, sedesConservar }: DatosCambio) =>
      previsualizarCambioPlan(plan, ciclo, sedesConservar),
    onSuccess: (datos, variables) => {
      setPreview(datos)
      setCambio(variables)
    },
    onError: (e, variables) => manejarErrorCambio(e, variables),
  })

  const confirmarCambio = useMutation({
    mutationFn: ({ plan, ciclo, sedesConservar }: DatosCambio) =>
      cambiarPlan(plan, ciclo, sedesConservar),
    onSuccess: () => {
      message.success(
        'Plan actualizado. El prorrateo se cobró automáticamente y los días no usados quedaron como crédito.',
      )
      setCambio(null)
      setPreview(null)
      setReconciliacion(null)
      cliente.invalidateQueries({ queryKey: ['suscripcion'] })
      cliente.invalidateQueries({ queryKey: ['suscripcion', 'credito'] })
      cliente.invalidateQueries({ queryKey: ['suscripcion', 'facturas'] })
      cliente.invalidateQueries({ queryKey: ['acceso'] })
      cliente.invalidateQueries({ queryKey: ['sedes'] })
    },
    onError: (e, variables) => manejarErrorCambio(e, variables),
  })

  const portal = useMutation({
    mutationFn: abrirPortalPago,
    onSuccess: ({ url }) => {
      window.location.href = url
    },
    onError: (e) =>
      message.error(
        e instanceof ApiError ? e.message : 'No se pudo abrir el portal de pago.',
      ),
  })

  const activar = useMutation({
    mutationFn: ({ plan, ciclo }: { plan: number; ciclo: Ciclo }) =>
      activarSuscripcionManual(plan, ciclo),
    onSuccess: () => {
      message.success('Suscripción activada manualmente.')
      cliente.invalidateQueries({ queryKey: ['suscripcion'] })
      cliente.invalidateQueries({ queryKey: ['acceso'] })
    },
    onError: (e) =>
      message.error(
        e instanceof ApiError ? e.message : 'No se pudo activar la suscripción.',
      ),
  })

  if (isPending) return <Spin />

  if (!suscripcion) {
    return (
      <Alert
        type="error"
        showIcon
        message="No hay una organización configurada"
        description="Crea la organización y una sede antes de gestionar la suscripción."
      />
    )
  }

  const estado = suscripcion.estado_efectivo
  const ocupado =
    pagar.isPending || previsualizar.isPending || confirmarCambio.isPending
  const saldosCredito = creditos?.saldos ?? []
  const excedeSedes = Boolean(
    acceso?.limites.sedes && acceso.uso.sedes > acceso.limites.sedes,
  )
  const excedeUsuarios = Boolean(
    acceso?.limites.usuarios && acceso.uso.usuarios > acceso.limites.usuarios,
  )
  const aviso =
    estado === 'vencida' || !suscripcion.acceso_permitido
      ? {
          tipo: 'error' as const,
          mensaje: 'La suscripción venció',
          detalle:
            'El acceso quedó en solo lectura. Realiza el pago para reactivar el sistema.',
        }
      : estado === 'morosa'
        ? {
            tipo: 'warning' as const,
            mensaje: 'No se pudo cobrar la suscripción',
            detalle: `Vence el ${fecha(suscripcion.periodo_fin)} y quedan ${suscripcion.dias_restantes ?? 0} días de gracia. Actualiza el método de pago para evitar el bloqueo.`,
          }
        : estado === 'prueba'
          ? {
              tipo: 'info' as const,
              mensaje: 'Periodo de prueba',
              detalle: `Tu prueba termina el ${fecha(suscripcion.prueba_hasta)}. Quedan ${Math.max(suscripcion.dias_restantes ?? 0, 0)} días.`,
            }
          : estado === 'cancelada'
            ? {
                tipo: 'warning' as const,
                mensaje: 'Suscripción cancelada',
                detalle: `Mantienes acceso hasta el ${fecha(suscripcion.periodo_fin)}.`,
              }
            : null

  const columnasFacturas: TableProps<FacturaSuscripcion>['columns'] = [
    { title: 'Factura', dataIndex: 'numero', key: 'numero' },
    {
      title: 'Periodo',
      key: 'periodo',
      render: (_, factura) =>
        `${fecha(factura.periodo_inicio)} → ${fecha(factura.periodo_fin)}`,
    },
    {
      title: 'Total',
      dataIndex: 'total',
      key: 'total',
      align: 'right',
      render: (valor: string, factura) =>
        `US$ ${Number(valor).toFixed(2)} ${factura.moneda}`,
    },
    {
      title: 'Estado',
      dataIndex: 'estado',
      key: 'estado',
      render: (valor: FacturaSuscripcion['estado'], factura) => (
        <Tag color={valor === 'pagada' ? 'green' : valor === 'fallida' ? 'red' : 'default'}>
          {factura.estado_nombre}
        </Tag>
      ),
    },
    {
      title: 'Emitida',
      dataIndex: 'creada',
      key: 'creada',
      render: (valor: string) => new Date(valor).toLocaleDateString('es-HN'),
    },
  ]

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Card>
        <Space style={{ width: '100%', justifyContent: 'space-between' }} align="start" wrap>
          <div>
            <Typography.Title level={4} style={{ margin: 0 }}>
              Suscripción
            </Typography.Title>
            <Typography.Text type="secondary">
              Plan de {suscripcion.organizacion_nombre}. Los cobros los procesa la
              pasarela; las tarjetas nunca pasan por este sistema.
            </Typography.Text>
          </div>
          <Tag color={COLOR_ESTADO[estado]}>{ETIQUETA_ESTADO[estado]}</Tag>
        </Space>

        {me?.es_superusuario && (
          <Alert
            style={{ marginTop: 16 }}
            type="info"
            showIcon
            message="Sesión de soporte (superusuario)"
            description="Los superusuarios ven todos los módulos y no les aplican los límites del plan. Para probar el gating, usá un usuario con rol admin que no sea superusuario."
          />
        )}

        {(excedeSedes || excedeUsuarios) && (
          <Alert
            style={{ marginTop: 16 }}
            type="warning"
            showIcon
            message="Tienes más recursos de los que permite el plan"
            description={
              [
                excedeSedes
                  ? `Sedes activas: ${acceso?.uso.sedes}/${acceso?.limites.sedes}`
                  : null,
                excedeUsuarios
                  ? `Usuarios: ${acceso?.uso.usuarios}/${acceso?.limites.usuarios}`
                  : null,
              ]
                .filter(Boolean)
                .join(' · ') +
              '. Para bajar de plan, desactiva los excedentes primero; el sistema no borra datos automáticamente.'
            }
            action={
              <Space>
                <Button size="small" onClick={() => navegar('/sedes')}>
                  Sedes
                </Button>
                <Button size="small" onClick={() => navegar('/personal')}>
                  Personal
                </Button>
              </Space>
            }
          />
        )}

        {aviso && (
          <Alert
            style={{ marginTop: 16 }}
            type={aviso.tipo}
            showIcon
            message={aviso.mensaje}
            description={aviso.detalle}
            action={
              esAdmin && suscripcion.pasarela === 'paddle' ? (
                <Button size="small" onClick={() => portal.mutate()} loading={portal.isPending}>
                  Actualizar tarjeta
                </Button>
              ) : undefined
            }
          />
        )}

        <Descriptions style={{ marginTop: 16 }} column={{ xs: 1, sm: 2, lg: 4 }} size="small">
          <Descriptions.Item label="Plan">
            {suscripcion.plan?.nombre ?? 'Sin plan (prueba)'}
          </Descriptions.Item>
          <Descriptions.Item label="Periodo actual">
            {fecha(suscripcion.periodo_inicio)} → {fecha(suscripcion.periodo_fin)}
          </Descriptions.Item>
          <Descriptions.Item label="Prueba hasta">
            {fecha(suscripcion.prueba_hasta)}
          </Descriptions.Item>
          <Descriptions.Item label="Método de pago">
            {suscripcion.tarjeta_ultimos4
              ? `${suscripcion.tarjeta_marca} •••• ${suscripcion.tarjeta_ultimos4}`
              : 'Sin tarjeta registrada'}
          </Descriptions.Item>
          <Descriptions.Item label="Crédito a favor">
            {saldosCredito.length
              ? saldosCredito
                  .map((saldo) => dinero(saldo.disponible, saldo.moneda))
                  .join(' · ')
              : '—'}
          </Descriptions.Item>
          <Descriptions.Item label="Sedes">
            {acceso ? `${acceso.uso.sedes} / ${acceso.limites.sedes || 'sin límite'}` : '—'}
          </Descriptions.Item>
          <Descriptions.Item label="Usuarios">
            {acceso
              ? `${acceso.uso.usuarios} / ${acceso.limites.usuarios || 'sin límite'}`
              : '—'}
          </Descriptions.Item>
          <Descriptions.Item label="Almacenamiento">
            {acceso
              ? `${almacenamiento(acceso.uso.almacenamiento_bytes ?? 0)} / ${
                  acceso.limites.almacenamiento_gb
                    ? `${acceso.limites.almacenamiento_gb} GB`
                    : 'sin límite'
                }`
              : '—'}
          </Descriptions.Item>
        </Descriptions>

        {esAdmin && suscripcion.pasarela === 'paddle' && (
          <Space style={{ marginTop: 8 }} wrap>
            <Button
              icon={<CreditCardOutlined />}
              onClick={() => portal.mutate()}
              loading={portal.isPending}
            >
              Administrar pago y cancelación
            </Button>
            <Typography.Text type="secondary">
              Paddle gestiona la tarjeta, las facturas y los reintentos de cobro.
            </Typography.Text>
          </Space>
        )}
      </Card>

      <Card
        title="Planes disponibles"
        extra={
          <Segmented<Ciclo>
            value={ciclo}
            onChange={setCiclo}
            options={[
              { value: 'mensual', label: 'Mensual' },
              { value: 'anual', label: 'Anual' },
            ]}
          />
        }
      >
        <Row gutter={[16, 16]}>
          {(planes ?? []).map((plan) => {
            const precio = ciclo === 'anual' ? plan.precio_anual : plan.precio_mensual
            const esActual =
              suscripcion.plan?.id === plan.id && suscripcion.ciclo_actual === ciclo
            return (
              <Col xs={24} md={12} xl={8} key={plan.id}>
                <Card
                  size="small"
                  style={{ height: '100%' }}
                  title={
                    <Space>
                      {plan.nombre}
                      {esActual && <Tag color="green">Plan actual</Tag>}
                    </Space>
                  }
                >
                  <Typography.Title level={3} style={{ marginTop: 0 }}>
                    {usd(precio)}
                    <Typography.Text type="secondary" style={{ fontSize: 14 }}>
                      {ciclo === 'anual' ? ' / año' : ' / mes'}
                    </Typography.Text>
                  </Typography.Title>
                  <Typography.Paragraph type="secondary">
                    {plan.descripcion}
                  </Typography.Paragraph>
                  <Space direction="vertical" size={4} style={{ width: '100%' }}>
                    {plan.caracteristicas.map((caracteristica) => (
                      <Typography.Text key={caracteristica}>
                        <CheckCircleFilled style={{ color: '#04a17f', marginRight: 8 }} />
                        {caracteristica}
                      </Typography.Text>
                    ))}
                    <Typography.Text type="secondary">
                      Límites: {plan.limite_sedes} sedes · {plan.limite_usuarios}{' '}
                      usuarios · {tokens(plan.limite_tokens_llm)} ·{' '}
                      {plan.limite_almacenamiento_gb
                        ? `${plan.limite_almacenamiento_gb} GB de almacenamiento`
                        : 'almacenamiento sin límite'}
                    </Typography.Text>
                    {plan.modulos_detalle.length > 0 && (
                      <Typography.Text type="secondary">
                        Módulos: {plan.modulos_detalle.map((m) => m.nombre).join(' · ')}
                      </Typography.Text>
                    )}
                  </Space>
                  {esAdmin && (
                    <Button
                      type={esActual ? 'default' : 'primary'}
                      block
                      style={{ marginTop: 16 }}
                      disabled={esActual || ocupado}
                      loading={
                        (pagar.isPending && pagar.variables?.plan === plan.id) ||
                        (previsualizar.isPending &&
                          previsualizar.variables?.plan === plan.id)
                      }
                      onClick={() => {
                        if (suscripcion.puede_cambiar) {
                          previsualizar.mutate({ plan: plan.id, ciclo })
                        } else {
                          pagar.mutate({ plan: plan.id, ciclo })
                        }
                      }}
                    >
                      {esActual
                        ? 'Plan actual'
                        : suscripcion.puede_cambiar
                          ? 'Cambiar a este plan'
                          : ciclo === 'anual'
                            ? 'Pagar anual'
                            : 'Pagar mensual'}
                    </Button>
                  )}
                </Card>
              </Col>
            )
          })}
        </Row>
        <Typography.Paragraph type="secondary" style={{ marginTop: 16, marginBottom: 0 }}>
          <SafetyCertificateOutlined style={{ marginRight: 8 }} />
          El pago se completa en el checkout seguro de la pasarela (Paddle), que emite
          la factura y gestiona los impuestos. El ERP nunca almacena el número de tarjeta.
        </Typography.Paragraph>
      </Card>

      {esAdmin && (
        <Card title="Facturas">
          <Table<FacturaSuscripcion>
            rowKey="id"
            columns={columnasFacturas}
            dataSource={facturas}
            pagination={false}
            scroll={{ x: 'max-content' }}
            locale={{ emptyText: 'Todavía no hay facturas.' }}
          />
        </Card>
      )}

      {esAdmin && (
        <Collapse
          items={[
            {
              key: 'manual',
              label: 'Activación manual (soporte o demostración)',
              children: (
                <Space direction="vertical" style={{ width: '100%' }}>
                  <Alert
                    type="warning"
                    showIcon
                    message="No genera cobro real"
                    description="Usa esta opción solo mientras la cuenta de Paddle está en revisión o para una demostración. Registra una factura pagada de referencia."
                  />
                  <Space wrap>
                    <Select
                      style={{ minWidth: 200 }}
                      placeholder="Plan"
                      value={planManual ?? undefined}
                      onChange={setPlanManual}
                      options={(planes ?? []).map((plan) => ({
                        value: plan.id,
                        label: plan.nombre,
                      }))}
                    />
                    <Select<Ciclo>
                      style={{ width: 130 }}
                      value={cicloManual}
                      onChange={setCicloManual}
                      options={[
                        { value: 'mensual', label: 'Mensual' },
                        { value: 'anual', label: 'Anual' },
                      ]}
                    />
                    <Popconfirm
                      title="¿Activar la suscripción sin cobro?"
                      okText="Sí, activar"
                      cancelText="Cancelar"
                      onConfirm={() => {
                        if (!planManual) {
                          message.warning('Selecciona un plan.')
                          return
                        }
                        activar.mutate({ plan: planManual, ciclo: cicloManual })
                      }}
                    >
                      <Button
                        icon={<SyncOutlined />}
                        loading={activar.isPending}
                        disabled={!planManual}
                      >
                        Activar manualmente
                      </Button>
                    </Popconfirm>
                  </Space>
                </Space>
              ),
            },
          ]}
        />
      )}

      <Modal
        title="Elige las sedes que se mantendrán activas"
        open={Boolean(reconciliacion)}
        onCancel={() => setReconciliacion(null)}
        onOk={confirmarReconciliacion}
        okText="Continuar"
        cancelText="Cancelar"
        okButtonProps={{
          disabled:
            Boolean(reconciliacion?.usuarios) ||
            sedesSeleccionadas.length !== reconciliacion?.sedes.limite,
        }}
        destroyOnHidden
      >
        {reconciliacion && (
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            <Alert
              type="warning"
              showIcon
              message={`El plan permite ${reconciliacion.sedes.limite} sede(s) activa(s) y tienes ${reconciliacion.sedes.uso}`}
              description="Las sedes que no marques quedarán inactivas. No se borran: pacientes, citas e historial se conservan."
            />
            {reconciliacion.usuarios && (
              <Alert
                type="error"
                showIcon
                message={`También hay usuarios excedentes: ${reconciliacion.usuarios.uso}/${reconciliacion.usuarios.limite}`}
                description="Desactiva usuarios en Personal antes de continuar. El cambio de plan no se aplicará hasta que estén dentro del límite."
                action={
                  <Button
                    size="small"
                    onClick={() => {
                      setReconciliacion(null)
                      navegar('/personal')
                    }}
                  >
                    Ir a Personal
                  </Button>
                }
              />
            )}
            <Checkbox.Group
              value={sedesSeleccionadas}
              onChange={cambiarSeleccionSedes}
              style={{ display: 'flex', flexDirection: 'column', gap: 8 }}
            >
              {reconciliacion.sedes.opciones.map((sede) => (
                <Checkbox key={sede.id} value={sede.id}>
                  {sede.nombre}
                </Checkbox>
              ))}
            </Checkbox.Group>
            <Typography.Text type="secondary">
              Seleccionadas {sedesSeleccionadas.length} de{' '}
              {reconciliacion.sedes.limite}.
            </Typography.Text>
          </Space>
        )}
      </Modal>

      <Modal
        title="No hay espacio suficiente para bajar de plan"
        open={Boolean(conflictoAlmacenamiento)}
        onCancel={() => setConflictoAlmacenamiento(null)}
        footer={[
          <Button
            key="docs"
            onClick={() => {
              setConflictoAlmacenamiento(null)
              navegar('/documentos')
            }}
          >
            Ir a Documentos
          </Button>,
          <Button
            key="ok"
            type="primary"
            onClick={() => setConflictoAlmacenamiento(null)}
          >
            Entendido
          </Button>,
        ]}
        destroyOnHidden
      >
        {conflictoAlmacenamiento && (
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            <Alert
              type="warning"
              showIcon
              message={`El plan nuevo incluye ${conflictoAlmacenamiento.limite_gb} GB y tienes ${almacenamiento(
                conflictoAlmacenamiento.uso_bytes,
              )} en documentos`}
              description="Elimina documentos en el módulo Documentos o elige un plan con más espacio. La bajada no se aplicará hasta que el uso quede dentro del límite."
            />
          </Space>
        )}
      </Modal>

      <Modal
        title="Confirmar cambio de plan"
        open={Boolean(cambio && preview)}
        onCancel={() => {
          setCambio(null)
          setPreview(null)
        }}
        onOk={() => cambio && confirmarCambio.mutate(cambio)}
        okText="Confirmar y cobrar"
        cancelText="Cancelar"
        confirmLoading={confirmarCambio.isPending}
        destroyOnHidden
      >
        {preview && (
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            {cambio?.sedesConservar?.length ? (
              <Alert
                type="warning"
                showIcon
                message={`Se conservarán ${cambio.sedesConservar.length} sede(s)`}
                description="Las sedes que no seleccionaste quedarán inactivas al confirmar. No se borran: sus pacientes, citas e historial se conservan."
              />
            ) : null}
            {preview.sin_cobro ? (
              <Alert
                type="success"
                showIcon
                message="Estás en periodo de prueba: el cambio no genera cobro"
                description="El nuevo plan se aplica desde ahora y el primer cobro será cuando termine la prueba."
              />
            ) : (
              <Alert
                type="info"
                showIcon
                message="Se cobra automáticamente el prorrateo"
                description="Paddle descuenta los días no usados del plan actual. Si el crédito supera el cobro, el sobrante queda como saldo a favor y se aplica a las próximas facturas."
              />
            )}
            <Descriptions bordered size="small" column={1}>
              {!preview.sin_cobro && (
                <>
                  <Descriptions.Item label="Cobro inmediato">
                    {dinero(preview.monto_a_pagar, preview.moneda)}
                  </Descriptions.Item>
                  <Descriptions.Item label="Crédito por días no usados">
                    −{dinero(preview.credito_aplicado, preview.moneda)}
                  </Descriptions.Item>
                  <Descriptions.Item label="Total antes del crédito">
                    {dinero(preview.total_inmediato, preview.moneda)}
                  </Descriptions.Item>
                  <Descriptions.Item label="Crédito que queda a favor">
                    {dinero(preview.credito_generado, preview.moneda)}
                  </Descriptions.Item>
                </>
              )}
              <Descriptions.Item label="Próxima renovación">
                {dinero(preview.renovacion_total, preview.moneda)}
              </Descriptions.Item>
            </Descriptions>
          </Space>
        )}
      </Modal>

      {!esAdmin && (
        <Empty description="Solo el administrador puede gestionar el pago." />
      )}
    </Space>
  )
}
