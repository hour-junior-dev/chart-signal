<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { Motion } from "motion-v";
import {
  ArrowUpRight,
  Calculator,
  Calendar,
  ChevronDown,
  Clock,
  Crosshair,
  RefreshCw,
  ShieldCheck,
  TrendingDown,
  TrendingUp,
} from "lucide-vue-next";
import { api, subscribeStream } from "../api/client";
import LiveChart from "./LiveChart.vue";
import SignalCard from "./SignalCard.vue";

const props = defineProps({
  lang: { type: String, default: "kh" },
  t: { type: Object, required: true },
  xauTicker: { type: Object, default: null },
  signals: { type: Array, default: () => [] },
  latestScan: { type: Object, default: null },
  trackData: { type: Object, default: null },
  livePrice: { type: Number, default: null },
  newsEvents: { type: Array, default: () => [] },
  eaMatrix: { type: Object, default: null },
  eaLoading: { type: Boolean, default: false },
  scanning: { type: Boolean, default: false },
});

const emit = defineEmits(["navigate", "selectSignal", "runScan", "refreshEa"]);

const timeframe = ref("15m");
const TIMEFRAMES = ["5m", "15m", "1h", "4h"];
const expandedBot = ref(null);

// Exness XAUUSDm Position Size & Risk Calculator
const calcBalance = ref(2000);
const calcRiskPct = ref(0.4);
const calcSlPips = ref(45);

// Live Cambodia GMT+7 clock
const nowTime = ref(new Date());
let clockTimer = null;
let sessionTimer = null;
let unsubStream = null;

// Session hours come from the backend so they follow the EA inputs and US daylight saving.
const sessionWindows = ref(null);
// Live MT5 Account Equity & 2.5% Daily Drawdown Guard
const accountRisk = ref(null);

async function loadSessions() {
  try {
    sessionWindows.value = await api.sessions();
  } catch {
    // keep the last known windows
  }
}

async function loadAccountRisk() {
  try {
    accountRisk.value = await api.accountRisk();
  } catch {
    // keep last known risk snapshot
  }
}

function syncBalanceFromMt5() {
  const bal = Number(accountRisk.value?.balance || accountRisk.value?.equity || 0);
  if (bal > 0) calcBalance.value = Math.round(bal);
}

onMounted(() => {
  clockTimer = setInterval(() => {
    nowTime.value = new Date();
  }, 1000);
  loadSessions();
  loadAccountRisk();
  sessionTimer = setInterval(loadSessions, 30 * 60 * 1000);
  unsubStream = subscribeStream({
    account_risk: (snap) => {
      accountRisk.value = snap;
    },
  });
});

onUnmounted(() => {
  if (clockTimer) clearInterval(clockTimer);
  if (sessionTimer) clearInterval(sessionTimer);
  if (unsubStream) unsubStream();
});

const activeGoldSignal = computed(() => {
  if (
    props.latestScan &&
    props.latestScan.symbol === "XAUUSD" &&
    (props.latestScan.direction === "BUY" || props.latestScan.direction === "SELL")
  ) {
    return props.latestScan;
  }
  return (
    (props.signals || []).find(
      (s) =>
        s.symbol === "XAUUSD" &&
        (s.direction === "BUY" || s.direction === "SELL") &&
        (s.status === "OPEN" || s.status === "TP1_HIT")
    ) || null
  );
});

const displayResultCard = computed(() => props.latestScan || activeGoldSignal.value || null);
const recentSignals = computed(() =>
  (props.signals || []).filter((s) => s.symbol === "XAUUSD" && s.direction !== "WAIT").slice(0, 2)
);

const eaBots = computed(() => {
  const bots = props.eaMatrix?.bots || [];
  if (bots.length) {
    return bots.map((b) => ({
      name: b.bot || "EA",
      state: b.state || (props.lang === "kh" ? "កំពុងតាមដាន" : "Monitoring"),
      signal: b.signal || "WAIT",
      score: b.score ?? 0,
      checks: b.checks || [],
      levels: b.levels || null,
      ready: b.signal === "BUY" || b.signal === "SELL",
    }));
  }
  return [
    { name: "SMC_ICT_v8", state: "Scanning H1/M5...", signal: "WAIT", score: 0, checks: [], levels: null, ready: false },
    { name: "Active_Scalper_v8", state: "Scanning H1/M15/M5...", signal: "WAIT", score: 0, checks: [], levels: null, ready: false },
  ];
});

function toggleBotExpand(botName) {
  expandedBot.value = expandedBot.value === botName ? null : botName;
}

// Exness XAUUSDm: 1 pip = 0.10 move -> $10/pip per 1.00 lot
const riskUsd = computed(() => {
  const bal = Math.max(0, Number(calcBalance.value) || 0);
  const pct = Math.max(0.1, Math.min(10, Number(calcRiskPct.value) || 0));
  return Number(((bal * pct) / 100).toFixed(2));
});

const calculatedLot = computed(() => {
  const sl = Math.max(1, Number(calcSlPips.value) || 1);
  return Math.max(0.01, Number((riskUsd.value / (sl * 10)).toFixed(2)));
});

const tp1Usd = computed(() => Number((riskUsd.value * 1.5).toFixed(2)));
const tp2Usd = computed(() => Number((riskUsd.value * 3.0).toFixed(2)));

function fillFromActiveSignal() {
  const sig = activeGoldSignal.value;
  if (!sig) return;
  const diff = Math.abs(Number(sig.entry_price) - Number(sig.stop_loss));
  calcSlPips.value = Math.max(5, Math.round(diff * 10));
}

watch(activeGoldSignal, (sig) => {
  if (sig) fillFromActiveSignal();
});

const cambodiaClock = computed(() => {
  try {
    return new Intl.DateTimeFormat("en-GB", {
      timeZone: "Asia/Phnom_Penh",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    }).format(nowTime.value);
  } catch {
    return "--:--:--";
  }
});

const cambodiaHour = computed(() => {
  try {
    return Number(
      new Intl.DateTimeFormat("en-GB", {
        timeZone: "Asia/Phnom_Penh",
        hour: "2-digit",
        hour12: false,
      }).format(nowTime.value)
    );
  } catch {
    return 12;
  }
});

const pad2 = (n) => String(n).padStart(2, "0");

const marketSessions = computed(() => {
  const w = sessionWindows.value?.windows;
  if (!w) return [];
  const h = cambodiaHour.value;
  const isKh = props.lang === "kh";
  const range = (k) => `${pad2(w[k].start)}:00 – ${pad2(w[k].end)}:00`;
  const isOpen = (k) => {
    const { start, end } = w[k];
    return start <= end ? h >= start && h < end : h >= start || h < end;
  };
  return [
    {
      id: "asian",
      name: isKh ? "អាស៊ី (Asian)" : "Asian Session",
      hours: range("asian_range"),
      open: isOpen("asian_range"),
      note: isKh ? "បង្កើត Range" : "Range Build",
    },
    {
      id: "london",
      name: isKh ? "ឡុងដ៍ (London KZ)" : "London Killzone",
      hours: range("london_kz"),
      open: isOpen("london_kz"),
      note: isKh ? "សកម្មខ្លាំង" : "Prime Setup",
    },
    {
      id: "newyork",
      name: isKh ? "ញូវយ៉ក (NY KZ)" : "New York Killzone",
      hours: range("ny_kz"),
      open: isOpen("ny_kz"),
      note: isKh ? "ទំហំជួញដូរធំ" : "Peak Volume",
    },
    {
      id: "rollover",
      name: isKh ? "ផ្អាក Spread ធំ" : "Rollover Guard",
      hours: range("rollover"),
      open: isOpen("rollover"),
      isGuard: true,
      note: isKh ? "មិនចូល Order" : "Skip Entry",
    },
  ];
});

const upcomingNews = computed(() => (props.newsEvents || []).slice(0, 5));

function fmtPrice(val) {
  if (val === null || val === undefined) return "—";
  return Number(val).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}
</script>

<template>
  <div class="space-y-5">
    <!-- ROW 1: Live XAUUSD Chart + Compact 2-EA v8 (Left 66%) | 2-EA v8 Strict Scan + Lot Calculator (Right 34%) -->
    <div class="grid grid-cols-1 gap-5 xl:grid-cols-12">
      <!-- LEFT: Chart + Collapsible 2-EA v8 Compact Cards -->
      <Motion
        as="section"
        :initial="{ opacity: 0, y: 12 }"
        :animate="{ opacity: 1, y: 0 }"
        :transition="{ duration: 0.25, ease: 'easeOut' }"
        class="flex flex-col gap-5 xl:col-span-8"
      >
        <div class="bento-glow flex flex-col overflow-hidden rounded-2xl">
          <!-- Chart Header -->
          <div class="flex flex-wrap items-center justify-between gap-3 border-b border-desk-border px-5 py-3.5">
            <div class="flex flex-wrap items-baseline gap-3">
              <div class="flex items-center gap-2">
                <span class="h-2 w-2 rounded-full bg-brand-lime shadow-[0_0_8px_rgba(240,185,11,0.75)]"></span>
                <h1 class="font-mono text-base font-bold tracking-tight text-white">XAUUSD</h1>
              </div>

              <span class="num font-mono text-2xl font-bold tracking-tight text-white">
                {{ fmtPrice(xauTicker?.price ?? livePrice) }}
              </span>

              <span
                v-if="xauTicker"
                class="num inline-flex items-center gap-1 rounded-md px-2 py-0.5 font-mono text-xs font-semibold"
                :class="
                  xauTicker.change_pct >= 0
                    ? 'bg-emerald-500/15 text-emerald-400'
                    : 'bg-red-500/15 text-red-400'
                "
              >
                <TrendingUp v-if="xauTicker.change_pct >= 0" class="h-3.5 w-3.5" />
                <TrendingDown v-else class="h-3.5 w-3.5" />
                {{ xauTicker.change_pct >= 0 ? "+" : "" }}{{ xauTicker.change_pct }}%
              </span>
            </div>

            <!-- Timeframe Switcher (text + gold underline) -->
            <div class="flex items-center gap-3.5">
              <button
                v-for="tf in TIMEFRAMES"
                :key="tf"
                @click="timeframe = tf"
                class="border-b-2 pb-1 font-mono text-xs transition-colors"
                :class="
                  timeframe === tf
                    ? 'border-brand-lime font-bold text-white'
                    : 'border-transparent text-desk-muted hover:text-slate-200'
                "
              >
                {{ tf }}
              </button>
            </div>
          </div>

          <!-- Seamless Live TradingView Chart -->
          <LiveChart
            symbol="XAUUSD"
            :timeframe="timeframe"
            :signal="activeGoldSignal"
            :height="440"
            :compact="false"
            :show-toolbar="false"
            :seamless="true"
          />
        </div>

        <!-- Compact 2-EA v8 Cards (Click any card to expand full checklist on demand) -->
        <div class="desk-panel overflow-hidden rounded-2xl">
          <div class="flex items-center justify-between border-b border-desk-border px-4 py-3">
            <div class="flex items-center gap-2">
              <h2 class="text-sm font-semibold text-white">
                {{ lang === "kh" ? "ស្ថានភាព EA v8 ទាំង ២ (ចុចដើម្បីមើលលក្ខខណ្ឌ)" : "2-EA v8 Live Status (Click to inspect rules)" }}
              </h2>
              <span v-if="eaMatrix?.consensus" class="font-mono text-xs text-desk-muted">
                · {{ eaMatrix.consensus }}
              </span>
            </div>
            <button
              @click="emit('refreshEa')"
              :disabled="eaLoading"
              class="inline-flex items-center gap-1.5 text-xs font-medium text-desk-muted transition hover:text-brand-lime disabled:opacity-50"
            >
              <RefreshCw class="h-3.5 w-3.5" :class="eaLoading ? 'animate-spin' : ''" />
              <span>{{ lang === "kh" ? "ពិនិត្យឡើងវិញ" : "Refresh" }}</span>
            </button>
          </div>

          <div class="grid grid-cols-1 divide-y divide-desk-border md:grid-cols-2 md:divide-x md:divide-y-0">
            <div v-for="bot in eaBots" :key="bot.name" class="flex flex-col">
              <button
                @click="toggleBotExpand(bot.name)"
                class="flex w-full flex-col gap-2 p-4 text-left transition hover:bg-white/[0.02]"
              >
                <div class="flex items-center justify-between gap-2">
                  <div class="flex items-center gap-2">
                    <span
                      class="h-2 w-2 shrink-0 rounded-full"
                      :class="bot.ready ? 'bg-brand-lime' : 'bg-slate-600'"
                    ></span>
                    <span class="font-mono text-xs font-bold text-white">{{ bot.name }}</span>
                  </div>
                  <div class="flex items-center gap-1.5">
                    <span
                      class="rounded px-1.5 py-0.5 font-mono text-[11px] font-bold"
                      :class="
                        bot.signal === 'BUY'
                          ? 'bg-emerald-500/15 text-emerald-400'
                          : bot.signal === 'SELL'
                            ? 'bg-red-500/15 text-red-400'
                            : 'bg-desk-elevated text-desk-muted'
                      "
                    >
                      {{ bot.signal }} · {{ bot.score }}%
                    </span>
                    <ChevronDown
                      class="h-3.5 w-3.5 text-desk-muted transition-transform"
                      :class="expandedBot === bot.name ? 'rotate-180 text-brand-lime' : ''"
                    />
                  </div>
                </div>

                <!-- Slim Progress Bar -->
                <div class="h-1 w-full overflow-hidden rounded-full bg-desk-elevated">
                  <div
                    class="h-full rounded-full transition-all duration-300"
                    :class="
                      bot.signal === 'BUY'
                        ? 'bg-emerald-400'
                        : bot.signal === 'SELL'
                          ? 'bg-red-400'
                          : 'bg-brand-lime/80'
                    "
                    :style="{ width: `${Math.min(100, Math.max(4, bot.score))}%` }"
                  ></div>
                </div>

                <p class="truncate font-mono text-[11px] text-desk-muted">{{ bot.state }}</p>
              </button>

              <!-- Expandable Checklist Details (Hidden by default to keep screen ultra-clean) -->
              <div
                v-if="expandedBot === bot.name"
                class="space-y-2.5 border-t border-desk-border/70 bg-desk-bg/60 px-4 py-3 text-xs"
              >
                <ul class="space-y-1.5">
                  <li
                    v-for="(ch, ci) in bot.checks"
                    :key="ci"
                    class="flex items-start gap-1.5"
                    :class="ch.ok ? 'text-slate-200' : 'text-desk-muted/75'"
                  >
                    <span class="font-mono font-bold" :class="ch.ok ? 'text-emerald-400' : 'text-desk-muted/50'">
                      {{ ch.ok ? "✓" : "×" }}
                    </span>
                    <span class="leading-relaxed">{{ ch.label }}</span>
                  </li>
                </ul>

                <div
                  v-if="bot.levels"
                  class="num grid grid-cols-2 gap-1 border-t border-desk-border/70 pt-2 font-mono text-[11px] text-desk-muted"
                >
                  <span>Asian H: <b class="text-slate-200">{{ bot.levels.asian_high }}</b></span>
                  <span>Asian L: <b class="text-slate-200">{{ bot.levels.asian_low }}</b></span>
                  <span>PDH: <b class="text-slate-200">{{ bot.levels.pdh }}</b></span>
                  <span>PDL: <b class="text-slate-200">{{ bot.levels.pdl }}</b></span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </Motion>

      <!-- RIGHT: 2-EA v8 Strict Scan + Active Result + Exness Lot Calculator -->
      <Motion
        as="aside"
        :initial="{ opacity: 0, y: 12 }"
        :animate="{ opacity: 1, y: 0 }"
        :transition="{ duration: 0.25, delay: 0.06, ease: 'easeOut' }"
        class="flex flex-col gap-5 xl:col-span-4"
      >
        <!-- Card 1: 2-EA v8 Strict Scanner Action -->
        <div class="desk-panel rounded-2xl p-5">
          <div class="flex items-center justify-between gap-2">
            <div>
              <h2 class="text-sm font-bold text-white">
                {{ lang === "kh" ? "ស្កេនមាស 2-EA v8 (Strict)" : "Gold 2-EA v8 Scanner" }}
              </h2>
              <p class="mt-0.5 text-xs text-desk-muted">
                {{ lang === "kh" ? "SMC v8 · Scalper v8" : "SMC v8 · Scalper v8" }}
              </p>
            </div>
            <span class="rounded-md border border-desk-border bg-desk-elevated px-2 py-0.5 font-mono text-[11px] text-brand-lime">
              XAUUSD · {{ timeframe }}
            </span>
          </div>

          <button
            @click="emit('runScan', timeframe)"
            :disabled="scanning"
            class="btn-primary-lime mt-4 flex w-full items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm disabled:opacity-60"
          >
            <Crosshair class="h-4 w-4" :class="scanning ? 'animate-spin' : ''" />
            <span>
              {{
                scanning
                  ? lang === "kh"
                    ? "កំពុងស្កេន 2-EA v8..."
                    : "Scanning 2-EA v8..."
                  : lang === "kh"
                    ? "ស្កេនមាស XAUUSD ឥឡូវនេះ"
                    : "Scan XAUUSD Now"
              }}
            </span>
          </button>

          <!-- Latest Scan / Active Signal Summary -->
          <div v-if="displayResultCard" class="mt-4">
            <SignalCard
              :signal="displayResultCard"
              :t="t"
              :live-price="livePrice"
              @select="emit('selectSignal', displayResultCard)"
            />
          </div>
        </div>

        <!-- Card 2: Exness XAUUSDm Position Size & Risk Calculator -->
        <div class="desk-panel flex flex-1 flex-col justify-between rounded-2xl p-5">
          <div class="space-y-3.5">
            <div class="flex items-center justify-between">
              <div class="flex items-center gap-2">
                <Calculator class="h-4 w-4 text-brand-lime" />
                <h2 class="text-sm font-semibold text-white">
                  {{ lang === "kh" ? "គណនាទំហំ Lot Exness" : "Exness Lot Calculator" }}
                </h2>
              </div>
              <span class="font-mono text-[11px] text-desk-muted">XAUUSDm</span>
            </div>

            <div class="grid grid-cols-3 gap-2.5">
              <div>
                <label class="mb-1 block text-[11px] text-desk-muted">
                  {{ lang === "kh" ? "ដើមទុន ($)" : "Balance ($)" }}
                </label>
                <input
                  v-model.number="calcBalance"
                  type="number"
                  min="10"
                  step="100"
                  class="num w-full rounded-xl border border-desk-border bg-desk-elevated px-3 py-2 font-mono text-sm font-semibold text-white outline-none transition focus:border-brand-lime/60"
                />
              </div>

              <div>
                <label class="mb-1 block text-[11px] text-desk-muted">
                  {{ lang === "kh" ? "Risk (%)" : "Risk (%)" }}
                </label>
                <input
                  v-model.number="calcRiskPct"
                  type="number"
                  min="0.1"
                  max="5"
                  step="0.25"
                  class="num w-full rounded-xl border border-desk-border bg-desk-elevated px-3 py-2 font-mono text-sm font-semibold text-white outline-none transition focus:border-brand-lime/60"
                />
              </div>

              <div>
                <label class="mb-1 block text-[11px] text-desk-muted">
                  {{ lang === "kh" ? "SL (Pips)" : "SL (Pips)" }}
                </label>
                <input
                  v-model.number="calcSlPips"
                  type="number"
                  min="5"
                  step="5"
                  class="num w-full rounded-xl border border-desk-border bg-desk-elevated px-3 py-2 font-mono text-sm font-semibold text-white outline-none transition focus:border-brand-lime/60"
                />
              </div>
            </div>

            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-1.5">
                <button
                  v-for="r in [0.4, 0.5, 1.0, 2.0]"
                  :key="r"
                  @click="calcRiskPct = r"
                  class="rounded-lg border px-2 py-0.5 font-mono text-[11px] transition"
                  :class="
                    calcRiskPct === r
                      ? 'border-brand-lime/60 bg-brand-lime/10 font-semibold text-brand-lime'
                      : 'border-desk-border bg-desk-elevated/60 text-desk-muted hover:text-slate-200'
                  "
                >
                  {{ r }}%
                </button>
              </div>
              <button
                v-if="activeGoldSignal"
                @click="fillFromActiveSignal"
                class="text-[11px] font-medium text-brand-lime hover:underline"
              >
                {{ lang === "kh" ? "ដាក់តាមសញ្ញា" : "Use Signal SL" }}
              </button>
            </div>

            <div class="grid grid-cols-2 gap-3 pt-1">
              <div class="rounded-xl border border-brand-lime/25 bg-brand-lime/[0.08] p-3">
                <div class="text-[11px] text-amber-200/80">
                  {{ lang === "kh" ? "ទំហំ Lot ណែនាំ" : "Recommended Lot" }}
                </div>
                <div class="num mt-0.5 font-mono text-2xl font-bold text-brand-lime">
                  {{ calculatedLot.toFixed(2) }}
                </div>
                <div class="font-mono text-[11px] text-desk-muted">
                  {{ lang === "kh" ? "ហានិភ័យ" : "Risk" }} ${{ riskUsd }}
                </div>
              </div>

              <div class="rounded-xl border border-desk-border bg-desk-elevated/70 p-3">
                <div class="text-[11px] text-desk-muted">
                  {{ lang === "kh" ? "គោលដៅ TP1 / TP2" : "Est. TP1 / TP2" }}
                </div>
                <div class="num mt-0.5 font-mono text-lg font-bold text-emerald-400">
                  +${{ tp1Usd }}
                </div>
                <div class="num font-mono text-[11px] text-sky-400">
                  TP2 (3R): +${{ tp2Usd }}
                </div>
              </div>
            </div>
          </div>

          <!-- Live MT5 Equity & 2.5% Daily Drawdown Guard -->
          <div class="mt-4 space-y-2 border-t border-desk-border pt-3 text-[11px]">
            <div class="flex items-center justify-between gap-2">
              <span class="inline-flex items-center gap-1.5 text-slate-200">
                <ShieldCheck
                  class="h-3.5 w-3.5"
                  :class="accountRisk?.guard_triggered ? 'text-red-400' : 'text-emerald-400'"
                />
                {{ lang === "kh" ? "ដែនខាតប្រចាំថ្ងៃ 2.5%" : "Daily DD Guard (2.5%)" }}
              </span>
              <span
                class="rounded-md border px-1.5 py-0.5 font-mono text-[10px] font-semibold"
                :class="
                  accountRisk?.guard_triggered
                    ? 'border-red-500/40 bg-red-500/15 text-red-300'
                    : accountRisk?.connected
                      ? 'border-emerald-500/30 bg-emerald-500/15 text-emerald-300'
                      : 'border-desk-border bg-desk-elevated text-desk-muted'
                "
              >
                {{
                  accountRisk?.guard_triggered
                    ? "LOCKED"
                    : accountRisk?.connected
                      ? `DD ${accountRisk.daily_drawdown_pct.toFixed(2)}%`
                      : "WAITING MT5"
                }}
              </span>
            </div>

            <div v-if="accountRisk?.connected" class="space-y-1.5">
              <div class="h-1.5 w-full overflow-hidden rounded-full bg-desk-elevated">
                <div
                  class="h-full rounded-full transition-all duration-300"
                  :class="
                    accountRisk.guard_triggered
                      ? 'bg-red-500'
                      : accountRisk.daily_drawdown_pct >= 1.5
                        ? 'bg-amber-400'
                        : 'bg-emerald-400'
                  "
                  :style="{
                    width: `${Math.min(100, (accountRisk.daily_drawdown_pct / (accountRisk.max_daily_dd_pct || 2.5)) * 100)}%`,
                  }"
                ></div>
              </div>
              <div class="flex items-center justify-between font-mono text-[11px] text-desk-muted">
                <span>
                  Eq <b class="text-slate-200">${{ Number(accountRisk.equity || 0).toLocaleString() }}</b>
                  · PnL
                  <b :class="accountRisk.daily_pnl >= 0 ? 'text-emerald-400' : 'text-red-400'">
                    {{ accountRisk.daily_pnl >= 0 ? "+" : "" }}${{ Number(accountRisk.daily_pnl || 0).toFixed(2) }}
                  </b>
                </span>
                <button @click="syncBalanceFromMt5" class="text-brand-lime hover:underline">
                  {{ lang === "kh" ? "ប្រើសមតុល្យ MT5" : "Sync Balance" }}
                </button>
              </div>
            </div>

            <div class="flex items-center justify-end">
              <button @click="emit('navigate', 'track')" class="text-slate-300 hover:text-brand-lime">
                {{ lang === "kh" ? "ប្រវត្តិលទ្ធផល →" : "Track Record →" }}
              </button>
            </div>
          </div>
        </div>
      </Motion>
    </div>

    <!-- ROW 2: 2 Clean Bottom Bento Cards (Economic Events ±30m · Market Hours & Killzones GMT+7) -->
    <Motion
      as="div"
      :initial="{ opacity: 0, y: 12 }"
      :animate="{ opacity: 1, y: 0 }"
      :transition="{ duration: 0.28, delay: 0.1, ease: 'easeOut' }"
      class="grid grid-cols-1 gap-5 lg:grid-cols-2"
    >
      <!-- Card 1: Economic Events (USD/EUR High Impact ±30m) -->
      <section class="desk-panel flex flex-col justify-between rounded-2xl p-5">
        <div>
          <div class="mb-3.5 flex items-center justify-between">
            <div class="flex items-center gap-2">
              <Calendar class="h-4 w-4 text-brand-lime" />
              <h3 class="text-sm font-semibold text-white">
                {{ lang === "kh" ? "ប្រតិទិនព័ត៌មានធំ USD/EUR (±30m)" : "High-Impact Macro Events (±30m)" }}
              </h3>
            </div>
            <span class="font-mono text-[11px] text-desk-muted">ForexFactory</span>
          </div>

          <div v-if="upcomingNews.length === 0" class="rounded-xl border border-desk-border/70 bg-desk-elevated/40 p-4 text-xs text-desk-muted">
            {{ lang === "kh" ? "គ្មានព័ត៌មានក្រហម USD/EUR ជិតមកដល់ទេ — ទីផ្សារសុវត្ថិភាព។" : "No high-impact USD/EUR releases imminent." }}
          </div>

          <div v-else class="divide-y divide-desk-border/70">
            <div
              v-for="(ev, idx) in upcomingNews"
              :key="idx"
              class="flex items-center justify-between gap-3 py-2.5 first:pt-0 last:pb-0"
            >
              <div class="min-w-0">
                <div class="flex items-center gap-2">
                  <span
                    class="h-1.5 w-1.5 shrink-0 rounded-full"
                    :class="ev.impact === 'High' ? 'bg-red-400' : 'bg-amber-400'"
                  ></span>
                  <span class="truncate text-xs font-medium text-slate-200">{{ ev.title }}</span>
                </div>
                <div class="mt-0.5 flex items-center gap-2 font-mono text-[11px] text-desk-muted">
                  <span>{{ ev.currency || ev.country }}</span>
                  <span>·</span>
                  <span>{{ ev.time_kh || ev.date }}</span>
                </div>
              </div>
              <span
                class="shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold"
                :class="
                  ev.impact === 'High'
                    ? 'bg-red-500/15 text-red-400'
                    : 'bg-amber-500/15 text-amber-300'
                "
              >
                {{ ev.impact }}
              </span>
            </div>
          </div>
        </div>
      </section>

      <!-- Card 2: Market Hours & Killzones (Cambodia GMT+7) -->
      <section class="desk-panel flex flex-col justify-between rounded-2xl p-5">
        <div>
          <div class="mb-3.5 flex items-center justify-between">
            <div class="flex items-center gap-2">
              <Clock class="h-4 w-4 text-brand-lime" />
              <h3 class="text-sm font-semibold text-white">
                {{ lang === "kh" ? "ម៉ោងទីផ្សារ & Killzone (GMT+7)" : "Market Hours & Killzones (GMT+7)" }}
              </h3>
            </div>
            <span class="num font-mono text-xs font-semibold text-brand-lime">{{ cambodiaClock }}</span>
          </div>

          <div class="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            <div
              v-for="s in marketSessions"
              :key="s.id"
              class="flex items-center justify-between rounded-xl border px-3.5 py-2.5"
              :class="
                s.open
                  ? s.isGuard
                    ? 'border-amber-500/30 bg-amber-500/10'
                    : 'border-emerald-500/30 bg-emerald-500/[0.08]'
                  : 'border-desk-border/70 bg-desk-elevated/40'
              "
            >
              <div>
                <div class="flex items-center gap-2">
                  <span
                    class="h-2 w-2 rounded-full"
                    :class="
                      s.open
                        ? s.isGuard
                          ? 'bg-amber-400'
                          : 'bg-brand-lime shadow-[0_0_6px_rgba(240,185,11,0.8)]'
                        : 'bg-slate-600'
                    "
                  ></span>
                  <span class="text-xs font-semibold text-slate-100">{{ s.name }}</span>
                </div>
                <div class="mt-0.5 pl-4 font-mono text-[11px] text-desk-muted">{{ s.hours }}</div>
              </div>

              <div class="text-right">
                <span
                  class="font-mono text-[11px] font-bold"
                  :class="
                    s.open
                      ? s.isGuard
                        ? 'text-amber-300'
                        : 'text-emerald-400'
                      : 'text-desk-muted'
                  "
                >
                  {{ s.open ? (s.isGuard ? "GUARD" : "OPEN") : "CLOSED" }}
                </span>
                <div class="text-[10px] text-desk-muted">{{ s.note }}</div>
              </div>
            </div>
          </div>
        </div>

        <!-- Compact Ledger Summary Footer -->
        <div class="mt-4 grid grid-cols-3 gap-2 border-t border-desk-border pt-3.5 text-center">
          <div>
            <div class="text-[10px] text-desk-muted">{{ lang === "kh" ? "កំពុងបើក" : "Open" }}</div>
            <div class="num font-mono text-sm font-bold text-white">{{ trackData?.open_count ?? 0 }}</div>
          </div>
          <div>
            <div class="text-[10px] text-desk-muted">{{ lang === "kh" ? "អត្រាឈ្នះ" : "Win Rate" }}</div>
            <div class="num font-mono text-sm font-bold text-emerald-400">{{ trackData?.win_rate ?? 0 }}%</div>
          </div>
          <div>
            <div class="text-[10px] text-desk-muted">{{ lang === "kh" ? "លទ្ធផល (R)" : "Net R" }}</div>
            <div
              class="num font-mono text-sm font-bold"
              :class="(trackData?.total_r ?? 0) >= 0 ? 'text-emerald-400' : 'text-red-400'"
            >
              {{ (trackData?.total_r ?? 0) >= 0 ? "+" : "" }}{{ trackData?.total_r ?? 0 }}R
            </div>
          </div>
        </div>
      </section>
    </Motion>

    <!-- ROW 3: Recent Real BUY/SELL Gold Signals (Only shown when real trades exist) -->
    <section v-if="recentSignals.length > 0" class="space-y-3">
      <div class="flex items-center justify-between">
        <h3 class="text-sm font-semibold text-white">
          {{ lang === "kh" ? "សញ្ញាមាសចុងក្រោយបង្អស់" : "Latest Gold Signals" }}
        </h3>
        <button
          @click="emit('navigate', 'signals')"
          class="inline-flex items-center gap-1 text-xs font-medium text-brand-lime hover:text-brand-limeHover"
        >
          <span>{{ lang === "kh" ? "មើលបញ្ជីទាំងអស់" : "View All Signals" }}</span>
          <ArrowUpRight class="h-3.5 w-3.5" />
        </button>
      </div>
      <div class="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <SignalCard
          v-for="sig in recentSignals"
          :key="sig.id"
          :signal="sig"
          :t="t"
          :live-price="livePrice"
          @select="emit('selectSignal', sig)"
        />
      </div>
    </section>
  </div>
</template>
