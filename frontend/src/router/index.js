import { createRouter, createWebHistory } from "vue-router";

const RouteStub = { render: () => null };

export const ROUTE_PATHS = {
  home: "/",
  signals: "/signals",
  track: "/track-record",
  settings: "/mt5-bridge",
};

const routes = [
  { path: "/", name: "home", component: RouteStub, meta: { tab: "home", title: "Gold Desk" } },
  { path: "/signals", name: "signals", component: RouteStub, meta: { tab: "signals", title: "Signals" } },
  { path: "/track-record", name: "track", component: RouteStub, meta: { tab: "track", title: "Track Record" } },
  { path: "/mt5-bridge", name: "settings", component: RouteStub, meta: { tab: "settings", title: "MT5 Bridge" } },
  { path: "/scanner", redirect: "/" },
  { path: "/pulse", redirect: "/" },
  { path: "/:pathMatch(.*)*", redirect: "/" },
];

const router = createRouter({
  history: createWebHistory(),
  routes,
  scrollBehavior() {
    return { top: 0 };
  },
});

router.afterEach((to) => {
  const title = to.meta?.title;
  document.title = title ? `${title} · MarketDesk` : "MarketDesk — Gold XAUUSD Trading Terminal";
});

export default router;
