import { describe, it, expect, vi, beforeEach } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'

const get = vi.hoisted(() => vi.fn())
const post = vi.hoisted(() => vi.fn())
vi.mock('../services/api', () => ({
  default: { get, post, patch: vi.fn(), put: vi.fn(), delete: vi.fn() },
  tokenStorage: { setTokens: vi.fn(), clear: vi.fn(), getAccessToken: vi.fn(), getRefreshToken: vi.fn() },
}))

// @ts-expect-error the store is plain JS without declarations
import { useGoEatsStore } from './useGoEatsStore'

const apiRow = (over = {}) => ({
  id: 7, user_id: 3, applicant_name: 'Ana', applicant_email: 'ana@x.pa', kind: 'merchant',
  business_name: 'Fonda Rosa', category_type: 'Restaurante', zone_slug: 'bella-vista', phone: '6000-1111',
  description: '', vehicle: null, status: 'pendiente', admin_note: null, entity_code: null,
  created_at: '2026-11-28T10:00:00Z', resolved_at: null, ...over,
})

beforeEach(() => {
  setActivePinia(createPinia())
  for (const m of [get, post]) m.mockReset()
  get.mockResolvedValue({ data: [] })
})

describe('solicitarAfiliacion', () => {
  it('posts a merchant request with category and zone, then lists it as en_revision', async () => {
    post.mockResolvedValue({ data: apiRow() })
    const store = useGoEatsStore()
    store.autenticado = true
    const r = await store.solicitarAfiliacion({ tipo: 'comercio', nombre: 'Fonda Rosa', categoria: 'Restaurante', zona: 'bella-vista', telefono: '6000-1111' })
    expect(r.ok).toBe(true)
    expect(post).toHaveBeenCalledWith('/affiliations/', {
      kind: 'merchant', business_name: 'Fonda Rosa', zone_slug: 'bella-vista', phone: '6000-1111',
      description: '', category_type: 'Restaurante',
    })
    expect(store.misAfiliaciones[0]).toMatchObject({ solicitudId: 7, tipo: 'comercio', estado: 'en_revision' })
  })

  it('sends the vehicle (not a category) for a courier', async () => {
    post.mockResolvedValue({ data: apiRow({ kind: 'courier', vehicle: 'Moto', category_type: null }) })
    const store = useGoEatsStore()
    await store.solicitarAfiliacion({ tipo: 'repartidor', nombre: 'Luis', vehiculo: 'Moto', zona: 'bella-vista', telefono: '6' })
    expect(post.mock.calls[0][1]).toMatchObject({ kind: 'courier', vehicle: 'Moto' })
    expect(post.mock.calls[0][1]).not.toHaveProperty('category_type')
  })

  it('a 409 (already under review) is reported and nothing is listed', async () => {
    post.mockRejectedValue(Object.assign(new Error('x'), { isAxiosError: true, response: { status: 409 } }))
    const store = useGoEatsStore()
    const r = await store.solicitarAfiliacion({ tipo: 'comercio', nombre: 'F', categoria: 'Otro', zona: 'z', telefono: '1' })
    expect(r.ok).toBe(false)
    expect(store.misAfiliaciones).toHaveLength(0)
  })
})

describe('admin inbox', () => {
  it('maps API requests to the rows the admin tab renders', async () => {
    get.mockImplementation(async (url: string) => ({ data: url === '/affiliations/' ? [apiRow(), apiRow({ id: 8, status: 'aprobada', kind: 'courier', vehicle: 'Moto', business_name: 'Luis', entity_code: 'r1' })] : [] }))
    const store = useGoEatsStore()
    store.autenticado = true
    store.rol = 'admin'
    await store.sincronizarConBackend()
    expect(store.afiliaciones.map((a: { nombre: string }) => a.nombre)).toEqual(['Fonda Rosa', 'Luis'])
    expect(store.afiliaciones[0]).toMatchObject({ tipo: 'comercio', estado: 'en_revision', solicitudId: 7 })
    expect(store.afiliaciones[1]).toMatchObject({ tipo: 'repartidor', estado: 'activo', codigoEntidad: 'r1' })
  })

  it('approving calls the approve endpoint; rejecting sends the reason', async () => {
    const store = useGoEatsStore()
    store.autenticado = true
    store.rol = 'admin'
    store.afiliaciones = [
      { id: 'AF-7', solicitudId: 7, nombre: 'Fonda Rosa', tipo: 'comercio', estado: 'en_revision' },
      { id: 'AF-8', solicitudId: 8, nombre: 'Luis', tipo: 'repartidor', estado: 'en_revision' },
    ]
    post.mockResolvedValue({ data: apiRow({ status: 'aprobada', entity_code: 'c5' }) })
    // approving re-syncs so the new shop shows up; the server now reports 7 as approved
    get.mockImplementation(async (url: string) => ({ data: url === '/affiliations/' ? [apiRow({ status: 'aprobada', entity_code: 'c5' }), apiRow({ id: 8, kind: 'courier', business_name: 'Luis' })] : [] }))
    expect((await store.resolverAfiliacion('AF-7', true)).ok).toBe(true)
    expect(post).toHaveBeenCalledWith('/affiliations/7/approve')
    expect(store.afiliaciones[0]).toMatchObject({ estado: 'activo', codigoEntidad: 'c5' })

    post.mockResolvedValue({ data: apiRow({ id: 8, status: 'rechazada', admin_note: 'Faltan datos' }) })
    await store.resolverAfiliacion('AF-8', false, 'Faltan datos')
    expect(post).toHaveBeenCalledWith('/affiliations/8/reject', { reason: 'Faltan datos' })
    expect(store.afiliaciones[1]).toMatchObject({ estado: 'rechazado', motivo: 'Faltan datos' })
  })

  it('a failed approval restores the pending state', async () => {
    const store = useGoEatsStore()
    store.autenticado = true
    store.afiliaciones = [{ id: 'AF-7', solicitudId: 7, nombre: 'F', tipo: 'comercio', estado: 'en_revision' }]
    post.mockRejectedValue(Object.assign(new Error('x'), { isAxiosError: true, response: { status: 409 } }))
    const r = await store.resolverAfiliacion('AF-7', true)
    expect(r.ok).toBe(false)
    expect(store.afiliaciones[0].estado).toBe('en_revision')
  })
})
