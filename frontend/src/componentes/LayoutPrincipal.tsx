import {
  BankOutlined,
  BarChartOutlined,
  BellOutlined,
  CalendarOutlined,
  CreditCardOutlined,
  ExperimentOutlined,
  FileImageOutlined,
  GlobalOutlined,
  HomeOutlined,
  HourglassOutlined,
  IdcardOutlined,
  LogoutOutlined,
  MedicineBoxOutlined,
  MenuOutlined,
  ProfileOutlined,
  RobotOutlined,
  SettingOutlined,
  TagsOutlined,
  TeamOutlined,
  UserOutlined,
  WalletOutlined,
  WhatsAppOutlined,
} from '@ant-design/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Avatar, Alert, Button, Dropdown, Grid, Layout, Menu, Result, Space, Typography } from 'antd'
import type { MenuProps } from 'antd'
import { useEffect, useState } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'

import { cerrarSesion, obtenerUsuarioActual } from '../api/auth'
import { obtenerAcceso, obtenerSuscripcionActual } from '../api/suscripciones'

const { Sider, Header, Content } = Layout

const ALTURA_ENCABEZADO = 64

type ItemMenu = NonNullable<MenuProps['items']>[number] & { modulo?: string }

const itemsBase: ItemMenu[] = [
  { key: '/', icon: <HomeOutlined />, label: 'Inicio' },
  { key: '/metricas', icon: <BarChartOutlined />, label: 'Métricas', modulo: 'analitica' },
  { key: '/pacientes', icon: <TeamOutlined />, label: 'Pacientes', modulo: 'pacientes' },
  { key: '/documentos', icon: <FileImageOutlined />, label: 'Documentos', modulo: 'documentos' },
  { key: '/historia-clinica', icon: <ProfileOutlined />, label: 'Historia clínica', modulo: 'historia' },
  { key: '/atenciones', icon: <CalendarOutlined />, label: 'Atenciones', modulo: 'agenda' },
  { key: '/lista-espera', icon: <HourglassOutlined />, label: 'Lista de espera', modulo: 'agenda' },
  { key: '/doctores', icon: <MedicineBoxOutlined />, label: 'Doctores', modulo: 'agenda' },
  { key: '/especialidades', icon: <ExperimentOutlined />, label: 'Especialidades', modulo: 'agenda' },
  { key: '/tipos-trabajo', icon: <TagsOutlined />, label: 'Tipos de trabajo', modulo: 'agenda' },
  { key: '/asistente', icon: <RobotOutlined />, label: 'Asistente IA', modulo: 'asistente' },
]

const itemsAdmin: ItemMenu[] = [
  { key: '/atenciones-externas', icon: <GlobalOutlined />, label: 'Atenciones externas', modulo: 'externas' },
  { key: '/caja', icon: <WalletOutlined />, label: 'Caja', modulo: 'caja' },
  { key: '/sedes', icon: <BankOutlined />, label: 'Sedes' },
  { key: '/suscripcion', icon: <CreditCardOutlined />, label: 'Suscripción' },
  { key: '/configuracion', icon: <SettingOutlined />, label: 'Configuración', modulo: 'agenda' },
  { key: '/personal', icon: <IdcardOutlined />, label: 'Personal' },
]

const itemAgente: ItemMenu = {
  key: '/agente',
  icon: <WhatsAppOutlined />,
  label: 'Agente WhatsApp',
  modulo: 'whatsapp',
}

const itemRecordatorios: ItemMenu = {
  key: '/recordatorios',
  icon: <BellOutlined />,
  label: 'Recordatorios',
  modulo: 'whatsapp',
}

// Misma relación que backend/suscripciones/modulos.py para bloquear URLs directas.
const MODULO_POR_RUTA: Record<string, string> = {
  '/metricas': 'analitica',
  '/pacientes': 'pacientes',
  '/documentos': 'documentos',
  '/historia-clinica': 'historia',
  '/atenciones': 'agenda',
  '/lista-espera': 'agenda',
  '/doctores': 'agenda',
  '/especialidades': 'agenda',
  '/tipos-trabajo': 'agenda',
  '/asistente': 'asistente',
  '/atenciones-externas': 'externas',
  '/caja': 'caja',
  '/configuracion': 'agenda',
  '/agente': 'whatsapp',
  '/recordatorios': 'whatsapp',
}


export default function LayoutPrincipal() {
  const navigate = useNavigate()
  const ubicacion = useLocation()
  const cliente = useQueryClient()
  const { data: usuario } = useQuery({ queryKey: ['me'], queryFn: obtenerUsuarioActual })
  const { data: suscripcion } = useQuery({
    queryKey: ['suscripcion'],
    queryFn: obtenerSuscripcionActual,
    enabled: usuario?.es_admin === true,
    retry: false,
    staleTime: 5 * 60 * 1000,
  })

  const { data: acceso } = useQuery({
    queryKey: ['acceso'],
    queryFn: obtenerAcceso,
    enabled: Boolean(usuario),
    retry: false,
    staleTime: 0,
  })

  // Menor a 992 px: el menú empieza cerrado y se muestra encima del contenido.
  const { lg } = Grid.useBreakpoint()
  const movil = lg === false
  // Se inicializa con el ancho real para que en el móvil no aparezca abierto
  // durante el primer render (antes de que antd resuelva el breakpoint).
  const [abierto, setAbierto] = useState(
    () => typeof window === 'undefined' || window.matchMedia('(min-width: 992px)').matches,
  )

  useEffect(() => {
    setAbierto(!movil)
  }, [movil])

  // Al cambiar de página el menú flotante se cierra aunque se haya navegado
  // desde otro sitio (un botón, un enlace, el historial del navegador...).
  useEffect(() => {
    if (movil) setAbierto(false)
  }, [ubicacion.pathname, movil])

  function elegir(ruta: string) {
    navigate(ruta)
    if (movil) setAbierto(false)
  }

  async function salir() {
    await cerrarSesion().catch(() => undefined)
    cliente.removeQueries({ queryKey: ['me'] })
    navigate('/login', { replace: true })
  }

  const menuUsuario: MenuProps['items'] = [
    { key: 'salir', icon: <LogoutOutlined />, label: 'Cerrar sesión', onClick: salir },
  ]

  const iniciales = usuario ? `${usuario.nombres.charAt(0)}${usuario.apellidos.charAt(0)}` : ''
  const puedeVerAgente = usuario?.es_admin || usuario?.rol === 'recepcionista'
  const modulos = acceso?.modulos
  const permitido = (item: ItemMenu) =>
    !item.modulo || !modulos || modulos.includes(item.modulo)
  const itemsMenu = [
    ...itemsBase,
    ...(puedeVerAgente ? [itemRecordatorios, itemAgente] : []),
    ...(usuario?.es_admin ? itemsAdmin : []),
  ].filter(permitido)

  const moduloRuta = MODULO_POR_RUTA[ubicacion.pathname]
  const bloqueado = Boolean(
    acceso && moduloRuta && !acceso.modulos.includes(moduloRuta),
  )

  const menuFlotante = movil && abierto

  // En móvil, Escape cierra el menú y se bloquea el desplazamiento del fondo
  // mientras está abierto, para que no se mueva la página al hacer scroll.
  useEffect(() => {
    if (!menuFlotante) return
    function alPresionar(evento: KeyboardEvent) {
      if (evento.key === 'Escape') setAbierto(false)
    }
    window.addEventListener('keydown', alPresionar)
    const overflowAnterior = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', alPresionar)
      document.body.style.overflow = overflowAnterior
    }
  }, [menuFlotante])

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Header className="encabezado">
        <div className="marca-encabezado">
          <Button
            type="text"
            icon={<MenuOutlined />}
            onClick={() => setAbierto((v) => !v)}
            aria-label={abierto ? 'Cerrar menú' : 'Abrir menú'}
            aria-expanded={abierto}
            className="boton-menu"
          />
          <img src="/img/logoLuna.jpeg" alt="Logo LUNA" className="logo-encabezado" />
          <Typography.Text strong className="nombre-marca">
            LUNA IA
          </Typography.Text>
        </div>
        <Dropdown menu={{ items: menuUsuario }} trigger={['click']}>
          <Space className="usuario-menu">
            <Avatar style={{ backgroundColor: '#238781' }} icon={<UserOutlined />}>
              {iniciales}
            </Avatar>
            {!movil && (
              <Typography.Text strong>{usuario ? `${usuario.nombres} ${usuario.apellidos}` : ''}</Typography.Text>
            )}
          </Space>
        </Dropdown>
      </Header>

      <Layout>
        {menuFlotante && (
          <div
            className="fondo-menu"
            onClick={() => setAbierto(false)}
            aria-hidden="true"
          />
        )}
        <Sider
          trigger={null}
          width={240}
          collapsedWidth={0}
          collapsed={!abierto}
          className="sider-luna"
          style={
            menuFlotante
              ? {
                  position: 'fixed',
                  top: ALTURA_ENCABEZADO,
                  bottom: 0,
                  left: 0,
                  zIndex: 900,
                  overflowY: 'auto',
                }
              : undefined
          }
        >
          <Menu
            mode="inline"
            selectedKeys={[ubicacion.pathname]}
            items={itemsMenu}
            onClick={({ key }) => elegir(key)}
          />
        </Sider>
        <Content className="contenido">
          {suscripcion && !suscripcion.acceso_permitido && (
            <Alert
              type="error"
              showIcon
              style={{ marginBottom: 16 }}
              message="Suscripción vencida"
              description="El sistema está en solo lectura hasta que se registre el pago."
              action={
                <Button size="small" onClick={() => navigate('/suscripcion')}>
                  Ver suscripción
                </Button>
              }
            />
          )}
          {suscripcion?.estado_efectivo === 'morosa' && (
            <Alert
              type="warning"
              showIcon
              style={{ marginBottom: 16 }}
              message="Pago pendiente"
              description={`Regulariza la suscripción antes del ${suscripcion.periodo_fin ?? 'fin del periodo'} para evitar el bloqueo.`}
              action={
                <Button size="small" onClick={() => navigate('/suscripcion')}>
                  Ver suscripción
                </Button>
              }
            />
          )}
          {suscripcion?.estado_efectivo === 'prueba' &&
            (suscripcion.dias_restantes ?? 99) <= 3 && (
              <Alert
                type="info"
                showIcon
                style={{ marginBottom: 16 }}
                message="La prueba está por terminar"
                description={`Quedan ${Math.max(suscripcion.dias_restantes ?? 0, 0)} días. Elige un plan para no perder el acceso.`}
                action={
                  <Button size="small" onClick={() => navigate('/suscripcion')}>
                    Elegir plan
                  </Button>
                }
              />
            )}
          {bloqueado ? (
            <Result
              status="403"
              title="Módulo no incluido"
              subTitle={`Tu plan ${acceso?.plan?.nombre ?? ''} no incluye este módulo.`}
              extra={
                <Button type="primary" onClick={() => navigate('/suscripcion')}>
                  Ver planes
                </Button>
              }
            />
          ) : (
            <Outlet />
          )}
        </Content>
      </Layout>
    </Layout>
  )
}
