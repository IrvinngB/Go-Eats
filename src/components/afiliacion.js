// Shared by the register form and the profile card: what a merchant/courier request needs.
export const CATEGORIAS_COMERCIO = ['Restaurante', 'Cafetería', 'Panadería', 'Supermercado', 'Farmacia', 'Otro']
export const VEHICULOS = ['Moto', 'Bicicleta', 'Auto']

export const datosAfiliacionVacios = (nombre = '') => ({
  nombre,
  categoria: '',
  vehiculo: '',
  zona: '',
  telefono: '',
  descripcion: '',
})

/** Returns a user-facing message, or '' when the request is complete. */
export function validarAfiliacion(tipo, d) {
  if ((d.nombre || '').trim().length < 2) {
    return tipo === 'comercio' ? 'Escribe el nombre de tu comercio.' : 'Escribe tu nombre como repartidor.'
  }
  if (tipo === 'comercio' && !d.categoria) return 'Elige la categoría de tu comercio.'
  if (tipo === 'repartidor' && !d.vehiculo) return 'Elige tu vehículo.'
  if (!d.zona) return 'Elige tu zona.'
  if (!(d.telefono || '').trim()) return 'Escribe un teléfono de contacto.'
  return ''
}
