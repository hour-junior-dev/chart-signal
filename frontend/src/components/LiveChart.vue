<script setup>
import { onMounted, onUnmounted, ref, watch } from "vue";
import { createChart, CandlestickSeries, LineSeries, LineStyle, ColorType } from "lightweight-charts";
import { RefreshCw } from "lucide-vue-next";
import { api, subscribeStream } from "../api/client";

const props = defineProps({
  symbol: { type: String, default: "XAUUSD" },
  timeframe: { type: String, default: "15m" },
  symbols: { type: Array, default: () => ["XAUUSD", "BTCUSDT", "ETHUSDT", "SOLUSDT", "EURUSD"] },
  timeframes: { type: Array, default: () => ["5m", "15m", "1h", "4h"] },
  signal: { type: Object, default: null },
  height: { type: Number, default: 500 },
  compact: { type: Boolean, default: false },
  showToolbar: { type: Boolean, default: false },
  seamless: { type: Boolean, default: false },
});

const emit = defineEmits(["update:symbol", "update:timeframe"]);

const chartEl = ref(null);
const loading = ref(false);
const dataSource = ref("");
const lastPrice = ref(null);
const showEma = ref(true);

let chart = null;
let candleSeries = null;
let ema20Series = null;
let ema50Series = null;
let priceLines = [];
let resizeObserver = null;
let cachedCandles = [];
let tickTimer = null;
let unsubTickStream = null;
let lastSseTickMs = 0;
let requestSeq = 0;
let lastReloadBucket = 0;

const TF_SECONDS = { "5m": 300, "15m": 900, "1h": 3600, "4h": 14400 };

function applyLiveTickPrice(p) {
  if (!candleSeries || !cachedCandles.length || !Number.isFinite(p) || p <= 0) return;
  const curLast = cachedCandles[cachedCandles.length - 1];
  const updated = {
    time: curLast.time,
    open: curLast.open,
    high: Math.max(curLast.high, p),
    low: Math.min(curLast.low, p),
    close: p,
  };
  cachedCandles[cachedCandles.length - 1] = updated;
  candleSeries.update(updated);
  lastPrice.value = p;
}

async function pollLiveTick() {
  if (document.hidden || !candleSeries || !cachedCandles.length || loading.value) return;
  const sym = props.symbol;
  const seq = requestSeq;
  try {
    const tfSec = TF_SECONDS[props.timeframe] || 900;
    const nowBucketKh = Math.floor((Math.floor(Date.now() / 1000) + 7 * 3600) / tfSec) * tfSec;
    const last = cachedCandles[cachedCandles.length - 1];

    // If a new timeframe bar started, reload once per bucket (avoids weekend/closed-market reload loops)
    if (nowBucketKh > last.time && nowBucketKh !== lastReloadBucket) {
      lastReloadBucket = nowBucketKh;
      await loadChartData();
      return;
    }

    // Skip HTTP polling when SSE stream is actively pushing ticks for this symbol
    if (Date.now() - lastSseTickMs < 4000) return;

    const res = await api.price(sym);
    // Guard against symbol/timeframe switch while request was in flight
    if (seq !== requestSeq || sym !== props.symbol || !cachedCandles.length) return;
    applyLiveTickPrice(Number(res.price));
  } catch {
    // keep current bar
  }
}

function calcEmaSeries(candles, period) {
  if (!candles.length) return [];
  const k = 2 / (period + 1);
  let ema = candles[0].close;
  return candles.map((c, idx) => {
    ema = idx === 0 ? c.close : c.close * k + ema * (1 - k);
    return { time: c.time, value: Number(ema.toFixed(5)) };
  });
}

function updateEmaVisibility() {
  if (!ema20Series || !ema50Series) return;
  if (showEma.value && cachedCandles.length >= 20) {
    ema20Series.setData(calcEmaSeries(cachedCandles, 20));
    ema50Series.setData(calcEmaSeries(cachedCandles, 50));
  } else {
    ema20Series.setData([]);
    ema50Series.setData([]);
  }
}

function toggleEma() {
  showEma.value = !showEma.value;
  updateEmaVisibility();
}

function clearPriceLines() {
  if (!candleSeries) return;
  for (const line of priceLines) {
    try {
      candleSeries.removePriceLine(line);
    } catch {
      // ignore
    }
  }
  priceLines = [];
}

function drawSignalLines() {
  clearPriceLines();
  if (!candleSeries || !props.signal) return;
  const s = props.signal;
  if (s.direction !== "BUY" && s.direction !== "SELL") return;
  if (s.symbol && s.symbol.toUpperCase() !== props.symbol.toUpperCase()) return;

  const defs = [
    {
      price: Number(s.entry_price),
      color: "#E2E8F0",
      lineStyle: LineStyle.Dashed,
      title: `ENTRY ${s.direction}`,
    },
    {
      price: Number(s.stop_loss),
      color: "#EF4444",
      lineStyle: LineStyle.Solid,
      title: "SL",
    },
    {
      price: Number(s.tp1),
      color: "#10B981",
      lineStyle: LineStyle.Dashed,
      title: `TP1 (1:${s.rr_tp1}R)`,
    },
    {
      price: Number(s.tp2),
      color: "#60A5FA",
      lineStyle: LineStyle.Solid,
      title: `TP2 (1:${s.rr_tp2}R)`,
    },
  ];

  for (const d of defs) {
    if (!Number.isFinite(d.price) || d.price <= 0) continue;
    const pl = candleSeries.createPriceLine({
      price: d.price,
      color: d.color,
      lineWidth: 1,
      lineStyle: d.lineStyle,
      axisLabelVisible: true,
      title: d.title,
    });
    priceLines.push(pl);
  }
}

async function loadChartData() {
  if (!candleSeries) return;
  const seq = ++requestSeq;
  const sym = props.symbol;
  loading.value = true;
  cachedCandles = [];
  clearPriceLines();
  try {
    const tf = ["5m", "15m", "1h", "4h"].includes(props.timeframe) ? props.timeframe : "15m";
    const res = await api.candles(sym, tf, props.compact ? 90 : 180);
    // Ignore stale response if user already switched symbol/timeframe
    if (seq !== requestSeq || !candleSeries) return;
    dataSource.value = res.data_source || "";
    const candles = res.candles || [];
    cachedCandles = candles;
    if (candles.length) {
      candleSeries.setData(candles);
      lastPrice.value = candles[candles.length - 1].close;
      updateEmaVisibility();
      chart.priceScale("right").applyOptions({ autoScale: true });
      chart.timeScale().fitContent();
      drawSignalLines();
    } else {
      candleSeries.setData([]);
      ema20Series?.setData([]);
      ema50Series?.setData([]);
    }
  } catch {
    // silent fallback
  } finally {
    if (seq === requestSeq) loading.value = false;
  }
}

onMounted(async () => {
  if (!chartEl.value) return;
  chart = createChart(chartEl.value, {
    height: props.height,
    layout: {
      background: { type: ColorType.Solid, color: "#0E1217" },
      textColor: "#848E9C",
      fontFamily: '"JetBrains Mono", Inter, monospace',
      fontSize: 12,
    },
    grid: {
      vertLines: { color: "rgba(35, 43, 54, 0.55)" },
      horzLines: { color: "rgba(35, 43, 54, 0.55)" },
    },
    crosshair: {
      vertLine: { color: "rgba(240, 185, 11, 0.4)", labelBackgroundColor: "#1B222C" },
      horzLine: { color: "rgba(240, 185, 11, 0.4)", labelBackgroundColor: "#1B222C" },
    },
    rightPriceScale: {
      borderColor: "#232B36",
    },
    timeScale: {
      borderColor: "#232B36",
      timeVisible: true,
      secondsVisible: false,
    },
  });

  candleSeries = chart.addSeries(CandlestickSeries, {
    upColor: "#10B981",
    downColor: "#EF4444",
    borderUpColor: "#10B981",
    borderDownColor: "#EF4444",
    wickUpColor: "#10B981",
    wickDownColor: "#EF4444",
  });

  ema20Series = chart.addSeries(LineSeries, {
    color: "rgba(245, 158, 11, 0.8)",
    lineWidth: 1,
    priceLineVisible: false,
    lastValueVisible: false,
  });

  ema50Series = chart.addSeries(LineSeries, {
    color: "rgba(96, 165, 250, 0.8)",
    lineWidth: 1,
    priceLineVisible: false,
    lastValueVisible: false,
  });

  resizeObserver = new ResizeObserver((entries) => {
    for (const entry of entries) {
      if (chart && entry.contentRect.width > 0) {
        chart.applyOptions({ width: Math.floor(entry.contentRect.width) });
      }
    }
  });
  resizeObserver.observe(chartEl.value);

  await loadChartData();
  tickTimer = setInterval(pollLiveTick, 3000);
  unsubTickStream = subscribeStream({
    tick: (tk) => {
      if (document.hidden || loading.value) return;
      if (String(tk.symbol || "").toUpperCase() !== props.symbol.toUpperCase()) return;
      lastSseTickMs = Date.now();
      applyLiveTickPrice(Number(tk.mid));
    },
  });
});

onUnmounted(() => {
  if (tickTimer) clearInterval(tickTimer);
  if (unsubTickStream) unsubTickStream();
  if (resizeObserver) resizeObserver.disconnect();
  if (chart) chart.remove();
  chart = null;
  candleSeries = null;
  ema20Series = null;
  ema50Series = null;
});

watch(
  () => [props.symbol, props.timeframe],
  () => loadChartData()
);

watch(
  () => props.signal,
  () => drawSignalLines(),
  { deep: true }
);
</script>

<template>
  <div :class="seamless ? 'overflow-hidden' : 'desk-panel overflow-hidden rounded-2xl'">
    <!-- Unified Institutional Chart Toolbar -->
    <div class="flex flex-wrap items-center justify-between gap-2.5 border-b border-desk-border px-4 py-2.5">
      <div class="flex flex-wrap items-center gap-2.5">
        <!-- Active symbol badge (no duplicate 5-symbol bar since Top Bar switches pairs) -->
        <div v-if="showToolbar" class="flex items-center gap-2">
          <span class="h-2 w-2 rounded-full bg-brand-lime"></span>
          <span class="font-mono text-sm font-bold text-white">{{ symbol }}</span>
        </div>

        <div v-else-if="!seamless" class="flex items-center gap-2">
          <span class="h-2 w-2 rounded-full bg-emerald-500"></span>
          <span class="font-mono text-sm font-bold text-white">{{ symbol }}</span>
          <span class="rounded border border-desk-border bg-desk-elevated px-2 py-0.5 font-mono text-xs text-slate-200">
            {{ timeframe }}
          </span>
        </div>

        <div v-else class="flex items-center gap-2 text-[11px] text-desk-muted">
          <span class="font-mono uppercase tracking-wider">{{ timeframe }} CANDLES</span>
          <span
            v-if="signal && (signal.direction === 'BUY' || signal.direction === 'SELL') && signal.symbol === symbol"
            class="num hidden font-mono sm:inline"
          >
            · E {{ signal.entry_price }} · SL {{ signal.stop_loss }} · TP1 {{ signal.tp1 }}
          </span>
        </div>

        <span v-if="showToolbar" class="hidden h-4 w-px bg-desk-border sm:inline-block"></span>

        <!-- Timeframe pills when toolbar enabled (text + underline active state) -->
        <div v-if="showToolbar" class="flex items-center gap-2.5">
          <button
            v-for="tf in timeframes"
            :key="tf"
            @click="emit('update:timeframe', tf)"
            class="border-b-2 px-0.5 py-1 font-mono text-xs transition-colors"
            :class="
              timeframe === tf
                ? 'border-brand-lime font-bold text-white'
                : 'border-transparent font-medium text-desk-muted hover:text-slate-200'
            "
          >
            {{ tf }}
          </button>
        </div>

        <span v-if="lastPrice && !seamless" class="num ml-1 font-mono text-xs font-semibold text-slate-200">
          {{ lastPrice }}
        </span>
      </div>

      <!-- Right controls: EMA 20/50 toggle + levels legend + refresh -->
      <div class="flex flex-wrap items-center gap-2">
        <button
          @click="toggleEma"
          class="inline-flex items-center gap-1.5 px-1.5 py-1 font-mono text-[11px] transition-colors"
          :class="showEma ? 'font-semibold text-white' : 'font-medium text-zinc-500 hover:text-zinc-300'"
        >
          <span class="h-1.5 w-1.5 rounded-full bg-amber-400"></span>
          <span class="h-1.5 w-1.5 rounded-full bg-blue-400"></span>
          <span>EMA 20/50</span>
        </button>

        <div
          v-if="signal && (signal.direction === 'BUY' || signal.direction === 'SELL') && signal.symbol === symbol && !compact"
          class="num hidden items-center gap-2.5 font-mono text-[11px] 2xl:flex"
        >
          <span class="text-slate-300">E {{ signal.entry_price }}</span>
          <span class="text-red-400">SL {{ signal.stop_loss }}</span>
          <span class="text-emerald-400">TP1 {{ signal.tp1 }}</span>
          <span class="text-blue-400">TP2 {{ signal.tp2 }}</span>
        </div>

        <button
          @click="loadChartData"
          :disabled="loading"
          class="inline-flex items-center rounded-md border border-desk-border bg-desk-elevated p-1.5 text-slate-300 transition hover:border-slate-500 hover:text-white disabled:opacity-50"
          title="Refresh candles"
        >
          <RefreshCw class="h-3.5 w-3.5" :class="loading ? 'animate-spin' : ''" />
        </button>
      </div>
    </div>

    <div class="relative w-full bg-[#0E1217]">
      <div ref="chartEl" class="w-full" :style="{ height: `${height}px` }"></div>
      <div
        v-if="loading && !lastPrice"
        class="pointer-events-none absolute inset-0 flex flex-col justify-between p-5"
      >
        <div class="skeleton-box h-4 w-40 rounded"></div>
        <div class="skeleton-box h-56 w-full rounded-lg opacity-40"></div>
      </div>
    </div>

    <!-- Subtle footer strip -->
    <div
      v-if="dataSource && !compact"
      class="flex items-center justify-between border-t border-desk-border/80 bg-desk-surface/80 px-4 py-1.5 text-[11px] text-desk-muted"
    >
      <span>{{ dataSource }}</span>
      <span class="font-mono">GMT+7 (Asia/Phnom_Penh)</span>
    </div>
  </div>
</template>
