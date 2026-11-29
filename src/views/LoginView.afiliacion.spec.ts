import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createRouter, createMemoryHistory } from 'vue-router'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h } from 'vue'

const post = vi.hoisted(() => vi.fn())
const get = vi.hoisted(() => vi.fn())
vi.mock('../services/api', () => ({
  default: { get, post, patch: vi.fn(), put: vi.fn(), delete: vi.fn() },
  tokenStorage: { setTokens: vi.fn(), clear: vi.fn(), getAccessToken: vi.fn(), getRefreshToken: vi.fn() },
}))

import LoginView from './LoginView.vue'
// @ts-expect-error the store is plain JS without declarations
import { useGoEatsStore } from '../stores/useGoEatsStore'

const Stub = defineComponent({ render: () => h('div') })
const session = { data: { access_token: 'a', refresh_token: 'r', user: { id: 1, full_name: 'Rosa', email: 'rosa@x.pa', phone: '', role: 'customer' } } }

async function setup() {
  const pinia = createPinia()
  setActivePinia(pinia)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/login', component: LoginView }, { path: '/tiendas', component: Stub }, { path: '/perfil', component: Stub }],
  })
  await router.push('/login')
  await router.isReady()
  const wrapper = mount(LoginView, { global: { plugins: [pinia, router] } })
  await wrapper.findAll('button').find((b) => b.text() === 'Regístrate')!.trigger('click')
  await wrapper.find('input[type="email"]').setValue('rosa@x.pa')
  await wrapper.find('input[type="password"]').setValue('demo1234')
  await wrapper.find('input[type="checkbox"]').setValue(true)
  return { wrapper, router, store: useGoEatsStore() }
}

beforeEach(() => {
  post.mockReset()
  get.mockReset()
  get.mockResolvedValue({ data: [] })
})

describe('register as merchant or courier (RF-18)', () => {
  it('offers customer, merchant and courier, customer by default with no extra form', async () => {
    const { wrapper } = await setup()
    expect(wrapper.find('[data-test="tipo-cliente"]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.find('[data-test="afiliacion-form"]').exists()).toBe(false)
    await wrapper.find('[data-test="tipo-comercio"]').trigger('click')
    expect(wrapper.find('[data-test="afil-categoria"]').exists()).toBe(true)
    await wrapper.find('[data-test="tipo-repartidor"]').trigger('click')
    expect(wrapper.find('[data-test="afil-vehiculo"]').exists()).toBe(true)
    expect(wrapper.find('[data-test="afil-categoria"]').exists()).toBe(false)
  })

  it('an incomplete merchant form blocks the registration before any request', async () => {
    const { wrapper } = await setup()
    await wrapper.find('[data-test="tipo-comercio"]').trigger('click')
    await wrapper.find('[data-test="login-submit"]').trigger('click')
    await flushPromises()
    expect(post).not.toHaveBeenCalled()
    expect(wrapper.find('[role="alert"]').text()).toContain('nombre de tu comercio')
  })

  it('creates the account as a customer, then sends the merchant request', async () => {
    post.mockImplementation(async (url: string) =>
      url === '/auth/register' ? session : { data: { id: 1, user_id: 1, applicant_name: 'Rosa', applicant_email: 'rosa@x.pa', kind: 'merchant', business_name: 'Fonda Rosa', category_type: 'Restaurante', zone_slug: 'bella-vista', phone: '6000-1', description: '', vehicle: null, status: 'pendiente', admin_note: null, entity_code: null } },
    )
    const { wrapper, router, store } = await setup()
    await wrapper.find('[data-test="tipo-comercio"]').trigger('click')
    await wrapper.find('[data-test="afil-nombre"]').setValue('Fonda Rosa')
    await wrapper.find('[data-test="afil-categoria"]').setValue('Restaurante')
    await wrapper.find('[data-test="afil-zona"]').setValue('bella-vista')
    await wrapper.find('[data-test="afil-telefono"]').setValue('6000-1')
    await wrapper.find('[data-test="login-submit"]').trigger('click')
    await flushPromises()
    expect(post.mock.calls.map((c) => c[0])).toEqual(['/auth/register', '/affiliations/'])
    expect(post.mock.calls[0][1]).not.toHaveProperty('role') // the role is never chosen client-side
    expect(post.mock.calls[1][1]).toMatchObject({ kind: 'merchant', business_name: 'Fonda Rosa', category_type: 'Restaurante', zone_slug: 'bella-vista' })
    expect(store.misAfiliaciones).toHaveLength(1)
    expect(router.currentRoute.value.path).toBe('/perfil') // the profile card shows the request status
  })

  it('keeps the new account and warns when only the request fails', async () => {
    post.mockImplementation(async (url: string) => {
      if (url === '/auth/register') return session
      throw Object.assign(new Error('x'), { isAxiosError: true, response: { status: 500 } })
    })
    const { wrapper, router, store } = await setup()
    await wrapper.find('[data-test="tipo-repartidor"]').trigger('click')
    await wrapper.find('[data-test="afil-nombre"]').setValue('Luis Pérez')
    await wrapper.find('[data-test="afil-vehiculo"]').setValue('Moto')
    await wrapper.find('[data-test="afil-zona"]').setValue('bella-vista')
    await wrapper.find('[data-test="afil-telefono"]').setValue('6000-2')
    await wrapper.find('[data-test="login-submit"]').trigger('click')
    await flushPromises()
    expect(store.autenticado).toBe(true)
    expect(router.currentRoute.value.path).toBe('/perfil') // where the retry form lives
    expect(store.notificacion.texto).toContain('no se pudo enviar la solicitud')
  })
})
