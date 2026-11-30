import { Navigate, Route, Routes } from 'react-router-dom'

import LayoutPrincipal from './componentes/LayoutPrincipal'
import RequiereSesion from './componentes/RequiereSesion'
import AceptarInvitacion from './paginas/AceptarInvitacion'
import AgenteWhatsApp from './paginas/AgenteWhatsApp'
import Asistente from './paginas/Asistente'
import Atenciones from './paginas/Atenciones'
import AtencionesExternas from './paginas/AtencionesExternas'
import Caja from './paginas/Caja'
import Configuracion from './paginas/Configuracion'
import ConfirmarRecuperacion from './paginas/ConfirmarRecuperacion'
import Doctores from './paginas/Doctores'
import Documentos from './paginas/Documentos'
import Especialidades from './paginas/Especialidades'
import HistoriaClinica from './paginas/HistoriaClinica'
import Inicio from './paginas/Inicio'
import ListaEspera from './paginas/ListaEspera'
import Login from './paginas/Login'
import Metricas from './paginas/Metricas'
import Pacientes from './paginas/Pacientes'
import Pagar from './paginas/Pagar'
import Personal from './paginas/Personal'
import Recordatorios from './paginas/Recordatorios'
import RecuperarContrasena from './paginas/RecuperarContrasena'
import Sedes from './paginas/Sedes'
import Suscripcion from './paginas/Suscripcion'
import TiposTrabajo from './paginas/TiposTrabajo'

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/recuperar" element={<RecuperarContrasena />} />
      <Route path="/recuperar/confirmar" element={<ConfirmarRecuperacion />} />
      <Route path="/aceptar-invitacion" element={<AceptarInvitacion />} />
      <Route path="/pagar" element={<Pagar />} />
      <Route element={<RequiereSesion />}>
        <Route element={<LayoutPrincipal />}>
          <Route index element={<Inicio />} />
          <Route path="metricas" element={<Metricas />} />
          <Route path="pacientes" element={<Pacientes />} />
          <Route path="documentos" element={<Documentos />} />
          <Route path="historia-clinica" element={<HistoriaClinica />} />
          <Route path="atenciones" element={<Atenciones />} />
          <Route path="atenciones-externas" element={<AtencionesExternas />} />
          <Route path="lista-espera" element={<ListaEspera />} />
          <Route path="asistente" element={<Asistente />} />
          <Route path="agente" element={<AgenteWhatsApp />} />
          <Route path="recordatorios" element={<Recordatorios />} />
          <Route path="caja" element={<Caja />} />
          <Route path="personal" element={<Personal />} />
          <Route path="doctores" element={<Doctores />} />
          <Route path="especialidades" element={<Especialidades />} />
          <Route path="tipos-trabajo" element={<TiposTrabajo />} />
          <Route path="sedes" element={<Sedes />} />
          <Route path="suscripcion" element={<Suscripcion />} />
          <Route path="configuracion" element={<Configuracion />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
