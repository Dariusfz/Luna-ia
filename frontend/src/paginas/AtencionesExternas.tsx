import { EditOutlined, PlusOutlined } from '@ant-design/icons'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Button, Card, Input, Select, Space, Table, Tabs, Tag, Typography } from 'antd'
import type { TableProps } from 'antd'
import { useState } from 'react'

import { listarDoctores } from '../api/catalogos'
import {
  listarJornadasExternas,
  listarLugaresExternos,
  type JornadaExterna,
  type LugarExterno,
} from '../api/externas'
import type { FiltroActivo } from '../api/recursos'
import FormJornadaExterna from '../componentes/FormJornadaExterna'
import FormLugarExterno from '../componentes/FormLugarExterno'

const hora = (valor: string) => valor.slice(0, 5)
const lempiras = (valor: string) =>
  `L ${Number(valor).toLocaleString('es-HN', { minimumFractionDigits: 2 })}`

export default function AtencionesExternas() {
  const [paginaVisitas, setPaginaVisitas] = useState(1)
  const [paginaLugares, setPaginaLugares] = useState(1)
  const [doctor, setDoctor] = useState<number | null>(null)
  const [lugar, setLugar] = useState<number | null>(null)
  const [desde, setDesde] = useState('')
  const [hasta, setHasta] = useState('')
  const [estadoLugar, setEstadoLugar] = useState<FiltroActivo>('todos')

  const [visitaAbierta, setVisitaAbierta] = useState(false)
  const [visitaEditando, setVisitaEditando] = useState<JornadaExterna | null>(null)
  const [lugarAbierto, setLugarAbierto] = useState(false)
  const [lugarEditando, setLugarEditando] = useState<LugarExterno | null>(null)

  const { data: doctores } = useQuery({
    queryKey: ['doctores-externas-filtro'],
    queryFn: () => listarDoctores(1, { activo: 'true' }),
  })
  const { data: lugaresActivos } = useQuery({
    queryKey: ['lugares-externos', 'true'],
    queryFn: () => listarLugaresExternos('true'),
  })
  const { data: visitas, isPending: cargandoVisitas } = useQuery({
    queryKey: ['jornadas-externas', paginaVisitas, doctor, lugar, desde, hasta],
    queryFn: () =>
      listarJornadasExternas(paginaVisitas, {
        doctor,
        lugar,
        desde: desde || undefined,
        hasta: hasta || undefined,
      }),
    placeholderData: keepPreviousData,
  })
  const { data: lugares, isPending: cargandoLugares } = useQuery({
    queryKey: ['lugares-externos', estadoLugar, paginaLugares],
    queryFn: () => listarLugaresExternos(estadoLugar),
    placeholderData: keepPreviousData,
  })

  const columnasVisitas: TableProps<JornadaExterna>['columns'] = [
    { title: 'Fecha', dataIndex: 'fecha', key: 'fecha', width: 115 },
    {
      title: 'Horario',
      key: 'horario',
      width: 130,
      render: (_, fila) => `${hora(fila.hora_inicio)}–${hora(fila.hora_fin)}`,
    },
    { title: 'Clínica externa', dataIndex: 'lugar_nombre', key: 'lugar' },
    { title: 'Doctor', dataIndex: 'doctor_nombre', key: 'doctor' },
    { title: 'Tipo de trabajo', dataIndex: 'tipo_trabajo_nombre', key: 'tipo' },
    {
      title: 'Cobro',
      dataIndex: 'monto_cobrado',
      key: 'cobro',
      align: 'right',
      render: lempiras,
    },
    { title: 'Observaciones', dataIndex: 'observaciones', key: 'obs', ellipsis: true },
    {
      title: '',
      key: 'acciones',
      width: 100,
      render: (_, fila) => (
        <Button
          size="small"
          icon={<EditOutlined />}
          onClick={() => {
            setVisitaEditando(fila)
            setVisitaAbierta(true)
          }}
        >
          Editar
        </Button>
      ),
    },
  ]

  const columnasLugares: TableProps<LugarExterno>['columns'] = [
    { title: 'Nombre', dataIndex: 'nombre', key: 'nombre' },
    { title: 'Dirección', dataIndex: 'direccion', key: 'direccion' },
    { title: 'Contacto', dataIndex: 'contacto', key: 'contacto' },
    {
      title: 'Estado',
      dataIndex: 'activo',
      key: 'activo',
      width: 110,
      render: (activo: boolean) =>
        activo ? <Tag color="success">Activa</Tag> : <Tag>Inactiva</Tag>,
    },
    {
      title: '',
      key: 'acciones',
      width: 100,
      render: (_, fila) => (
        <Button
          size="small"
          icon={<EditOutlined />}
          onClick={() => {
            setLugarEditando(fila)
            setLugarAbierto(true)
          }}
        >
          Editar
        </Button>
      ),
    },
  ]

  const visitasTab = (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Space wrap>
        <Select<number | null>
          allowClear
          style={{ width: 220 }}
          placeholder="Todos los doctores"
          value={doctor}
          onChange={(valor) => {
            setDoctor(valor ?? null)
            setPaginaVisitas(1)
          }}
          options={doctores?.results.map((item) => ({
            value: item.id,
            label: `${item.nombres} ${item.apellidos}`,
          }))}
        />
        <Select<number | null>
          allowClear
          style={{ width: 220 }}
          placeholder="Todas las clínicas"
          value={lugar}
          onChange={(valor) => {
            setLugar(valor ?? null)
            setPaginaVisitas(1)
          }}
          options={lugaresActivos?.results.map((item) => ({
            value: item.id,
            label: item.nombre,
          }))}
        />
        <Input
          type="date"
          value={desde}
          onChange={(e) => {
            setDesde(e.target.value)
            setPaginaVisitas(1)
          }}
          style={{ width: 150 }}
        />
        <Input
          type="date"
          value={hasta}
          onChange={(e) => {
            setHasta(e.target.value)
            setPaginaVisitas(1)
          }}
          style={{ width: 150 }}
        />
        <Button
          type="primary"
          icon={<PlusOutlined />}
          onClick={() => {
            setVisitaEditando(null)
            setVisitaAbierta(true)
          }}
        >
          Nueva atención externa
        </Button>
      </Space>
      <Typography.Text type="secondary">
        Registra las visitas a otras clínicas. El sistema valida que el doctor no tenga
        una cita interna ni otra atención externa en el mismo horario.
      </Typography.Text>
      <Table<JornadaExterna>
        rowKey="id"
        columns={columnasVisitas}
        dataSource={visitas?.results}
        loading={cargandoVisitas}
        scroll={{ x: 'max-content' }}
        pagination={{
          current: paginaVisitas,
          pageSize: 25,
          total: visitas?.count ?? 0,
          onChange: setPaginaVisitas,
          showSizeChanger: false,
        }}
        locale={{ emptyText: 'No hay atenciones externas registradas.' }}
      />
    </Space>
  )

  const lugaresTab = (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Space style={{ width: '100%', justifyContent: 'space-between' }} wrap>
        <Space>
          <Select<FiltroActivo>
            style={{ width: 150 }}
            value={estadoLugar}
            onChange={(valor) => {
              setEstadoLugar(valor)
              setPaginaLugares(1)
            }}
            options={[
              { value: 'todos', label: 'Todas' },
              { value: 'true', label: 'Activas' },
              { value: 'false', label: 'Inactivas' },
            ]}
          />
        </Space>
        <Button
          type="primary"
          icon={<PlusOutlined />}
          onClick={() => {
            setLugarEditando(null)
            setLugarAbierto(true)
          }}
        >
          Nueva clínica externa
        </Button>
      </Space>
      <Typography.Text type="secondary">
        Catálogo de clínicas o lugares donde el doctor realiza visitas externas.
      </Typography.Text>
      <Table<LugarExterno>
        rowKey="id"
        columns={columnasLugares}
        dataSource={lugares?.results}
        loading={cargandoLugares}
        scroll={{ x: 'max-content' }}
        pagination={{
          current: paginaLugares,
          pageSize: 25,
          total: lugares?.count ?? 0,
          onChange: setPaginaLugares,
          showSizeChanger: false,
        }}
        locale={{ emptyText: 'No hay clínicas externas registradas.' }}
      />
    </Space>
  )

  return (
    <Card>
      <Typography.Title level={4} style={{ marginTop: 0 }}>
        Atenciones externas
      </Typography.Title>
      <Typography.Paragraph type="secondary">
        Visitas de los doctores a otras clínicas. Solo el administrador puede registrarlas.
      </Typography.Paragraph>
      <Tabs
        items={[
          { key: 'visitas', label: 'Visitas', children: visitasTab },
          { key: 'lugares', label: 'Clínicas externas', children: lugaresTab },
        ]}
      />
      <FormJornadaExterna
        abierto={visitaAbierta}
        jornada={visitaEditando}
        onCerrar={() => setVisitaAbierta(false)}
      />
      <FormLugarExterno
        abierto={lugarAbierto}
        lugar={lugarEditando}
        onCerrar={() => setLugarAbierto(false)}
      />
    </Card>
  )
}
