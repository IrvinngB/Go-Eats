<script setup>
import { computed } from 'vue'
import { useGoEatsStore } from '../stores/useGoEatsStore'
import { CATEGORIAS_COMERCIO, VEHICULOS } from './afiliacion'

const props = defineProps({
  tipo: { type: String, required: true }, // 'comercio' | 'repartidor'
  modelValue: { type: Object, required: true },
  idPrefix: { type: String, default: 'afil' },
})
const emit = defineEmits(['update:modelValue'])

const store = useGoEatsStore()
const esComercio = computed(() => props.tipo === 'comercio')
const set = (clave, valor) => emit('update:modelValue', { ...props.modelValue, [clave]: valor })
const id = (n) => `${props.idPrefix}-${n}`
</script>

<template>
  <div class="cx-stack" style="gap: 12px" data-test="afiliacion-form">
    <div>
      <label class="cx-label" :for="id('nombre')">{{ esComercio ? 'Nombre del comercio' : 'Tu nombre como repartidor' }}</label>
      <div class="cx-field">
        <input :id="id('nombre')" class="cx-input" maxlength="150" :value="modelValue.nombre" data-test="afil-nombre" @input="set('nombre', $event.target.value)" />
      </div>
    </div>

    <div v-if="esComercio">
      <label class="cx-label" :for="id('categoria')">Categoría</label>
      <div class="cx-field">
        <select :id="id('categoria')" class="cx-input" :value="modelValue.categoria" data-test="afil-categoria" @change="set('categoria', $event.target.value)">
          <option value="" disabled>Elige una categoría</option>
          <option v-for="c in CATEGORIAS_COMERCIO" :key="c" :value="c">{{ c }}</option>
        </select>
      </div>
    </div>
    <div v-else>
      <label class="cx-label" :for="id('vehiculo')">Vehículo</label>
      <div class="cx-field">
        <select :id="id('vehiculo')" class="cx-input" :value="modelValue.vehiculo" data-test="afil-vehiculo" @change="set('vehiculo', $event.target.value)">
          <option value="" disabled>Elige tu vehículo</option>
          <option v-for="v in VEHICULOS" :key="v" :value="v">{{ v }}</option>
        </select>
      </div>
    </div>

    <div>
      <label class="cx-label" :for="id('zona')">{{ esComercio ? 'Zona del comercio' : 'Zona donde repartes' }}</label>
      <div class="cx-field">
        <select :id="id('zona')" class="cx-input" :value="modelValue.zona" data-test="afil-zona" @change="set('zona', $event.target.value)">
          <option value="" disabled>Elige una zona</option>
          <option v-for="z in store.zonas" :key="z.id" :value="z.id">{{ z.nombre }}</option>
        </select>
      </div>
    </div>

    <div>
      <label class="cx-label" :for="id('telefono')">Teléfono de contacto</label>
      <div class="cx-field">
        <input :id="id('telefono')" class="cx-input" type="tel" maxlength="40" placeholder="6000-0000" :value="modelValue.telefono" data-test="afil-telefono" @input="set('telefono', $event.target.value)" />
      </div>
    </div>

    <div v-if="esComercio">
      <label class="cx-label" :for="id('descripcion')">Cuéntanos de tu comercio (opcional)</label>
      <div class="cx-field">
        <input :id="id('descripcion')" class="cx-input" maxlength="500" :value="modelValue.descripcion" data-test="afil-descripcion" @input="set('descripcion', $event.target.value)" />
      </div>
    </div>
  </div>
</template>
