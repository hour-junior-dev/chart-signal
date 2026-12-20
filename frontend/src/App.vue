<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { AnimatePresence, Motion } from "motion-v";
import { vAutoAnimate } from "@formkit/auto-animate/vue";
import {
  Activity,
  BarChart3,
  Calendar,
  CheckCircle2,
  Crosshair,
  Home,
  ListFilter,
  Menu,
  RefreshCw,
  Send,
  Server,
  ShieldCheck,
  SlidersHorizontal,
  X,
} from "lucide-vue-next";

import { api } from "./api/client";
import { ROUTE_PATHS } from "./router";
import { DICT } from "./utils/i18n";
import LiveChart from "./components/LiveChart.vue";
import HomeOverview from "./components/HomeOverview.vue";
import SignalCard from "./components/SignalCard.vue";
import SignalDrawer from "./components/SignalDrawer.vue";

const route = useRoute();
const router = useRouter();

const lang = ref("kh");
const t = computed(() => DICT[lang.value]);
const activeTab = computed({
  get: () => route.meta?.tab || "home",
  set: (tabId) => {
    const targetPath = ROUTE_PATHS[tabId] || "/";
    if (route.path !== targetPath) {
      router.push(targetPath);
    }
  },
});

const tickerItems = ref([]);
const signals = ref([]);
const pulseData = ref({ cards: [], timeframe: "15m", updated_at: "" });
const newsData = ref({ events: [], source: "" });
const trackData = ref(null);
const settingsData = ref({});

// Scanner controls
const scanSymbol = ref("XAUUSD");
const scanTimeframe = ref("15m");
const scanStrategy = ref("ea_3bot");
const scanSave = ref(true);
const scanNotify = ref(false);
const scanning = ref(false);
const latestScan = ref(null);
const eaMatrix = ref(null);
const eaLoading = ref(false);
const autoScanner = ref({
  enabled: true,
  interval_sec: 300,
  scans_count: 0,
  signals_saved: 0,
  next_run_in_sec: 0,
  last_consensus: "WAIT",
});
const autoScannerBusy = ref(false);
let lastKnownSignalId = 0;

// Filters
const filterSymbol = ref("ALL");
const filterSource = ref("ALL");
const filterStatus = ref("ALL");
const pulseTf = ref("15m");
const trackSource = ref("ALL");

// UI state
const initialLoading = ref(true);
const selectedSignal = ref(null);
const mobileMenuOpen = ref(false);
const grading = ref(false);
const pulseLoading = ref(false);
const drawerBusy = ref(false);
const toast = ref(null);

// Settings form
const form = ref({
  gemini_api_key: "",
  gemini_model: "gemini-2.5-flash",
  telegram_bot_token: "",
  telegram_chat_id: "",
  webhook_secret: "",
  oanda_api_key: "",
  oanda_account_id: "",
});
const savingSettings = ref(false);
const simulatingEa = ref(false);

const SYMBOLS = ["XAUUSD", "BTCUSDT", "ETHUSDT", "SOLUSDT", "EURUSD"];
const TIMEFRAMES = ["5m", "15m", "1h", "4h"];
const SIGNAL_STATUSES = ["OPEN", "TP1_HIT", "TP2_HIT", "SL_HIT", "BREAKEVEN", "WAIT"];
const TAB_IDS = ["home", "signals", "track", "settings"];

let tickerTimer = null;
let autoSyncTimer = null;

const pageMotion = {
  initial: { opacity: 0, y: 10 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, y: -8 },
  transition: { duration: 0.18, ease: "easeOut" },
};

const livePriceMap = computed(() => {
  const m = {};
  for (const item of tickerItems.value) {
    if (item.price !== null && item.price !== undefined) {
      m[item.symbol] = Number(item.price);
    }
  }
  return m;
});

function showToast(message, type = "ok") {
  toast.value = { message, type };
  setTimeout(() => {
    if (toast.value && toast.value.message === message) {
      toast.value = null;
    }
  }, 4000);
}

function sourceLabel(src) {
  return src === "AI_Scanner" ? "Desk Scanner" : src;
}

function handleWatchlistSelect(sym) {
  scanSymbol.value = sym;
  router.push({ path: ROUTE_PATHS.home, query: { symbol: sym } });
}

async function handleQuickScan(sym) {
  if (sym) scanSymbol.value = sym;
  await router.push({ path: ROUTE_PATHS.home, query: { symbol: scanSymbol.value } });
  await runScan();
}

const navTabs = computed(() => [
  { id: "home", path: ROUTE_PATHS.home, label: t.value.nav.home, icon: Home },
  { id: "signals", path: ROUTE_PATHS.signals, label: t.value.nav.signals, icon: ListFilter },
  { id: "track", path: ROUTE_PATHS.track, label: t.value.nav.track, icon: BarChart3 },
  { id: "settings", path: ROUTE_PATHS.settings, label: t.value.nav.settings, icon: SlidersHorizontal },
]);

const xauTicker = computed(() => tickerItems.value.find((i) => i.symbol === "XAUUSD") || null);

const xauFeedSource = computed(() => xauTicker.value?.source || "Spot Live");

function fmtTopPrice(val) {
  if (val === null || val === undefined) return "—";
  return Number(val).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

async function loadTicker() {
  try {
    const res = await api.ticker();
    tickerItems.value = res.items || [];
  } catch {
    // keep previous
  }
}

async function loadSignals() {
  try {
    const res = await api.signals({
      symbol: filterSymbol.value,
      source: filterSource.value,
      status: filterStatus.value,
    });
    signals.value = res.signals || [];
  } catch (e) {
    showToast(e.message, "err");
  }
}

async function loadNews() {
  try {
    newsData.value = await api.news();
  } catch {
    // keep previous
  }
}

async function loadPulse() {
  pulseLoading.value = true;
  try {
    const [p, n] = await Promise.all([api.pulse(pulseTf.value), api.news()]);
    pulseData.value = p;
    newsData.value = n;
  } catch (e) {
    showToast(e.message, "err");
  } finally {
    pulseLoading.value = false;
  }
}

async function loadTrackRecord() {
  try {
    trackData.value = await api.trackRecord(trackSource.value);
  } catch (e) {
    showToast(e.message, "err");
  }
}

async function loadSettings() {
  try {
    const s = await api.getSettings();
    settingsData.value = s;
    form.value.gemini_model = s.gemini_model || "gemini-2.5-flash";
    form.value.telegram_chat_id = s.telegram_chat_id || "";
    form.value.webhook_secret = s.webhook_secret || "";
    form.value.oanda_account_id = s.oanda_account_id || "";
  } catch {
    // ignore
  }
}

async function loadEaMatrix(sym = scanSymbol.value) {
  eaLoading.value = true;
  try {
    eaMatrix.value = await api.eaEngine(sym);
  } catch {
    eaMatrix.value = null;
  } finally {
    eaLoading.value = false;
  }
}

async function runScan(symOverride = null) {
  if (symOverride) {
    scanSymbol.value = symOverride;
    activeTab.value = "scanner";
  }
  if (scanning.value) return;
  scanning.value = true;
  try {
    const res = await api.scan({
      symbol: scanSymbol.value,
      timeframe: scanTimeframe.value,
      strategy: scanStrategy.value,
      save_signal: scanSave.value,
      notify_telegram: scanNotify.value,
    });
    latestScan.value = res.signal;
    if (res.ea_matrix) eaMatrix.value = res.ea_matrix;
    showToast(`${res.signal.direction} ${res.signal.symbol} (${res.signal.confidence}%)`);
    await Promise.all([loadSignals(), loadTrackRecord()]);
  } catch (e) {
    showToast(e.message, "err");
  } finally {
    scanning.value = false;
  }
}

async function runGradeNow() {
  grading.value = true;
  try {
    const res = await api.gradeNow();
    showToast(`Live TP/SL check complete (${res.graded_count} updated)`);
    await Promise.all([loadSignals(), loadTrackRecord()]);
  } catch (e) {
    showToast(e.message, "err");
  } finally {
    grading.value = false;
  }
}

async function handleMarkStatus(id, status) {
  drawerBusy.value = true;
  try {
    const res = await api.closeSignal(id, { status });
    selectedSignal.value = res.signal;
    showToast(`Setup #${id} updated → ${status}`);
    await Promise.all([loadSignals(), loadTrackRecord()]);
  } catch (e) {
    showToast(e.message, "err");
  } finally {
    drawerBusy.value = false;
  }
}

async function handleNotify(id) {
  drawerBusy.value = true;
  try {
    const res = await api.notifySignal(id);
    if (res.telegram?.sent) {
      showToast("Sent to Telegram successfully.");
    } else {
      showToast(res.telegram?.reason || "Telegram not configured", "err");
    }
  } catch (e) {
    showToast(e.message, "err");
  } finally {
    drawerBusy.value = false;
  }
}

async function handleSaveSettings() {
  savingSettings.value = true;
  try {
    const res = await api.saveSettings(form.value);
    settingsData.value = res.settings;
    form.value.gemini_api_key = "";
    form.value.telegram_bot_token = "";
    form.value.oanda_api_key = "";
    showToast(t.value.settings.saved);
  } catch (e) {
    showToast(e.message, "err");
  } finally {
    savingSettings.value = false;
  }
}

async function handleTestTelegram() {
  try {
    const res = await api.testTelegram();
    if (res.sent) showToast("Test alert sent to Telegram.");
    else showToast(res.reason || "Telegram failed", "err");
  } catch (e) {
    showToast(e.message, "err");
  }
}

async function handleSimulateEa() {
  simulatingEa.value = true;
  try {
    const entry = livePriceMap.value.XAUUSD || 3650.0;
    const sl = Number((entry - 4.5).toFixed(2));
    const tp1 = Number((entry + 6.75).toFixed(2));
    const tp2 = Number((entry + 13.5).toFixed(2));
    const res = await api.sendEaWebhook({
      secret: settingsData.value.webhook_secret || "my-secret-ea-key-2026",
      event: "OPEN",
      bot_name: "SMC_ICT_v8",
      symbol: "XAUUSD",
      timeframe: "5m",
      direction: "BUY",
      entry_price: entry,
      stop_loss: sl,
      tp1,
      tp2,
      ticket: `SIM-${Date.now().toString().slice(-5)}`,
      comment: "SMC v8 Asian Sweep + FVG test",
    });
    showToast(`MT5 Event received: SMC_ICT_v8 BUY XAUUSD (#${res.signal.id})`);
    await Promise.all([loadSignals(), loadTrackRecord()]);
    activeTab.value = "signals";
  } catch (e) {
    showToast(e.message, "err");
  } finally {
    simulatingEa.value = false;
  }
}

const curvePoints = computed(() => {
  const pts = trackData.value?.equity_curve || [];
  if (pts.length < 2) return "";
  const values = pts.map((p) => p.cum_r);
  const minV = Math.min(0, ...values);
  const maxV = Math.max(1, ...values);
  const range = maxV - minV || 1;
  return pts
    .map((p, i) => {
      const x = (i / (pts.length - 1)) * 560 + 20;
      const y = 135 - ((p.cum_r - minV) / range) * 110;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
});

const uniqueSources = computed(() => {
  const set = new Set(["AI_Scanner", "SMC_ICT_v8", "Active_Scalper_v8"]);
  signals.value.forEach((s) => set.add(s.source));
  return Array.from(set);
});

const activeScannerSignal = computed(() => {
  if (latestScan.value && latestScan.value.symbol === scanSymbol.value) {
    return latestScan.value;
  }
  return signals.value.find((s) => s.symbol === scanSymbol.value && (s.status === "OPEN" || s.status === "TP1_HIT")) || null;
});

function onGlobalKeydown(e) {
  if (selectedSignal.value) return;
  const tag = (e.target?.tagName || "").toLowerCase();
  if (tag === "input" || tag === "textarea" || tag === "select" || e.metaKey || e.ctrlKey || e.altKey) return;

  if (e.key >= "1" && e.key <= "4") {
    activeTab.value = TAB_IDS[Number(e.key) - 1];
  } else if (e.key.toLowerCase() === "r" && activeTab.value === "home") {
    handleDeskScan();
  }
}

watch(
  () => route.query.symbol,
  (qSym) => {
    const upper = String(qSym || "").toUpperCase();
    if (SYMBOLS.includes(upper) && scanSymbol.value !== upper) {
      scanSymbol.value = upper;
    }
  },
  { immediate: true }
);

watch(scanSymbol, (sym) => {
  loadEaMatrix(sym);
  if (route.path === ROUTE_PATHS.home && route.query.symbol !== sym) {
    router.replace({ path: ROUTE_PATHS.home, query: { symbol: sym } });
  }
});

async function loadAutoScanner() {
  try {
    autoScanner.value = await api.autoScannerStatus();
  } catch {
    // ignore transient poll error
  }
}

async function handleToggleAutoScanner() {
  autoScannerBusy.value = true;
  try {
    const nextEnabled = !autoScanner.value.enabled;
    autoScanner.value = await api.toggleAutoScanner({ enabled: nextEnabled });
    showToast(
      nextEnabled
        ? lang.value === "kh"
          ? "បានបើក Auto-Scan 2-EA v8 រៀងរាល់ 5 នាទី"
          : "Auto-Scan 2-EA v8 (5m) enabled"
        : lang.value === "kh"
          ? "បានផ្អាក Auto-Scan 2-EA v8 ជាបណ្តោះអាសន្ន"
          : "Auto-Scan 2-EA v8 paused"
    );
  } catch (e) {
    showToast(e.message, "err");
  } finally {
    autoScannerBusy.value = false;
  }
}

function fmtNextScan(sec) {
  const s = Math.max(0, Number(sec) || 0);
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}m ${String(rem).padStart(2, "0")}s`;
}

async function backgroundSync() {
  if (document.hidden) return;
  try {
    const prevTopId = lastKnownSignalId;
    await Promise.all([loadAutoScanner(), loadSignals(), loadEaMatrix(), loadTrackRecord()]);
    const top = signals.value[0];
    if (top && top.id > prevTopId && prevTopId > 0 && top.direction !== "WAIT") {
      showToast(
        lang.value === "kh"
          ? `សញ្ញាថ្មីពី Auto-Scan៖ ${top.direction} ${top.symbol} (${top.source})`
          : `New Auto-Scan Signal: ${top.direction} ${top.symbol} (${top.source})`
      );
    }
    if (top && top.id > lastKnownSignalId) {
      lastKnownSignalId = top.id;
    }
  } catch {
    // keep current state
  }
}

async function handleDeskScan(tf) {
  scanSymbol.value = "XAUUSD";
  if (tf) scanTimeframe.value = tf;
  scanStrategy.value = "ea_3bot";
  await runScan();
}

onMounted(async () => {
  window.addEventListener("keydown", onGlobalKeydown);
  try {
    await Promise.race([
      Promise.all([
        loadTicker(),
        loadSignals(),
        loadNews(),
        loadTrackRecord(),
        loadEaMatrix("XAUUSD"),
        loadAutoScanner(),
      ]),
      new Promise((resolve) => setTimeout(resolve, 1500)),
    ]);
    if (signals.value[0]?.id) {
      lastKnownSignalId = signals.value[0].id;
    }
  } finally {
    initialLoading.value = false;
  }
  loadSettings();
  tickerTimer = setInterval(() => {
    if (!document.hidden) loadTicker();
  }, 4000);
  autoSyncTimer = setInterval(backgroundSync, 30000);
});

onUnmounted(() => {
  window.removeEventListener("keydown", onGlobalKeydown);
  if (tickerTimer) clearInterval(tickerTimer);
  if (autoSyncTimer) clearInterval(autoSyncTimer);
});
</script>

<template>
  <div class="flex min-h-screen w-full bg-desk-bg text-slate-100" :class="lang === 'kh' ? 'kh-text' : ''">
    <!-- DESKTOP LEFT SIDEBAR (Littlebee Pro Terminal Shell) -->
    <aside class="sticky top-0 hidden h-screen w-[224px] shrink-0 flex-col justify-between border-r border-desk-border bg-desk-rail lg:flex">
      <div>
        <!-- Brand Mark -->
        <button
          @click="activeTab = 'home'"
          class="flex h-14 w-full items-center gap-2.5 border-b border-desk-border px-5 text-left"
        >
          <div class="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-brand-lime text-[#08100A]">
            <svg viewBox="0 0 24 24" class="h-4 w-4" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">
              <path d="M4 18V6l8 7 8-7v12" />
            </svg>
          </div>
          <div class="min-w-0">
            <div class="truncate text-sm font-bold tracking-tight text-white">{{ t.brandName }}</div>
            <div class="font-mono text-[10px] text-desk-muted">EXNESS · 2-EA v8 DESK</div>
          </div>
        </button>

        <!-- Vertical Navigation (real vue-router links with left gold bar) -->
        <nav class="mt-4 space-y-1 px-3">
          <router-link
            v-for="tab in navTabs"
            :key="tab.id"
            :to="tab.path"
            class="group relative flex w-full items-center gap-3 px-3 py-2.5 text-left text-sm transition-colors"
            :class="
              activeTab === tab.id
                ? 'font-semibold text-brand-lime'
                : 'font-medium text-desk-muted hover:text-slate-100'
            "
          >
            <span
              v-if="activeTab === tab.id"
              class="absolute left-0 top-2 bottom-2 w-0.5 rounded-full bg-brand-lime"
            ></span>
            <component
              :is="tab.icon"
              class="h-4 w-4 shrink-0"
              :class="activeTab === tab.id ? 'text-brand-lime' : 'text-desk-muted group-hover:text-slate-200'"
            />
            <span class="truncate">{{ tab.label }}</span>
          </router-link>
        </nav>
      </div>

      <!-- Sidebar Footer: Auto-Scan 5m + Live Feed Status -->
      <div class="space-y-2.5 border-t border-desk-border p-4">
        <!-- Auto-Scan 2-EA v8 5m Control -->
        <div class="rounded-xl border border-desk-border bg-desk-surface/80 p-3">
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-1.5 text-[11px] font-semibold text-slate-200">
              <span
                class="h-1.5 w-1.5 rounded-full"
                :class="autoScanner.enabled ? 'bg-brand-lime shadow-[0_0_6px_rgba(240,185,11,0.8)]' : 'bg-slate-600'"
              ></span>
              <span>{{ lang === "kh" ? "Auto-Scan 5m" : "Auto-Scan 5m" }}</span>
            </div>
            <button
              @click="handleToggleAutoScanner"
              :disabled="autoScannerBusy"
              class="rounded-md border px-2 py-0.5 font-mono text-[10px] font-bold transition disabled:opacity-50"
              :class="
                autoScanner.enabled
                  ? 'border-brand-lime/40 bg-brand-lime/15 text-brand-lime'
                  : 'border-desk-border bg-desk-elevated text-desk-muted hover:text-slate-200'
              "
            >
              {{ autoScanner.enabled ? "ON" : "OFF" }}
            </button>
          </div>
          <div class="mt-1.5 flex items-center justify-between font-mono text-[10px] text-desk-muted">
            <span>XAUUSD · 2-EA v8</span>
            <span v-if="autoScanner.enabled">{{ fmtNextScan(autoScanner.next_run_in_sec) }}</span>
            <span v-else>{{ lang === "kh" ? "ផ្អាក" : "Paused" }}</span>
          </div>
        </div>

        <!-- Live Feed Status -->
        <div class="rounded-xl border border-desk-border bg-desk-surface/80 p-3">
          <div class="flex items-center justify-between text-[11px]">
            <span class="font-medium text-desk-muted">{{ lang === "kh" ? "ប្រភពទិន្នន័យ" : "Feed Status" }}</span>
            <span class="inline-flex items-center gap-1.5 font-mono text-[10px] font-semibold text-emerald-400">
              <span class="h-1.5 w-1.5 rounded-full bg-brand-lime"></span>
              LIVE
            </span>
          </div>
          <div class="mt-1 truncate font-mono text-[11px] font-medium text-slate-200">
            {{ xauFeedSource }}
          </div>
          <div class="mt-2 flex items-center justify-between border-t border-desk-border/70 pt-2 text-[10px] text-desk-muted">
            <span>Read-Only</span>
            <span class="font-mono text-emerald-400/90">±30m Guard</span>
          </div>
        </div>
      </div>
    </aside>

    <!-- MOBILE NAVIGATION DRAWER -->
    <AnimatePresence>
      <div v-if="mobileMenuOpen" class="fixed inset-0 z-50 flex lg:hidden">
        <div class="fixed inset-0 bg-black/70 backdrop-blur-sm" @click="mobileMenuOpen = false"></div>
        <aside class="relative z-10 flex h-full w-64 flex-col justify-between border-r border-desk-border bg-desk-rail p-4">
          <div>
            <div class="flex items-center justify-between border-b border-desk-border pb-3">
              <div class="flex items-center gap-2">
                <div class="flex h-7 w-7 items-center justify-center rounded-lg bg-brand-lime text-[#08100A]">
                  <svg viewBox="0 0 24 24" class="h-4 w-4" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">
                    <path d="M4 18V6l8 7 8-7v12" />
                  </svg>
                </div>
                <span class="text-sm font-bold text-white">{{ t.brandName }}</span>
              </div>
              <button @click="mobileMenuOpen = false" class="p-1 text-desk-muted hover:text-white">
                <X class="h-5 w-5" />
              </button>
            </div>
            <nav class="mt-4 space-y-1">
              <router-link
                v-for="tab in navTabs"
                :key="tab.id"
                :to="tab.path"
                @click="mobileMenuOpen = false"
                class="relative flex w-full items-center gap-3 px-3 py-2.5 text-left text-sm transition-colors"
                :class="
                  activeTab === tab.id
                    ? 'font-semibold text-brand-lime'
                    : 'font-medium text-desk-muted hover:text-slate-100'
                "
              >
                <span
                  v-if="activeTab === tab.id"
                  class="absolute left-0 top-2 bottom-2 w-0.5 rounded-full bg-brand-lime"
                ></span>
                <component :is="tab.icon" class="h-4 w-4 shrink-0" />
                <span>{{ tab.label }}</span>
              </router-link>
            </nav>
          </div>
          <div class="border-t border-desk-border pt-3 text-xs text-desk-muted">
            {{ xauFeedSource }}
          </div>
        </aside>
      </div>
    </AnimatePresence>

    <!-- RIGHT WORKSPACE COLUMN (Single-Row Top Bar + Content) -->
    <div class="flex min-w-0 flex-1 flex-col">
      <!-- Single Compact Top Utility Bar -->
      <header class="sticky top-0 z-30 flex h-14 w-full items-center justify-between gap-3 border-b border-desk-border bg-desk-rail/95 px-4 backdrop-blur-md lg:px-6">
        <!-- Mobile Menu Button + Brand -->
        <div class="flex shrink-0 items-center gap-2 lg:hidden">
          <button
            @click="mobileMenuOpen = true"
            class="rounded-lg border border-desk-border bg-desk-surface p-1.5 text-slate-200"
            aria-label="Open menu"
          >
            <Menu class="h-4 w-4" />
          </button>
          <span class="text-sm font-bold text-white">{{ t.brandName }}</span>
        </div>

        <!-- Clean Gold XAUUSD Live Status Strip (No 5-symbol clutter) -->
        <div class="flex min-w-0 flex-1 items-center gap-3 overflow-hidden">
          <div class="flex items-center gap-2.5">
            <span class="h-2 w-2 shrink-0 rounded-full bg-brand-lime shadow-[0_0_8px_rgba(240,185,11,0.75)]"></span>
            <span class="font-mono text-xs font-bold tracking-tight text-white">XAUUSD</span>
            <span class="num font-mono text-sm font-bold text-slate-100">
              {{ fmtTopPrice(xauTicker?.price) }}
            </span>
            <span
              v-if="xauTicker"
              class="num font-mono text-xs font-semibold"
              :class="xauTicker.change_pct >= 0 ? 'text-emerald-400' : 'text-red-400'"
            >
              {{ xauTicker.change_pct >= 0 ? "+" : "" }}{{ xauTicker.change_pct }}%
            </span>
          </div>
          <span class="hidden h-4 w-px bg-desk-border sm:inline-block"></span>
          <span class="hidden truncate font-mono text-xs text-desk-muted sm:inline-block">
            {{ xauFeedSource }}
          </span>
        </div>

        <!-- Right Utility Controls: Lang Switcher -->
        <div class="flex shrink-0 items-center gap-2 text-xs">
          <button
            @click="lang = 'kh'"
            class="px-1.5 py-1 transition-colors"
            :class="lang === 'kh' ? 'font-semibold text-brand-lime' : 'font-medium text-desk-muted hover:text-slate-200'"
          >
            ខ្មែរ
          </button>
          <span class="text-desk-border">/</span>
          <button
            @click="lang = 'en'"
            class="px-1.5 py-1 transition-colors"
            :class="lang === 'en' ? 'font-semibold text-brand-lime' : 'font-medium text-desk-muted hover:text-slate-200'"
          >
            EN
          </button>
        </div>
      </header>

      <!-- Toast Notification -->
      <AnimatePresence>
        <Motion
          v-if="toast"
          key="toast-box"
          :initial="{ opacity: 0, y: 16 }"
          :animate="{ opacity: 1, y: 0 }"
          :exit="{ opacity: 0, y: 10 }"
          :transition="{ duration: 0.18 }"
          class="fixed bottom-5 right-5 z-50 flex items-center gap-2.5 rounded-xl border px-4 py-3 text-sm font-medium shadow-2xl"
          :class="
            toast.type === 'err'
              ? 'border-red-500/40 bg-red-950/95 text-red-100'
              : 'border-desk-border bg-desk-elevated text-slate-100'
          "
        >
          <CheckCircle2 v-if="toast.type !== 'err'" class="h-4 w-4 text-emerald-400" />
          <span>{{ toast.message }}</span>
        </Motion>
      </AnimatePresence>

      <!-- Main Workspace -->
      <main class="w-full flex-1 px-4 py-5 lg:px-6">
        <AnimatePresence mode="wait">
          <!-- ==================== INITIAL RENDER SKELETON ==================== -->
          <Motion
            v-if="initialLoading"
            key="initial-skeleton"
            as="section"
            :initial="{ opacity: 0 }"
            :animate="{ opacity: 1 }"
            :exit="{ opacity: 0, y: -8 }"
            :transition="{ duration: 0.22, ease: 'easeOut' }"
            class="space-y-5"
          >
            <div class="grid grid-cols-1 gap-5 xl:grid-cols-12">
              <div class="bento-glow rounded-2xl p-5 xl:col-span-8">
                <div class="flex items-center justify-between gap-4 border-b border-desk-border pb-4">
                  <div class="flex items-center gap-3">
                    <div class="skeleton-box h-5 w-24 rounded-md"></div>
                    <div class="skeleton-box h-7 w-32 rounded-md"></div>
                    <div class="skeleton-box h-5 w-16 rounded-md"></div>
                  </div>
                  <div class="flex items-center gap-2">
                    <div class="skeleton-box h-5 w-28 rounded-md"></div>
                  </div>
                </div>
                <div class="skeleton-box mt-4 h-[360px] w-full rounded-xl opacity-60"></div>
                <div class="mt-4 grid grid-cols-3 gap-3 border-t border-desk-border pt-3">
                  <div v-for="n in 3" :key="n" class="skeleton-box h-10 rounded-lg"></div>
                </div>
              </div>

              <div class="desk-panel flex flex-col justify-between rounded-2xl p-5 xl:col-span-4">
                <div class="space-y-4">
                  <div class="skeleton-box h-5 w-44 rounded-md"></div>
                  <div class="skeleton-box h-11 w-full rounded-xl"></div>
                  <div class="grid grid-cols-2 gap-3">
                    <div class="skeleton-box h-11 rounded-xl"></div>
                    <div class="skeleton-box h-11 rounded-xl"></div>
                  </div>
                  <div class="grid grid-cols-2 gap-3 pt-2">
                    <div class="skeleton-box h-24 rounded-xl"></div>
                    <div class="skeleton-box h-24 rounded-xl"></div>
                  </div>
                </div>
                <div class="skeleton-box mt-6 h-11 w-full rounded-xl"></div>
              </div>
            </div>

            <div class="grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-3">
              <div v-for="n in 3" :key="n" class="desk-panel space-y-3 rounded-2xl p-5">
                <div class="skeleton-box h-4 w-36 rounded-md"></div>
                <div class="skeleton-box h-11 w-full rounded-xl opacity-75"></div>
                <div class="skeleton-box h-11 w-full rounded-xl opacity-60"></div>
                <div class="skeleton-box h-11 w-full rounded-xl opacity-45"></div>
              </div>
            </div>
          </Motion>

          <!-- ==================== TAB 0: UNIFIED GOLD TRADING DESK ==================== -->
          <Motion
            v-else-if="activeTab === 'home'"
            key="tab-home"
            as="section"
            v-bind="pageMotion"
          >
            <HomeOverview
              :lang="lang"
              :t="t"
              :xau-ticker="xauTicker"
              :signals="signals"
              :latest-scan="latestScan"
              :track-data="trackData"
              :live-price="livePriceMap.XAUUSD ?? null"
              :news-events="newsData.events"
              :ea-matrix="eaMatrix"
              :ea-loading="eaLoading"
              :scanning="scanning"
              @navigate="activeTab = $event"
              @select-signal="selectedSignal = $event"
              @run-scan="handleDeskScan"
              @refresh-ea="loadEaMatrix('XAUUSD')"
            />
          </Motion>

        <!-- ==================== TAB 2: SIGNALS LEDGER ==================== -->
        <Motion
          v-else-if="activeTab === 'signals'"
          key="tab-signals"
          as="section"
          v-bind="pageMotion"
          class="space-y-5"
        >
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 class="text-xl font-bold text-white sm:text-2xl">{{ t.signals.title }}</h1>
              <p class="mt-1 text-sm leading-relaxed text-desk-muted">{{ t.signals.subtitle }}</p>
            </div>
            <button
              :disabled="grading"
              @click="runGradeNow"
              class="desk-raised inline-flex items-center gap-2 whitespace-nowrap rounded-xl px-4 py-2.5 text-sm font-semibold text-slate-100 transition hover:border-brand-lime/40 hover:text-white disabled:opacity-50"
            >
              <RefreshCw class="h-4 w-4" :class="grading ? 'animate-spin' : ''" />
              <span>{{ grading ? t.signals.grading : t.signals.gradeBtn }}</span>
            </button>
          </div>

          <!-- Clean Underline Filter Bar (Source · Status — Gold XAUUSD only) -->
          <div class="desk-panel flex flex-wrap items-center justify-between gap-x-6 gap-y-3 rounded-2xl px-4 py-3.5">
            <!-- Source Tabs -->
            <div class="no-scrollbar flex items-center gap-4 overflow-x-auto text-xs">
              <button
                @click="filterSource = 'ALL'; loadSignals()"
                class="whitespace-nowrap border-b-2 pb-1 transition-colors"
                :class="
                  filterSource === 'ALL'
                    ? 'border-brand-lime font-semibold text-white'
                    : 'border-transparent font-medium text-desk-muted hover:text-slate-200'
                "
              >
                {{ t.signals.allSources }}
              </button>
              <button
                v-for="src in uniqueSources"
                :key="src"
                @click="filterSource = src; loadSignals()"
                class="whitespace-nowrap border-b-2 pb-1 font-mono transition-colors"
                :class="
                  filterSource === src
                    ? 'border-brand-lime font-semibold text-white'
                    : 'border-transparent font-medium text-desk-muted hover:text-slate-200'
                "
              >
                {{ sourceLabel(src) }}
              </button>
            </div>

            <!-- Status Tabs -->
            <div class="no-scrollbar flex items-center gap-4 overflow-x-auto text-xs">
              <button
                @click="filterStatus = 'ALL'; loadSignals()"
                class="whitespace-nowrap border-b-2 pb-1 transition-colors"
                :class="
                  filterStatus === 'ALL'
                    ? 'border-brand-lime font-semibold text-white'
                    : 'border-transparent font-medium text-desk-muted hover:text-slate-200'
                "
              >
                {{ t.signals.allStatuses }}
              </button>
              <button
                v-for="st in SIGNAL_STATUSES"
                :key="st"
                @click="filterStatus = st; loadSignals()"
                class="whitespace-nowrap border-b-2 pb-1 font-mono transition-colors"
                :class="
                  filterStatus === st
                    ? 'border-brand-lime font-semibold text-white'
                    : 'border-transparent font-medium text-desk-muted hover:text-slate-200'
                "
              >
                {{ st }}
              </button>
            </div>
          </div>

          <div v-if="signals.length" v-auto-animate class="grid grid-cols-1 gap-4 lg:grid-cols-2 2xl:grid-cols-3">
            <SignalCard
              v-for="(sig, idx) in signals"
              :key="sig.id"
              :signal="sig"
              :live-price="livePriceMap[sig.symbol] ?? null"
              :index="idx"
              :lang="lang"
              :t="t"
              @select="selectedSignal = $event"
            />
          </div>
          <div
            v-else
            class="rounded-2xl border border-dashed border-desk-border bg-desk-surface/50 p-12 text-center text-sm leading-relaxed text-desk-muted"
          >
            {{ t.signals.empty }}
          </div>
        </Motion>

        <!-- ==================== TAB 4: VERIFIED TRACK RECORD ==================== -->
        <Motion
          v-else-if="activeTab === 'track' && trackData"
          key="tab-track"
          as="section"
          v-bind="pageMotion"
          class="space-y-6"
        >
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div class="flex flex-wrap items-center gap-2.5">
                <h1 class="text-xl font-bold text-white sm:text-2xl">{{ t.track.title }}</h1>
                <span class="inline-flex items-center gap-1.5 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-xs font-semibold text-emerald-300">
                  <ShieldCheck class="h-3.5 w-3.5" />
                  {{ t.track.excludedBadge }}
                </span>
              </div>
              <p class="mt-1 text-sm leading-relaxed text-desk-muted">{{ t.track.subtitle }}</p>
            </div>
            <!-- Clean Source Underline Filter Tabs -->
            <div class="no-scrollbar flex items-center gap-4 overflow-x-auto text-xs">
              <button
                @click="trackSource = 'ALL'; loadTrackRecord()"
                class="whitespace-nowrap border-b-2 pb-1 transition-colors"
                :class="
                  trackSource === 'ALL'
                    ? 'border-brand-lime font-semibold text-white'
                    : 'border-transparent font-medium text-desk-muted hover:text-slate-200'
                "
              >
                {{ t.signals.allSources }}
              </button>
              <button
                v-for="src in uniqueSources"
                :key="src"
                @click="trackSource = src; loadTrackRecord()"
                class="whitespace-nowrap border-b-2 pb-1 font-mono transition-colors"
                :class="
                  trackSource === src
                    ? 'border-brand-lime font-semibold text-white'
                    : 'border-transparent font-medium text-desk-muted hover:text-slate-200'
                "
              >
                {{ sourceLabel(src) }}
              </button>
            </div>
          </div>

          <!-- KPI Cards -->
          <div class="grid grid-cols-2 gap-4 sm:grid-cols-3 xl:grid-cols-6">
            <div class="desk-panel rounded-2xl p-4 sm:p-5">
              <div class="text-xs text-desk-muted">{{ t.track.winRate }}</div>
              <div class="num mt-1 font-mono text-2xl font-bold text-white">{{ trackData.win_rate }}%</div>
            </div>
            <div class="desk-panel rounded-2xl p-4 sm:p-5">
              <div class="text-xs text-desk-muted">{{ t.track.totalR }}</div>
              <div
                class="num mt-1 font-mono text-2xl font-bold"
                :class="trackData.total_r >= 0 ? 'text-emerald-400' : 'text-red-400'"
              >
                {{ trackData.total_r >= 0 ? "+" : "" }}{{ trackData.total_r }}R
              </div>
            </div>
            <div class="desk-panel rounded-2xl p-4 sm:p-5">
              <div class="text-xs text-desk-muted">{{ t.track.profitFactor }}</div>
              <div class="num mt-1 font-mono text-2xl font-bold text-slate-100">{{ trackData.profit_factor }}</div>
            </div>
            <div class="desk-panel rounded-2xl p-4 sm:p-5">
              <div class="text-xs text-desk-muted">{{ t.track.closedTrades }}</div>
              <div class="num mt-1 font-mono text-2xl font-bold text-white">{{ trackData.total_closed }}</div>
            </div>
            <div class="desk-panel rounded-2xl p-4 sm:p-5">
              <div class="text-xs text-desk-muted">{{ t.track.openTrades }}</div>
              <div class="num mt-1 font-mono text-2xl font-bold text-slate-200">{{ trackData.open_count }}</div>
            </div>
            <div class="desk-panel rounded-2xl p-4 sm:p-5">
              <div class="text-xs text-desk-muted">{{ t.track.bestStreak }}</div>
              <div class="num mt-1 font-mono text-2xl font-bold text-brand-lime">{{ trackData.best_streak }}W</div>
            </div>
          </div>

          <!-- Equity Curve -->
          <div class="desk-panel rounded-2xl p-5 sm:p-6">
            <h2 class="mb-4 text-sm font-bold uppercase tracking-wider text-desk-muted">{{ t.track.equityCurve }}</h2>
            <div v-if="curvePoints" class="w-full overflow-x-auto">
              <svg viewBox="0 0 600 150" class="h-44 w-full">
                <polyline
                  fill="none"
                  stroke="#F0B90B"
                  stroke-width="2.5"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                  :points="curvePoints"
                />
              </svg>
            </div>
            <p v-else class="py-8 text-center text-sm text-desk-muted">{{ t.track.noClosed }}</p>
          </div>

          <!-- Breakdowns (By Bot · By Cambodia GMT+7 Hour — Gold-only) -->
          <div class="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div class="desk-panel rounded-2xl p-5">
              <h3 class="mb-3 text-sm font-bold text-white">{{ t.track.bySource }}</h3>
              <div v-if="trackData.by_source.length" class="space-y-3 text-sm">
                <div v-for="row in trackData.by_source" :key="row.source" class="flex items-center justify-between">
                  <span class="font-semibold text-slate-200">{{ sourceLabel(row.source) }}</span>
                  <span class="num font-mono text-xs text-slate-300">{{ row.win_rate }}% ({{ row.trades }})</span>
                  <span class="num font-mono font-bold" :class="row.total_r >= 0 ? 'text-emerald-400' : 'text-red-400'">
                    {{ row.total_r >= 0 ? "+" : "" }}{{ row.total_r }}R
                  </span>
                </div>
              </div>
              <p v-else class="text-sm text-desk-muted">—</p>
            </div>

            <div class="desk-panel rounded-2xl p-5">
              <h3 class="mb-3 text-sm font-bold text-white">{{ t.track.bySession }}</h3>
              <div v-if="trackData.by_kh_hour.length" class="space-y-3 text-sm">
                <div v-for="row in trackData.by_kh_hour" :key="row.bucket" class="flex items-center justify-between">
                  <span class="text-slate-300">{{ row.bucket }}</span>
                  <span class="num font-mono font-bold" :class="row.total_r >= 0 ? 'text-emerald-400' : 'text-red-400'">
                    {{ row.total_r >= 0 ? "+" : "" }}{{ row.total_r }}R
                  </span>
                </div>
              </div>
              <p v-else class="text-sm text-desk-muted">—</p>
            </div>
          </div>
        </Motion>

        <!-- ==================== TAB 5: DESK BRIDGE & SETTINGS ==================== -->
        <Motion
          v-else-if="activeTab === 'settings'"
          key="tab-settings"
          as="section"
          v-bind="pageMotion"
          class="space-y-6"
        >
          <div>
            <h1 class="text-xl font-bold text-white sm:text-2xl">{{ t.settings.title }}</h1>
            <p class="mt-1 text-sm leading-relaxed text-desk-muted">{{ t.settings.subtitle }}</p>
          </div>

          <div class="grid grid-cols-1 gap-6 xl:grid-cols-2">
            <!-- Exness MT5 Live Bridge Card -->
            <div class="desk-panel space-y-5 rounded-2xl p-6">
              <div class="flex items-center justify-between">
                <h2 class="flex items-center gap-2 text-base font-bold text-white">
                  <Server class="h-4 w-4 text-brand-lime" />
                  {{ lang === "kh" ? "ស្ថានភាពតភ្ជាប់ Exness MT5 (Read-Only)" : "Exness MT5 Live Bridge (Read-Only)" }}
                </h2>
                <span class="inline-flex items-center gap-1.5 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 font-mono text-xs font-semibold text-emerald-400">
                  <span class="h-1.5 w-1.5 rounded-full bg-emerald-400"></span>
                  LIVE
                </span>
              </div>

              <div class="grid grid-cols-2 gap-3 text-xs">
                <div class="rounded-xl border border-desk-border bg-desk-bg p-3.5">
                  <div class="text-desk-muted">{{ lang === "kh" ? "ប្រភពទិន្នន័យ" : "Active Feed" }}</div>
                  <div class="mt-1 font-mono font-semibold text-white">{{ xauFeedSource }}</div>
                </div>
                <div class="rounded-xl border border-desk-border bg-desk-bg p-3.5">
                  <div class="text-desk-muted">Webhook Secret</div>
                  <div class="mt-1 font-mono font-semibold text-brand-lime">
                    {{ settingsData.webhook_secret_masked || "****2026" }}
                  </div>
                </div>
              </div>

              <div class="space-y-2 rounded-xl border border-desk-border bg-desk-bg p-4 text-xs text-slate-300">
                <div class="font-semibold text-white">
                  {{ lang === "kh" ? "វិធីតភ្ជាប់លើ Exness MT5 (Read-Only 100%)" : "Local Exness MT5 Bridge Setup" }}
                </div>
                <p class="leading-relaxed text-desk-muted">
                  {{
                    lang === "kh"
                      ? "1. បើក MT5 → Tools → Options → Expert Advisors → Allow WebRequest: http://127.0.0.1:8088"
                      : "1. MT5 → Tools → Options → Expert Advisors → Allow WebRequest: http://127.0.0.1:8088"
                  }}
                </p>
                <p class="leading-relaxed text-desk-muted">
                  {{
                    lang === "kh"
                      ? "2. ទាញ EA_Webhook_Bridge.ex5 ដាក់លើ Chart XAUUSDm (ទុក Algo Trading បិទ — មិនបើក Order ទេ)"
                      : "2. Attach EA_Webhook_Bridge.ex5 onto XAUUSDm chart (keep Algo Trading OFF — read-only)"
                  }}
                </p>
              </div>
            </div>

            <!-- Compact Optional Alerts & Webhook Secret Form -->
            <div class="desk-panel space-y-5 rounded-2xl p-6">
              <h2 class="flex items-center gap-2 text-base font-bold text-white">
                <SlidersHorizontal class="h-4 w-4 text-brand-lime" />
                {{ lang === "kh" ? "ការកំណត់ Telegram (Optional) & Secret" : "Optional Telegram Alerts & Secret" }}
              </h2>

              <div class="space-y-4 text-sm">
                <div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div>
                    <label class="mb-1.5 flex items-center justify-between text-xs font-medium text-slate-300">
                      <span>Telegram Bot Token</span>
                      <span :class="settingsData.telegram_configured ? 'text-emerald-400' : 'text-desk-muted'">
                        {{ settingsData.telegram_configured ? "Active" : "Optional" }}
                      </span>
                    </label>
                    <input
                      v-model="form.telegram_bot_token"
                      type="password"
                      placeholder="123456:ABC..."
                      class="w-full rounded-xl border border-desk-border bg-desk-bg px-3.5 py-2.5 font-mono text-sm text-slate-100 transition focus:border-brand-lime/60 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label class="mb-1.5 block text-xs font-medium text-slate-300">Telegram Chat ID</label>
                    <input
                      v-model="form.telegram_chat_id"
                      type="text"
                      placeholder="e.g. 581293012"
                      class="w-full rounded-xl border border-desk-border bg-desk-bg px-3.5 py-2.5 font-mono text-sm text-slate-100 transition focus:border-brand-lime/60 focus:outline-none"
                    />
                  </div>
                </div>

                <div>
                  <label class="mb-1.5 block text-xs font-medium text-slate-300">
                    {{ lang === "kh" ? "ប្តូរ MT5 Webhook Secret (ទុកទទេបើមិនប្តូរ)" : "Update MT5 Webhook Secret (leave blank to keep)" }}
                  </label>
                  <input
                    v-model="form.webhook_secret"
                    type="password"
                    :placeholder="settingsData.webhook_secret_masked || '****2026'"
                    class="w-full rounded-xl border border-desk-border bg-desk-bg px-3.5 py-2.5 font-mono text-sm text-slate-100 transition focus:border-brand-lime/60 focus:outline-none"
                  />
                </div>
              </div>

              <div class="flex flex-wrap gap-3 pt-1">
                <button
                  :disabled="savingSettings"
                  @click="handleSaveSettings"
                  class="btn-primary-lime rounded-xl px-5 py-2.5 text-sm disabled:opacity-50"
                >
                  {{ t.settings.saveBtn }}
                </button>
                <button
                  v-if="settingsData.telegram_configured"
                  @click="handleTestTelegram"
                  class="desk-raised inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold text-slate-100 transition hover:border-brand-lime/40 hover:text-white"
                >
                  <Send class="h-4 w-4 text-brand-lime" />
                  {{ t.settings.testTgBtn }}
                </button>
              </div>
            </div>
          </div>
        </Motion>
      </AnimatePresence>
      </main>
    </div>

    <!-- Slide-over Detail Drawer -->
    <SignalDrawer
      :signal="selectedSignal"
      :lang="lang"
      :t="t"
      :busy="drawerBusy"
      @close="selectedSignal = null"
      @markStatus="handleMarkStatus"
      @notify="handleNotify"
    />
  </div>
</template>
