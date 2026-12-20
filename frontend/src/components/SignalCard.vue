<script setup>
import { computed, ref } from "vue";
import { Motion } from "motion-v";
import { AlertTriangle, Check, CheckCircle2, Clock, Copy, MinusCircle, TrendingDown, TrendingUp } from "lucide-vue-next";

const props = defineProps({
  signal: { type: Object, required: true },
  lang: { type: String, default: "en" },
  t: { type: Object, required: true },
  index: { type: Number, default: 0 },
  livePrice: { type: Number, default: null },
});

const emit = defineEmits(["select"]);
const copiedKey = ref("");

const isBuy = computed(() => props.signal.direction === "BUY");
const isSell = computed(() => props.signal.direction === "SELL");

const directionBadgeClass = computed(() => {
  if (isBuy.value) return "bg-emerald-500/15 text-emerald-300 border-emerald-500/30";
  if (isSell.value) return "bg-red-500/15 text-red-300 border-red-500/30";
  return "bg-amber-500/15 text-amber-300 border-amber-500/30";
});

const statusBadgeClass = computed(() => {
  const s = props.signal.status;
  if (s === "TP2_HIT" || s === "TP1_HIT") return "bg-emerald-500/15 text-emerald-300 border-emerald-500/25";
  if (s === "SL_HIT") return "bg-red-500/15 text-red-300 border-red-500/25";
  if (s === "OPEN") return "bg-desk-elevated text-slate-100 border-desk-border";
  return "bg-desk-surface text-desk-muted border-desk-border";
});

const displaySource = computed(() => (props.signal.source === "AI_Scanner" ? "Desk Scanner" : props.signal.source || ""));

const displayEngine = computed(() => {
  const raw = props.signal.engine_mode || "";
  if (raw.toLowerCase().includes("gemini")) return "Desk Model";
  if (raw.toLowerCase().includes("rule")) return "Structure Engine";
  return raw;
});

const summaryText = computed(() =>
  props.lang === "kh" && props.signal.summary_kh ? props.signal.summary_kh : props.signal.summary_en
);

// Visual SL -> Entry -> TP1 -> TP2 Ladder (normalized 0% at SL to 100% at TP2)
const ladder = computed(() => {
  if (!isBuy.value && !isSell.value) return null;
  const entry = Number(props.signal.entry_price);
  const sl = Number(props.signal.stop_loss);
  const tp1 = Number(props.signal.tp1);
  const tp2 = Number(props.signal.tp2);
  const totalSpan = Math.abs(tp2 - sl);
  if (!totalSpan || !Number.isFinite(totalSpan)) return null;

  const pct = (p) => {
    const raw = isBuy.value ? ((p - sl) / totalSpan) * 100 : ((sl - p) / totalSpan) * 100;
    return Math.max(0, Math.min(100, raw));
  };

  const entryPct = pct(entry);
  const tp1Pct = pct(tp1);
  let livePct = null;
  let floatingR = null;
  const risk = Math.abs(entry - sl);
  if (props.livePrice && risk > 0 && (props.signal.status === "OPEN" || props.signal.status === "TP1_HIT")) {
    livePct = pct(props.livePrice);
    floatingR = isBuy.value ? (props.livePrice - entry) / risk : (entry - props.livePrice) / risk;
  }

  return { entryPct, tp1Pct, livePct, floatingR };
});

async function copyPrice(e, key, value) {
  e.stopPropagation();
  try {
    await navigator.clipboard.writeText(String(value));
    copiedKey.value = key;
    setTimeout(() => {
      if (copiedKey.value === key) copiedKey.value = "";
    }, 1200);
  } catch {
    // ignore clipboard permission errors
  }
}

function formatKhTime(iso) {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString("en-GB", {
      timeZone: "Asia/Phnom_Penh",
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso.slice(0, 16);
  }
}
</script>

<template>
  <Motion
    as="article"
    :initial="{ opacity: 0, y: 8 }"
    :animate="{ opacity: 1, y: 0 }"
    :transition="{ duration: 0.22, delay: Math.min(index * 0.035, 0.18), ease: 'easeOut' }"
    @click="emit('select', signal)"
    class="desk-panel desk-panel-interactive group cursor-pointer rounded-2xl p-5"
  >
    <!-- Header row -->
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div class="flex items-center gap-3">
        <span
          class="inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-semibold"
          :class="directionBadgeClass"
        >
          <TrendingUp v-if="isBuy" class="h-3.5 w-3.5" />
          <TrendingDown v-else-if="isSell" class="h-3.5 w-3.5" />
          <MinusCircle v-else class="h-3.5 w-3.5" />
          {{ signal.direction }}
        </span>
        <div>
          <div class="flex flex-wrap items-center gap-2">
            <h3 class="text-base font-bold text-white">{{ signal.symbol }}</h3>
            <span class="rounded border border-desk-border bg-desk-elevated px-1.5 py-0.5 font-mono text-xs text-slate-300">
              {{ signal.timeframe }}
            </span>
            <span class="rounded bg-desk-elevated px-2 py-0.5 text-xs text-slate-300">
              {{ displaySource }}
            </span>
          </div>
          <p class="mt-0.5 text-xs text-desk-muted">{{ signal.regime }}</p>
        </div>
      </div>

      <div class="flex items-center gap-3">
        <div
          v-if="signal.max_favorable_r != null || signal.max_adverse_r != null"
          class="hidden items-center gap-1.5 font-mono text-[11px] sm:flex"
        >
          <span
            v-if="signal.max_favorable_r != null"
            class="num rounded border border-emerald-500/25 bg-emerald-500/10 px-1.5 py-0.5 text-emerald-300"
            title="Max Favorable Excursion (R)"
          >
            MFE +{{ Number(signal.max_favorable_r).toFixed(2) }}R
          </span>
          <span
            v-if="signal.max_adverse_r != null"
            class="num rounded border border-red-500/25 bg-red-500/10 px-1.5 py-0.5 text-red-300"
            title="Max Adverse Excursion (R)"
          >
            MAE -{{ Number(signal.max_adverse_r).toFixed(2) }}R
          </span>
        </div>
        <span class="rounded-md border px-2 py-1 text-xs font-semibold" :class="statusBadgeClass">
          {{ signal.status }}
          <span v-if="signal.result_r !== null && signal.result_r !== undefined" class="num ml-1 font-mono">
            ({{ signal.result_r >= 0 ? "+" : "" }}{{ signal.result_r }}R)
          </span>
        </span>
        <div class="text-right">
          <div class="text-[11px] text-desk-muted">{{ t.card.confidence }}</div>
          <div class="num font-mono text-sm font-bold text-white">{{ signal.confidence }}%</div>
        </div>
      </div>
    </div>

    <!-- Visual SL -> Entry -> TP1 -> TP2 Price Ladder (BUY/SELL only) -->
    <div v-if="ladder && (isBuy || isSell)" class="mt-4">
      <div class="mb-1.5 flex items-center justify-between font-mono text-[11px] text-desk-muted">
        <span class="text-red-400/90">SL</span>
        <span
          v-if="ladder.floatingR !== null"
          class="num font-semibold"
          :class="ladder.floatingR >= 0 ? 'text-emerald-400' : 'text-red-400'"
        >
          Live: {{ livePrice }} ({{ ladder.floatingR >= 0 ? "+" : "" }}{{ ladder.floatingR.toFixed(2) }}R)
        </span>
        <span v-else class="text-desk-muted">1:{{ signal.rr_tp1 }}R → 1:{{ signal.rr_tp2 }}R</span>
        <span class="text-blue-400/90">TP2</span>
      </div>
      <div class="relative h-2 w-full overflow-hidden rounded-full bg-desk-bg ring-1 ring-desk-border">
        <!-- SL risk zone -->
        <div
          class="absolute inset-y-0 left-0 bg-red-500/35"
          :style="{ width: `${ladder.entryPct}%` }"
        ></div>
        <!-- Entry to TP1 zone -->
        <div
          class="absolute inset-y-0 bg-emerald-500/35"
          :style="{ left: `${ladder.entryPct}%`, width: `${Math.max(0, ladder.tp1Pct - ladder.entryPct)}%` }"
        ></div>
        <!-- TP1 to TP2 runner zone -->
        <div
          class="absolute inset-y-0 bg-blue-500/35"
          :style="{ left: `${ladder.tp1Pct}%`, width: `${Math.max(0, 100 - ladder.tp1Pct)}%` }"
        ></div>
        <!-- Entry marker tick -->
        <div
          class="absolute inset-y-0 w-0.5 bg-slate-200"
          :style="{ left: `${ladder.entryPct}%` }"
        ></div>
        <!-- TP1 marker tick -->
        <div
          class="absolute inset-y-0 w-0.5 bg-emerald-400"
          :style="{ left: `${ladder.tp1Pct}%` }"
        ></div>
        <!-- Live price dot -->
        <div
          v-if="ladder.livePct !== null"
          class="absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-white ring-2 ring-desk-bg transition-all duration-300"
          :style="{ left: `${ladder.livePct}%` }"
        ></div>
      </div>
    </div>

    <!-- 1-Click Copy Price Grid (BUY/SELL only — never show fake levels on WAIT) -->
    <div v-if="isBuy || isSell" class="mt-3.5 grid grid-cols-2 gap-2 sm:grid-cols-4">
      <button
        type="button"
        @click="copyPrice($event, 'entry', signal.entry_price)"
        class="group/p rounded-xl border border-desk-border bg-desk-bg p-2.5 text-left transition hover:border-brand-lime/40"
        title="Click to copy Entry"
      >
        <div class="flex items-center justify-between text-[11px] text-desk-muted">
          <span>{{ t.card.entry }}</span>
          <Check v-if="copiedKey === 'entry'" class="h-3 w-3 text-brand-lime" />
          <Copy v-else class="h-3 w-3 opacity-0 transition group-hover/p:opacity-100" />
        </div>
        <div class="num mt-0.5 font-mono text-sm font-semibold text-white">{{ signal.entry_price }}</div>
      </button>

      <button
        type="button"
        @click="copyPrice($event, 'sl', signal.stop_loss)"
        class="group/p rounded-xl border border-red-500/20 bg-red-500/5 p-2.5 text-left transition hover:border-red-400/50"
        title="Click to copy Stop Loss"
      >
        <div class="flex items-center justify-between text-[11px] text-red-300/80">
          <span>{{ t.card.stopLoss }}</span>
          <Check v-if="copiedKey === 'sl'" class="h-3 w-3 text-brand-lime" />
          <Copy v-else class="h-3 w-3 opacity-0 transition group-hover/p:opacity-100" />
        </div>
        <div class="num mt-0.5 font-mono text-sm font-semibold text-red-300">{{ signal.stop_loss }}</div>
      </button>

      <button
        type="button"
        @click="copyPrice($event, 'tp1', signal.tp1)"
        class="group/p rounded-xl border border-emerald-500/20 bg-emerald-500/5 p-2.5 text-left transition hover:border-emerald-400/50"
        title="Click to copy Target 1"
      >
        <div class="flex items-center justify-between text-[11px] text-emerald-300/80">
          <span>{{ t.card.tp1 }}</span>
          <Check v-if="copiedKey === 'tp1'" class="h-3 w-3 text-brand-lime" />
          <Copy v-else class="h-3 w-3 opacity-0 transition group-hover/p:opacity-100" />
        </div>
        <div class="num mt-0.5 font-mono text-sm font-semibold text-emerald-300">{{ signal.tp1 }}</div>
      </button>

      <button
        type="button"
        @click="copyPrice($event, 'tp2', signal.tp2)"
        class="group/p rounded-xl border border-blue-500/20 bg-blue-500/5 p-2.5 text-left transition hover:border-blue-400/50"
        title="Click to copy Target 2"
      >
        <div class="flex items-center justify-between text-[11px] text-blue-300/80">
          <span>{{ t.card.tp2 }}</span>
          <Check v-if="copiedKey === 'tp2'" class="h-3 w-3 text-brand-lime" />
          <Copy v-else class="h-3 w-3 opacity-0 transition group-hover/p:opacity-100" />
        </div>
        <div class="num mt-0.5 font-mono text-sm font-semibold text-blue-300">{{ signal.tp2 }}</div>
      </button>
    </div>

    <!-- Summary -->
    <p class="mt-3.5 text-sm leading-relaxed text-slate-200" :class="lang === 'kh' ? 'kh-text' : ''">
      {{ summaryText }}
    </p>

    <!-- Reasons & Warnings Pills -->
    <div class="mt-3 flex flex-wrap gap-1.5">
      <span
        v-for="(reason, i) in (signal.reasons || []).slice(0, 2)"
        :key="`r-${i}`"
        class="inline-flex items-center gap-1.5 rounded-md border border-desk-border bg-desk-elevated px-2.5 py-1 text-xs text-slate-300"
      >
        <CheckCircle2 class="h-3.5 w-3.5 shrink-0 text-emerald-400" />
        <span class="line-clamp-1">{{ reason }}</span>
      </span>
      <span
        v-for="(warn, i) in (signal.warnings || []).slice(0, 1)"
        :key="`w-${i}`"
        class="inline-flex items-center gap-1.5 rounded-md border border-amber-500/25 bg-amber-500/10 px-2.5 py-1 text-xs text-amber-300"
      >
        <AlertTriangle class="h-3.5 w-3.5 shrink-0 text-amber-400" />
        <span class="line-clamp-1">{{ warn }}</span>
      </span>
    </div>

    <!-- Footer meta -->
    <div class="mt-4 flex items-center justify-between border-t border-desk-border pt-3 text-xs text-desk-muted">
      <span class="inline-flex items-center gap-1.5">
        <Clock class="h-3.5 w-3.5" />
        {{ formatKhTime(signal.opened_at) }} GMT+7
      </span>
      <span class="text-desk-muted transition-colors group-hover:text-brand-lime">
        {{ displayEngine }} →
      </span>
    </div>
  </Motion>
</template>
