import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

vi.mock('../../services/api', () => ({
  default: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), delete: vi.fn() },
  tokenStorage: { setTokens: vi.fn(), clear: vi.fn(), getAccessToken: vi.fn(), getRefreshToken: vi.fn() },
}))

import api from '../../services/api'
import AdminView from './AdminView.vue'
// @ts-expect-error plain JS store
import { useGoEatsStore } from '../../stores/useGoEatsStore'

const get = api.get as unknown as ReturnType<typeof vi.fn>
const post = api.post as unknown as ReturnType<typeof vi.fn>

const row = (over = {}) => ({
  id: 7, user_id: 3, applicant_name: 'Ana', applicant_email: 'ana@x.pa', kind: 'merchant', business_name: 'Fonda Rosa',
  category_type: 'Restaurante', zone_slug: 'bella-vista', phone: '6000-1', description: '', vehicle: null,
  status: 'pendiente', admin_note: null, entity_code: null, created_at: '2026-11-28T10:00:00Z', resolved_at: null, ...over,
})

async function setup() {
  const pinia = createPinia()
  setActivePinia(pinia)
  const store = useGoEatsStore()
  store.autenticado = true
  store.rol = 'admin'
  store.usuario = { id: 99, nombre: 'Admin', email: 'admin@goeats.pa', telefono: '', consentimientoLey81: true }
  store.afiliaciones = [{ id: 'AF-7', solicitudId: 7, nombre: 'Fonda Rosa', tipo: 'comercio', estado: 'en_revision', detalle: 'Restaurante', contacto: 'Ana' }]
  const w = mount(AdminView, { global: { plugins: [pinia] } })
  await flushPromises()
  store.afiliaciones = [{ id: 'AF-7', solicitudId: 7, nombre: 'Fonda Rosa', tipo: 'comercio', estado: 'en_revision', detalle: 'Restaurante', contacto: 'Ana' }]
  await flushPromises()
  return { w, store }
}

beforeEach(() => {
  get.mockReset()
  post.mockReset()
  get.mockResolvedValue({ data: [] })
})

describe('admin affiliation inbox', () => {
  it('rejecting asks for a reason and sends nothing while it is empty', async () => {
    const { w } = await setup()
    await w.find('[data-test="afil-reject"]').trigger('click')
    expect(w.find('[data-test="afil-reject-box"]').exists()).toBe(true)
    await w.find('[data-test="afil-reject-confirm"]').trigger('click')
    expect(w.find('[data-test="afil-reject-box"]').text()).toContain('mínimo 3 caracteres')
    expect(post).not.toHaveBeenCalled()
  })

  it('confirming with a reason posts it to the reject endpoint', async () => {
    post.mockResolvedValue({ data: row({ status: 'rechazada', admin_note: 'Faltan datos' }) })
    const { w, store } = await setup()
    await w.find('[data-test="afil-reject"]').trigger('click')
    await w.find('[data-test="afil-reject-reason"]').setValue('Faltan datos')
    await w.find('[data-test="afil-reject-confirm"]').trigger('click')
    await flushPromises()
    expect(post).toHaveBeenCalledWith('/affiliations/7/reject', { reason: 'Faltan datos' })
    expect(store.afiliaciones[0].estado).toBe('rechazado')
  })

  it('approving posts to the approve endpoint without asking anything', async () => {
    post.mockResolvedValue({ data: row({ status: 'aprobada', entity_code: 'c5' }) })
    const { w } = await setup()
    await w.findAll('button').find((b) => b.text() === 'Aprobar')!.trigger('click')
    await flushPromises()
    expect(post).toHaveBeenCalledWith('/affiliations/7/approve')
  })
})
