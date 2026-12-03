import { useQuery } from '@tanstack/react-query'
import { Alert, Card, Col, Progress, Row, Space, Statistic, Tag, Typography, theme } from 'antd'

import { obtenerConsumoIA, type ConsumoIA as DatosConsumo } from '../api/agente'

const formatoNumero = (valor: number) => valor.toLocaleString('es-HN')

const fechaCorta = (iso: string) =>
  new Date(iso).toLocaleDateString('es-HN', { day: '2-digit', month: '2-digit', year: 'numeric' })

const etiquetaEstado: Record<DatosConsumo['estado'], string> = {
  verde: 'Saludable',
  naranja: 'Cerca del límite',
  rojo: 'Límite alcanzado',
  sin_limite: 'Sin límite configurado',
}

const colorEstado: Record<DatosConsumo['estado'], 'success' | 'warning' | 'error' | 'default'> = {
  verde: 'success',
  naranja: 'warning',
  rojo: 'error',
  sin_limite: 'default',
}

type Props = {
  esAdmin: boolean
}

/**
 * Indicador del consumo mensual de IA. El límite se comparte entre el agente
 * de WhatsApp y el asistente interno, por eso se muestra el total y el desglose.
 */
export default function ConsumoIA({ esAdmin }: Props) {
  const { token } = theme.useToken()
  const { data, isPending } = useQuery({
    queryKey: ['consumo-ia'],
    queryFn: obtenerConsumoIA,
    refetchInterval: 60_000,
  })

  if (isPending || !data) {
    return <Card title="Salud de la IA" loading />
  }

  const colorBarra =
    data.estado === 'rojo'
      ? token.colorError
      : data.estado === 'naranja'
        ? token.colorWarning
        : data.estado === 'verde'
          ? token.colorSuccess
          : token.colorPrimary

  const origenes = data.origenes.filter(
    (origen) => origen.clave !== 'otro' || origen.tokens > 0,
  )

  return (
    <Card
      title="Salud de la IA"
      extra={<Tag color={colorEstado[data.estado]}>{etiquetaEstado[data.estado]}</Tag>}
    >
      <Row gutter={[24, 16]} align="middle">
        <Col xs={24} md={8}>
          {data.limite_tokens > 0 ? (
            <Progress
              type="dashboard"
              percent={Math.min(data.porcentaje_usado, 100)}
              strokeColor={colorBarra}
              trailColor={token.colorFillSecondary}
              format={() => `${data.porcentaje_usado.toFixed(1)}%`}
            />
          ) : (
            <Statistic
              title="Tokens usados este mes"
              value={formatoNumero(data.tokens_usados)}
            />
          )}
          <Typography.Text type="secondary" style={{ display: 'block', textAlign: 'center' }}>
            {data.limite_tokens > 0
              ? `Límite del periodo: ${formatoNumero(data.limite_tokens)} tokens`
              : 'Configura un límite de tokens en la organización'}
          </Typography.Text>
          {data.limite_tokens > 0 && data.periodo_meses > 1 && (
            <Typography.Text type="secondary" style={{ display: 'block', textAlign: 'center', fontSize: 12 }}>
              {formatoNumero(data.limite_tokens_mensual)} tokens/mes ×{' '}
              {data.periodo_meses} meses
            </Typography.Text>
          )}
          {data.periodo_fin ? (
            <Typography.Text type="secondary" style={{ display: 'block', textAlign: 'center', fontSize: 12 }}>
              Del {fechaCorta(data.periodo_inicio)} al {fechaCorta(data.periodo_fin)}
            </Typography.Text>
          ) : (
            <Typography.Text type="secondary" style={{ display: 'block', textAlign: 'center', fontSize: 12 }}>
              Desde el {fechaCorta(data.periodo_inicio)}
            </Typography.Text>
          )}
        </Col>

        <Col xs={24} md={16}>
          {data.bloqueado && (
            <Alert
              type="error"
              showIcon
              style={{ marginBottom: 12 }}
              message="El servicio de IA está bloqueado"
              description="Un administrador bloqueó el consumo. El ERP sigue funcionando sin IA."
            />
          )}

          {data.limite_tokens > 0 && (
            <Space size="large" wrap style={{ marginBottom: 12 }}>
              <Statistic
                title="Usados"
                value={formatoNumero(data.tokens_usados)}
                suffix={`/ ${formatoNumero(data.limite_tokens)}`}
              />
              <Statistic
                title="Restantes"
                value={formatoNumero(data.tokens_restantes)}
                valueStyle={{ color: colorBarra }}
              />
              {esAdmin && (
                <Statistic
                  title="Costo estimado"
                  value={data.costo_estimado.toFixed(4)}
                  suffix={data.moneda}
                />
              )}
            </Space>
          )}

          {origenes.map((origen) => (
            <div key={origen.clave} style={{ marginBottom: 10 }}>
              <Space style={{ width: '100%', justifyContent: 'space-between' }}>
                <Typography.Text>{origen.nombre}</Typography.Text>
                <Typography.Text type="secondary">
                  {formatoNumero(origen.tokens)} tokens
                  {data.limite_tokens > 0 ? ` · ${origen.porcentaje.toFixed(1)}%` : ''}
                </Typography.Text>
              </Space>
              <Progress
                percent={
                  data.limite_tokens > 0
                    ? Math.min(origen.porcentaje, 100)
                    : data.tokens_usados > 0
                      ? (origen.tokens * 100) / data.tokens_usados
                      : 0
                }
                showInfo={false}
                strokeColor={colorBarra}
                trailColor={token.colorFillSecondary}
                size="small"
              />
            </div>
          ))}
        </Col>
      </Row>

      <Typography.Text type="secondary" style={{ display: 'block', marginTop: 8 }}>
        Los tokens del agente de WhatsApp y del asistente IA comparten el mismo
        límite. El consumo se reinicia cuando se renueva la suscripción, no el
        día 1 de cada mes. El indicador cambia a naranja al 70 % y a rojo al 90 %.
      </Typography.Text>
    </Card>
  )
}
