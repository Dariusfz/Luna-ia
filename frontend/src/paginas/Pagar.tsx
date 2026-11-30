import { CreditCardOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Card, Spin, Typography } from 'antd'
import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import { obtenerConfigPago, type ConfigPago } from '../api/suscripciones'

type PaddleGlobal = {
  Environment: { set: (ambiente: string) => void }
  Initialize: (opciones: Record<string, unknown>) => void
  Checkout: { open: (opciones: Record<string, unknown>) => void }
}

declare global {
  interface Window {
    Paddle?: PaddleGlobal
  }
}

let cargaPaddle: Promise<PaddleGlobal> | null = null

/** Carga Paddle.js una sola vez, solo cuando hace falta pagar. */
function cargarPaddle(): Promise<PaddleGlobal> {
  if (window.Paddle) return Promise.resolve(window.Paddle)
  if (cargaPaddle) return cargaPaddle
  cargaPaddle = new Promise((resolver, rechazar) => {
    const script = document.createElement('script')
    script.src = 'https://cdn.paddle.com/paddle/v2/paddle.js'
    script.async = true
    script.onload = () =>
      window.Paddle
        ? resolver(window.Paddle)
        : rechazar(new Error('Paddle.js no se inicializó.'))
    script.onerror = () =>
      rechazar(new Error('No se pudo cargar Paddle.js. Revisa la conexión.'))
    document.head.appendChild(script)
  })
  return cargaPaddle
}

/**
 * Página intermedia del checkout. Paddle redirige aquí con `_ptxn` (transaction id);
 * Paddle.js abre el pago alojado. La tarjeta nunca pasa por el ERP.
 */
export default function Pagar() {
  const [parametros] = useSearchParams()
  const transaccion = parametros.get('_ptxn')
  const [error, setError] = useState<string | null>(null)
  const abierto = useRef(false)

  const { data: config } = useQuery<ConfigPago>({
    queryKey: ['suscripcion', 'config-pago'],
    queryFn: obtenerConfigPago,
    enabled: Boolean(transaccion),
    retry: false,
  })

  useEffect(() => {
    if (!transaccion || !config || abierto.current) return
    if (!config.token) {
      setError('La pasarela no tiene configurado el token de checkout.')
      return
    }
    abierto.current = true
    const cfg = config
    let completado = false

    // Quitamos `_ptxn` de la URL: abrimos el checkout explícitamente para no
    // depender del auto-open de Paddle.js (evita abrirlo dos veces).
    window.history.replaceState({}, '', '/pagar')

    async function abrir() {
      try {
        const paddle = await cargarPaddle()
        // Producción es el modo por defecto de Paddle.js: solo se declara el
        // entorno cuando se trabaja contra el sandbox.
        if (cfg.ambiente === 'sandbox') paddle.Environment.set('sandbox')
        paddle.Initialize({
          token: cfg.token,
          // Paddle Retain: recuperación de pagos y actualización de tarjeta.
          // Debe ser el ID de cliente de Paddle (ctm_...), no el interno.
          ...(cfg.cliente_id ? { pwCustomer: { id: cfg.cliente_id } } : {}),
          eventCallback: (evento: { name?: string }) => {
            const nombre = (evento?.name ?? '').toLowerCase()
            if (nombre.includes('completed')) {
              completado = true
              window.location.href = cfg.url_exito
            } else if (nombre.includes('closed') && !completado) {
              window.location.href = cfg.url_cancelar
            }
          },
          checkout: {
            settings: {
              displayMode: 'overlay',
              successUrl: cfg.url_exito,
            },
          },
        })
        paddle.Checkout.open({ transactionId: transaccion })
      } catch (e) {
        setError(
          e instanceof Error ? e.message : 'No se pudo abrir el checkout de Paddle.',
        )
      }
    }

    abrir()
  }, [transaccion, config])

  if (!transaccion) {
    return (
      <Card style={{ maxWidth: 560, margin: '48px auto' }}>
        <Alert
          type="error"
          showIcon
          message="Falta el identificador del pago"
          description="Abre la página desde el botón Pagar de la suscripción."
          action={
            <Link to="/suscripcion">
              <Button>Ir a Suscripción</Button>
            </Link>
          }
        />
      </Card>
    )
  }

  return (
    <Card style={{ maxWidth: 560, margin: '48px auto', textAlign: 'center' }}>
      <CreditCardOutlined style={{ fontSize: 36, color: '#238781' }} />
      <Typography.Title level={4} style={{ marginTop: 16 }}>
        Pago seguro
      </Typography.Title>
      {error ? (
        <Alert
          type="error"
          showIcon
          message="No se pudo abrir el pago"
          description={error}
          action={
            <Link to="/suscripcion">
              <Button size="small">Volver</Button>
            </Link>
          }
        />
      ) : (
        <>
          <Spin style={{ marginTop: 16 }} />
          <Typography.Paragraph type="secondary" style={{ marginTop: 16 }}>
            Abriendo el checkout de Paddle. No cierres esta ventana.
          </Typography.Paragraph>
        </>
      )}
    </Card>
  )
}
