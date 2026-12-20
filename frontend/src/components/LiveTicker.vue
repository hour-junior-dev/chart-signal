<script setup>
import { ref, watch } from "vue";

const props = defineProps({
  items: { type: Array, default: () => [] },
  activeSymbol: { type: String, default: "XAUUSD" },
});

const emit = defineEmits(["select"]);

const prevPrices = new Map();
const flashMap = ref({});

watch(
  () => props.items,
  (list) => {
    const nextFlash = {};
    for (const item of list || []) {
      if (item.price === null || item.price === undefined) continue;
      const prev = prevPrices.get(item.symbol);
      if (prev !== undefined && prev !== item.price) {
        nextFlash[item.symbol] = item.price > prev ? "up" : "down";
      }
      prevPrices.set(item.symbol, item.price);
    }
    if (Object.keys(nextFlash).length) {
      flashMap.value = { ...flashMap.value, ...nextFlash };
      setTimeout(() => {
        flashMap.value = {};
      }, 480);
    }
  },
  { deep: true }
);

function fmtPrice(item) {
  if (item.price === null || item.price === undefined) return "—";
  return Number(item.price).toLocaleString(undefined, {
    minimumFractionDigits: Math.min(item.decimals || 2, 5),
    maximumFractionDigits: Math.min(item.decimals || 2, 5),
  });
}
</script>

<template>
  <div class="no-scrollbar flex min-w-0 flex-1 items-center gap-1 overflow-x-auto">
    <template v-if="items.length === 0">
      <div v-for="n in 4" :key="n" class="skeleton-box h-6 w-32 shrink-0 rounded-md"></div>
    </template>

    <template v-else>
      <button
        v-for="item in items"
        :key="item.symbol"
        @click="emit('select', item.symbol)"
        class="flex shrink-0 items-center gap-2 border-b-2 px-2.5 py-1.5 text-left transition-colors"
        :class="[
          activeSymbol === item.symbol
            ? 'border-brand-lime text-white'
            : 'border-transparent text-desk-muted hover:text-slate-100',
          flashMap[item.symbol] === 'up' ? 'price-flash-up' : '',
          flashMap[item.symbol] === 'down' ? 'price-flash-down' : '',
        ]"
      >
        <span class="font-mono text-xs font-semibold tracking-tight">{{ item.symbol }}</span>
        <span class="num font-mono text-xs font-semibold text-slate-100">{{ fmtPrice(item) }}</span>
        <span
          class="num font-mono text-[11px] font-medium"
          :class="item.change_pct >= 0 ? 'text-emerald-400' : 'text-red-400'"
        >
          {{ item.change_pct >= 0 ? "+" : "" }}{{ item.change_pct }}%
        </span>
      </button>
    </template>
  </div>
</template>
