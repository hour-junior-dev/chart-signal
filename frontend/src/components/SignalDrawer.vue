<script setup>
import { computed, onMounted, onUnmounted, ref } from "vue";
import { AnimatePresence, Motion } from "motion-v";
import { AlertTriangle, Check, CheckCircle2, Copy, Send, X } from "lucide-vue-next";
import LiveChart from "./LiveChart.vue";

const props = defineProps({
  signal: { type: Object, default: null },
  lang: { type: String, default: "en" },
  t: { type: Object, required: true },
  busy: { type: Boolean, default: false },
});

const emit = defineEmits(["close", "markStatus", "notify"]);
const copiedKey = ref("");

const displaySource = computed(() => {
  const raw = props.signal?.source || "";
  return raw === "AI_Scanner" ? "Desk Scanner" : raw;
});

async function copyPrice(key, value) {
  try {
    await navigator.clipboard.writeText(String(value));
    copiedKey.value = key;
    setTimeout(() => {
      if (copiedKey.value === key) copiedKey.value = "";
    }, 1200);
  } catch {
    // ignore
  }
}

function onKey(e) {
  if (e.key === "Escape" && props.signal) emit("close");
}

onMounted(() => window.addEventListener("keydown", onKey));
onUnmounted(() => window.removeEventListener("keydown", onKey));
</script>

<template>
  <AnimatePresence>
    <Motion
      v-if="signal"
      key="drawer-backdrop"
      :initial="{ opacity: 0 }"
      :animate="{ opacity: 1 }"
      :exit="{ opacity: 0 }"
      :transition="{ duration: 0.2 }"
      class="fixed inset-0 z-50 flex justify-end bg-black/75 backdrop-blur-sm"
      @click.self="emit('close')"
    >
      <Motion
        key="drawer-panel"
        :initial="{ x: '100%' }"
        :animate="{ x: 0 }"
        :exit="{ x: '100%' }"
        :transition="{ type: 'spring', stiffness: 320, damping: 32 }"
        class="flex h-full w-full max-w-2xl flex-col border-l border-desk-border bg-desk-surface shadow-2xl"
      >
        <!-- Header -->
        <div class="flex items-center justify-between border-b border-desk-border px-5 py-4 sm:px-6">
          <div>
            <h2 class="text-base font-bold text-white" :class="lang === 'kh' ? 'kh-text' : ''">
              {{ t.drawer.title }} #{{ signal.id }}
            </h2>
            <p class="text-xs text-desk-muted">
              {{ signal.symbol }} · {{ signal.timeframe }} · {{ displaySource }}
            </p>
          </div>
          <button
            @click="emit('close')"
            class="rounded-xl border border-desk-border p-2 text-desk-muted transition hover:border-brand-lime/40 hover:bg-desk-elevated hover:text-white"
            aria-label="Close drawer"
          >
            <X class="h-4 w-4" />
          </button>
        </div>

        <!-- Body -->
        <div class="flex-1 space-y-5 overflow-y-auto px-5 py-5 sm:px-6">
          <LiveChart
            :symbol="signal.symbol"
            :timeframe="signal.timeframe === 'M5' || signal.timeframe === 'M1' ? '5m' : signal.timeframe"
            :signal="signal"
            :height="240"
            :compact="true"
          />

          <div class="rounded-2xl border border-desk-border bg-desk-bg p-4">
            <div class="flex items-center justify-between">
              <span class="text-lg font-bold text-white">{{ signal.direction }} {{ signal.symbol }}</span>
              <span class="num font-mono text-sm font-semibold text-brand-lime">{{ signal.confidence }}%</span>
            </div>
            <p class="mt-2 text-sm leading-relaxed text-slate-200">{{ signal.summary_en }}</p>
            <p v-if="signal.summary_kh" class="kh-text mt-2 text-sm leading-relaxed text-slate-300">{{ signal.summary_kh }}</p>
          </div>

          <!-- 1-Click Copy Prices -->
          <div class="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <button
              @click="copyPrice('entry', signal.entry_price)"
              class="rounded-xl border border-desk-border bg-desk-bg p-3 text-left transition hover:border-brand-lime/40"
            >
              <div class="flex items-center justify-between text-xs text-desk-muted">
                <span>{{ t.card.entry }}</span>
                <Check v-if="copiedKey === 'entry'" class="h-3.5 w-3.5 text-brand-lime" />
                <Copy v-else class="h-3.5 w-3.5 text-desk-muted" />
              </div>
              <div class="num mt-1 font-mono text-sm font-semibold text-white">{{ signal.entry_price }}</div>
            </button>

            <button
              @click="copyPrice('sl', signal.stop_loss)"
              class="rounded-xl border border-red-500/25 bg-red-500/5 p-3 text-left transition hover:border-red-400/50"
            >
              <div class="flex items-center justify-between text-xs text-red-300">
                <span>{{ t.card.stopLoss }}</span>
                <Check v-if="copiedKey === 'sl'" class="h-3.5 w-3.5 text-brand-lime" />
                <Copy v-else class="h-3.5 w-3.5 text-red-400/60" />
              </div>
              <div class="num mt-1 font-mono text-sm font-semibold text-red-300">{{ signal.stop_loss }}</div>
            </button>

            <button
              @click="copyPrice('tp1', signal.tp1)"
              class="rounded-xl border border-emerald-500/25 bg-emerald-500/5 p-3 text-left transition hover:border-emerald-400/50"
            >
              <div class="flex items-center justify-between text-xs text-emerald-300">
                <span>{{ t.card.tp1 }} (1:{{ signal.rr_tp1 }}R)</span>
                <Check v-if="copiedKey === 'tp1'" class="h-3.5 w-3.5 text-brand-lime" />
                <Copy v-else class="h-3.5 w-3.5 text-emerald-400/60" />
              </div>
              <div class="num mt-1 font-mono text-sm font-semibold text-emerald-300">{{ signal.tp1 }}</div>
            </button>

            <button
              @click="copyPrice('tp2', signal.tp2)"
              class="rounded-xl border border-blue-500/25 bg-blue-500/5 p-3 text-left transition hover:border-blue-400/50"
            >
              <div class="flex items-center justify-between text-xs text-blue-300">
                <span>{{ t.card.tp2 }} (1:{{ signal.rr_tp2 }}R)</span>
                <Check v-if="copiedKey === 'tp2'" class="h-3.5 w-3.5 text-brand-lime" />
                <Copy v-else class="h-3.5 w-3.5 text-blue-400/60" />
              </div>
              <div class="num mt-1 font-mono text-sm font-semibold text-blue-300">{{ signal.tp2 }}</div>
            </button>
          </div>

          <!-- Reasons & Warnings -->
          <div class="space-y-2">
            <h3 class="text-xs font-semibold uppercase tracking-wider text-desk-muted">{{ t.card.reasons }}</h3>
            <div
              v-for="(r, i) in signal.reasons || []"
              :key="`dr-${i}`"
              class="flex items-start gap-2 rounded-xl border border-desk-border bg-desk-bg p-3 text-sm leading-relaxed text-slate-200"
            >
              <CheckCircle2 class="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
              <span>{{ r }}</span>
            </div>
          </div>

          <div v-if="signal.warnings && signal.warnings.length" class="space-y-2">
            <h3 class="text-xs font-semibold uppercase tracking-wider text-amber-400">{{ t.card.warnings }}</h3>
            <div
              v-for="(w, i) in signal.warnings"
              :key="`dw-${i}`"
              class="flex items-start gap-2 rounded-xl border border-amber-500/25 bg-amber-500/10 p-3 text-sm leading-relaxed text-amber-200"
            >
              <AlertTriangle class="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
              <span>{{ w }}</span>
            </div>
          </div>

          <!-- Technical Snapshot -->
          <div v-if="signal.indicators && Object.keys(signal.indicators).length">
            <h3 class="mb-2 text-xs font-semibold uppercase tracking-wider text-desk-muted">{{ t.drawer.indicators }}</h3>
            <div class="num grid grid-cols-2 gap-2.5 font-mono text-xs sm:grid-cols-3">
              <div class="rounded-xl border border-desk-border bg-desk-bg p-3">
                <div class="text-desk-muted">RSI 14</div>
                <div class="mt-0.5 text-sm text-white">{{ signal.indicators.rsi14 }}</div>
              </div>
              <div class="rounded-xl border border-desk-border bg-desk-bg p-3">
                <div class="text-desk-muted">ADX 14</div>
                <div class="mt-0.5 text-sm text-white">{{ signal.indicators.adx14 }}</div>
              </div>
              <div class="rounded-xl border border-desk-border bg-desk-bg p-3">
                <div class="text-desk-muted">ATR 14</div>
                <div class="mt-0.5 text-sm text-white">{{ signal.indicators.atr14 }}</div>
              </div>
              <div class="rounded-xl border border-desk-border bg-desk-bg p-3">
                <div class="text-desk-muted">EMA 20</div>
                <div class="mt-0.5 text-sm text-white">{{ signal.indicators.ema20 }}</div>
              </div>
              <div class="rounded-xl border border-desk-border bg-desk-bg p-3">
                <div class="text-desk-muted">EMA 50</div>
                <div class="mt-0.5 text-sm text-white">{{ signal.indicators.ema50 }}</div>
              </div>
              <div class="rounded-xl border border-desk-border bg-desk-bg p-3">
                <div class="text-desk-muted">HTF Bias</div>
                <div class="mt-0.5 text-sm text-slate-100">{{ signal.indicators.htf_bias }}</div>
              </div>
            </div>
          </div>

          <!-- Actions -->
          <div v-if="signal.id > 0" class="border-t border-desk-border pt-4">
            <h3 class="mb-3 text-xs font-semibold uppercase tracking-wider text-desk-muted">{{ t.drawer.actions }}</h3>
            <div class="grid grid-cols-2 gap-2.5">
              <button
                :disabled="busy"
                @click="emit('markStatus', signal.id, 'TP1_HIT')"
                class="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-2.5 text-xs font-semibold text-emerald-300 transition hover:bg-emerald-500/20 disabled:opacity-50"
              >
                {{ t.drawer.markTp1 }}
              </button>
              <button
                :disabled="busy"
                @click="emit('markStatus', signal.id, 'TP2_HIT')"
                class="rounded-xl border border-blue-500/30 bg-blue-500/10 px-3 py-2.5 text-xs font-semibold text-blue-300 transition hover:bg-blue-500/20 disabled:opacity-50"
              >
                {{ t.drawer.markTp2 }}
              </button>
              <button
                :disabled="busy"
                @click="emit('markStatus', signal.id, 'SL_HIT')"
                class="rounded-xl border border-red-500/30 bg-red-500/10 px-3 py-2.5 text-xs font-semibold text-red-300 transition hover:bg-red-500/20 disabled:opacity-50"
              >
                {{ t.drawer.markSl }}
              </button>
              <button
                :disabled="busy"
                @click="emit('markStatus', signal.id, 'BREAKEVEN')"
                class="rounded-xl border border-desk-border bg-desk-elevated px-3 py-2.5 text-xs font-semibold text-slate-200 transition hover:border-brand-lime/40 hover:text-white disabled:opacity-50"
              >
                {{ t.drawer.markBe }}
              </button>
            </div>
            <button
              :disabled="busy"
              @click="emit('notify', signal.id)"
              class="mt-3 flex w-full items-center justify-center gap-2 rounded-xl border border-desk-border bg-desk-elevated px-4 py-2.5 text-sm font-semibold text-slate-100 transition hover:border-brand-lime/40 hover:bg-desk-surface disabled:opacity-50"
            >
              <Send class="h-4 w-4 text-brand-lime" />
              {{ t.drawer.resendTg }}
            </button>
          </div>
        </div>
      </Motion>
    </Motion>
  </AnimatePresence>
</template>
