//+------------------------------------------------------------------+
//|                                            EA_Webhook_Bridge.mq5 |
//|   Read-Only MT5 Trade + Live Candle Bridge -> MarketDesk         |
//|                                                                  |
//|   - 100% READ-ONLY: NEVER opens, modifies, or closes trades.     |
//|   - Streams 0-delay exact Exness Bid/Ask & M5/M15/H1/H4 candles  |
//|     to POST /api/mt5-feed so MarketDesk matches Exness 100%.     |
//|   - Watches your 2 VPS Gold v8 Bots by Magic Number automatically: |
//|       20260601 -> SMC_ICT_v8                                       |
//|       20260603 -> Active_Scalper_v8                                |
//|                                                                  |
//|   MT5 Setup (One-time on Local Exness Demo or Dec 19+ VPS):      |
//|     Tools -> Options -> Expert Advisors:                         |
//|     [x] Allow WebRequest for listed URL                          |
//|     Add: http://127.0.0.1:8088                                   |
//|     Attach this EA to 1 XAUUSD / XAUUSDm chart.                  |
//+------------------------------------------------------------------+
#property copyright "MarketDesk — MT5 Read-Only Bridge v1.2 (v8 VPS)"
#property version   "1.20"
#property description "Zero-interference read-only bridge: streams exact Exness live ticks & candles + watches SMC v8 and Active Scalper v8."
#property strict

input group "=== 1. MarketDesk Backend Connection ==="
input string InpBaseUrl           = "http://127.0.0.1:8088";       // MarketDesk Backend Base URL
input string InpWebhookSecret     = "CHANGE_ME_MATCH_BACKEND_ENV"; // Must match WEBHOOK_SECRET in backend/.env
input int    InpTimeoutMs         = 2500;                          // HTTP Timeout (ms)

input group "=== 2. Live Broker Feed (Exact Exness Candles) ==="
input bool   InpStreamMarketFeed  = true;                          // Push exact chart symbol Bid/Ask + Candles
input int    InpTickPushSec       = 3;                             // Live Bid/Ask push interval (seconds)
input int    InpCandlePushSec     = 45;                            // Full M5/M15/H1/H4 refresh interval (seconds)
input int    InpCandleBars        = 180;                           // Bars per timeframe (30..240)

input group "=== 3. Watched VPS Gold v8 Bots (Magic Numbers) ==="
input ulong  InpMagicSMC          = 20260601;
input string InpNameSMC           = "SMC_ICT_v8";
input string InpTfSMC             = "M5";

input ulong  InpMagicScalper      = 20260603;
input string InpNameScalper       = "Active_Scalper_v8";
input string InpTfScalper         = "M5";

input bool   InpWatchManualTrades = false;                         // Also sync Manual Trades (Magic = 0)
input bool   InpShowChartStatus   = true;                          // Show minimal bridge status on chart

struct SPosSnapshot
{
   ulong  posId;
   ulong  magic;
   string symbol;
   string botName;
   string timeframe;
   string direction;
   double entryPrice;
   double stopLoss;
   double tp1;
   double tp2;
   bool   partialSent;
};

SPosSnapshot g_tracked[];
string       g_retryQueue[];
const int    MAX_RETRY_QUEUE  = 20;
int          g_sentCount      = 0;
int          g_feedCount      = 0;
int          g_errorCount     = 0;
string       g_lastEvent      = "Connected";
datetime     g_lastCandlePush = 0;
int          g_tfCursor       = 0;

string GetBrokerLabel()
{
   string srv = AccountInfoString(ACCOUNT_SERVER);
   if(StringFind(srv, "Exness") >= 0) return "Exness MT5";
   if(StringFind(srv, "ICMarkets") >= 0) return "ICMarkets MT5";
   if(StringLen(srv) > 0) return srv;
   return "MT5";
}

bool ResolveBot(ulong magic, string &botName, string &tf)
{
   if(magic == InpMagicSMC)     { botName = InpNameSMC;     tf = InpTfSMC;     return true; }
   if(magic == InpMagicScalper) { botName = InpNameScalper; tf = InpTfScalper; return true; }
   if(magic == 0 && InpWatchManualTrades)
   {
      botName = "Manual_MT5";
      tf      = "M5";
      return true;
   }
   return false;
}

int FindTracked(ulong posId)
{
   int n = ArraySize(g_tracked);
   for(int i = 0; i < n; i++)
      if(g_tracked[i].posId == posId) return i;
   return -1;
}

void SaveTracked(const SPosSnapshot &snap)
{
   int idx = FindTracked(snap.posId);
   if(idx >= 0) { g_tracked[idx] = snap; return; }
   int n = ArraySize(g_tracked);
   ArrayResize(g_tracked, n + 1);
   g_tracked[n] = snap;
}

void RemoveTracked(ulong posId)
{
   int idx = FindTracked(posId);
   if(idx < 0) return;
   int last = ArraySize(g_tracked) - 1;
   if(idx != last) g_tracked[idx] = g_tracked[last];
   ArrayResize(g_tracked, last);
}

string JsonEscape(string s)
{
   string out = "";
   int len = StringLen(s);
   for(int i = 0; i < len; i++)
   {
      ushort ch = StringGetCharacter(s, i);
      if(ch == '\\')      out += "\\\\";
      else if(ch == '"')  out += "\\\"";
      else if(ch == '\t') out += "\\t";
      else if(ch == '\r' || ch == '\n' || ch < 0x20) out += " ";
      else                out += StringSubstr(s, i, 1);
   }
   return out;
}

void EnqueueTradeRetry(string json)
{
   int n = ArraySize(g_retryQueue);
   if(n >= MAX_RETRY_QUEUE)
   {
      for(int i = 1; i < n; i++)
         g_retryQueue[i - 1] = g_retryQueue[i];
      g_retryQueue[n - 1] = json;
      return;
   }
   ArrayResize(g_retryQueue, n + 1);
   g_retryQueue[n] = json;
}

void FlushRetryQueue()
{
   int attempts = 0;
   while(ArraySize(g_retryQueue) > 0 && attempts < 2)
   {
      attempts++;
      if(!HttpPostJson("/api/ea-webhook", g_retryQueue[0]))
         break;

      int n = ArraySize(g_retryQueue);
      for(int i = 1; i < n; i++)
         g_retryQueue[i - 1] = g_retryQueue[i];
      ArrayResize(g_retryQueue, n - 1);

      g_sentCount++;
      g_lastEvent = StringFormat("Retry OK (queued: %d)", ArraySize(g_retryQueue));
      PrintFormat("[MarketDesk-Bridge] %s", g_lastEvent);
      UpdateHUD();
   }
}

bool HttpPostJson(string path, string json)
{
   if(MQLInfoInteger(MQL_TESTER)) return false;

   string url = InpBaseUrl + path;
   char postData[];
   int len = StringToCharArray(json, postData, 0, WHOLE_ARRAY, CP_UTF8);
   if(len > 0) ArrayResize(postData, len - 1);

   char   result[];
   string resultHeaders;
   string headers = "Content-Type: application/json\r\n";

   ResetLastError();
   int code = WebRequest("POST", url, headers, InpTimeoutMs, postData, result, resultHeaders);
   if(code >= 200 && code < 300) return true;

   g_errorCount++;
   int err = GetLastError();
   g_lastEvent = StringFormat("HTTP=%d err=%d (%s)", code, err, path);
   if(g_errorCount <= 3)
      PrintFormat("[MarketDesk-Bridge] FAILED %s HTTP=%d err=%d | Add %s in Tools->Options->Expert Advisors->Allow WebRequest",
                  path, code, err, InpBaseUrl);
   return false;
}

//+------------------------------------------------------------------+
//| Push Live Bid/Ask Tick (and optional exact OHLCV candles)        |
//+------------------------------------------------------------------+
void PushMarketFeed(ENUM_TIMEFRAMES tf, string tfLabel, bool includeCandles)
{
   MqlTick tk;
   if(!SymbolInfoTick(_Symbol, tk) || tk.bid <= 0.0 || tk.ask <= 0.0)
      return;

   string broker = JsonEscape(GetBrokerLabel());
   string candlesPart = "";

   if(includeCandles)
   {
      int bars = MathMax(35, MathMin(InpCandleBars, 240));
      MqlRates rates[];
      ArraySetAsSeries(rates, false);
      int copied = CopyRates(_Symbol, tf, 0, bars, rates);
      if(copied >= 30)
      {
         // Convert broker server time -> exact UTC Unix seconds
         // Use TimeTradeServer() so weekend / thin-tick frozen TimeCurrent() does not corrupt UTC
         datetime srvNow = TimeTradeServer();
         if(srvNow <= 0) srvNow = TimeCurrent();
         long serverOffsetSec = (long)(srvNow - TimeGMT());
         // Snap offset to nearest 15-minute boundary (avoids 1-2s jitter)
         serverOffsetSec = (long)(MathRound((double)serverOffsetSec / 900.0) * 900.0);

         string arr = "[";
         for(int i = 0; i < copied; i++)
         {
            long utcTs = (long)rates[i].time - serverOffsetSec;
            if(i > 0) arr += ",";
            arr += StringFormat("{\"time\":%I64d,\"open\":%.5f,\"high\":%.5f,\"low\":%.5f,\"close\":%.5f,\"volume\":%I64d}",
                                utcTs, rates[i].open, rates[i].high, rates[i].low, rates[i].close, rates[i].tick_volume);
         }
         arr += "]";
         candlesPart = StringFormat(",\"timeframe\":\"%s\",\"candles\":%s", tfLabel, arr);
      }
   }

   double accBalance  = AccountInfoDouble(ACCOUNT_BALANCE);
   double accEquity   = AccountInfoDouble(ACCOUNT_EQUITY);
   double accProfit   = AccountInfoDouble(ACCOUNT_PROFIT);
   double accMarginLv = AccountInfoDouble(ACCOUNT_MARGIN_LEVEL);

   string json = StringFormat(
      "{\"secret\":\"%s\",\"symbol\":\"%s\",\"broker\":\"%s\",\"bid\":%.5f,\"ask\":%.5f,"
      "\"balance\":%.2f,\"equity\":%.2f,\"floating_pnl\":%.2f,\"margin_level\":%.2f%s}",
      JsonEscape(InpWebhookSecret),
      JsonEscape(_Symbol),
      broker,
      tk.bid,
      tk.ask,
      accBalance,
      accEquity,
      accProfit,
      accMarginLv,
      candlesPart
   );

   if(HttpPostJson("/api/mt5-feed", json))
   {
      g_feedCount++;
      if(includeCandles)
         g_lastEvent = StringFormat("Feed %s %s synced (Bid %.2f)", _Symbol, tfLabel, tk.bid);
      UpdateHUD();
   }
}

bool PostTradeWebhook(
   string eventType, string botName, string symbol, string tf, string direction,
   double entryPrice, double stopLoss, double tp1, double tp2,
   double closePrice, double resultR, bool hasResultR, ulong posId, string comment
)
{
   string rField = hasResultR ? StringFormat(",\"result_r\":%.2f", resultR) : "";
   string json = StringFormat(
      "{\"secret\":\"%s\",\"event\":\"%s\",\"bot_name\":\"%s\",\"symbol\":\"%s\","
      "\"timeframe\":\"%s\",\"direction\":\"%s\",\"entry_price\":%.5f,\"stop_loss\":%.5f,"
      "\"tp1\":%.5f,\"tp2\":%.5f,\"close_price\":%.5f%s,\"ticket\":\"%I64u\",\"comment\":\"%s\"}",
      JsonEscape(InpWebhookSecret), eventType, JsonEscape(botName), JsonEscape(symbol),
      JsonEscape(tf), direction, entryPrice, stopLoss, tp1, tp2, closePrice, rField, posId, JsonEscape(comment)
   );

   if(HttpPostJson("/api/ea-webhook", json))
   {
      g_sentCount++;
      g_lastEvent = StringFormat("%s %s %s (#%I64u)", eventType, botName, direction, posId);
      PrintFormat("[MarketDesk-Bridge] Trade OK: %s", g_lastEvent);
      UpdateHUD();
      return true;
   }
   EnqueueTradeRetry(json);
   g_lastEvent = StringFormat("Queued %s #%I64u (pending: %d)", eventType, posId, ArraySize(g_retryQueue));
   UpdateHUD();
   return false;
}

bool IsPositionStillOpen(ulong posId)
{
   int total = PositionsTotal();
   for(int i = 0; i < total; i++)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket > 0 && PositionSelectByTicket(ticket))
         if((ulong)PositionGetInteger(POSITION_IDENTIFIER) == posId) return true;
   }
   return false;
}

void SeedOpenPositions()
{
   ArrayResize(g_tracked, 0);
   int total = PositionsTotal();
   for(int i = 0; i < total; i++)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0 || !PositionSelectByTicket(ticket)) continue;
      ulong magic = (ulong)PositionGetInteger(POSITION_MAGIC);
      string botName, tf;
      if(!ResolveBot(magic, botName, tf)) continue;

      SPosSnapshot snap;
      snap.posId       = (ulong)PositionGetInteger(POSITION_IDENTIFIER);
      snap.magic       = magic;
      snap.symbol      = PositionGetString(POSITION_SYMBOL);
      snap.botName     = botName;
      snap.timeframe   = tf;
      snap.direction   = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) ? "BUY" : "SELL";
      snap.entryPrice  = PositionGetDouble(POSITION_PRICE_OPEN);
      snap.stopLoss    = PositionGetDouble(POSITION_SL);
      double posTp     = PositionGetDouble(POSITION_TP);
      double risk      = MathAbs(snap.entryPrice - snap.stopLoss);
      if(risk <= 0.0) risk = snap.entryPrice * 0.0015;
      snap.tp1         = (snap.direction == "BUY") ? snap.entryPrice + risk * 1.5 : snap.entryPrice - risk * 1.5;
      snap.tp2         = (posTp > 0.0) ? posTp : ((snap.direction == "BUY") ? snap.entryPrice + risk * 3.0 : snap.entryPrice - risk * 3.0);
      snap.partialSent = false;
      SaveTracked(snap);
   }
}

void UpdateHUD()
{
   if(!InpShowChartStatus) return;
   string hud = StringFormat(
      "MarketDesk Bridge v1.1 [READ-ONLY]\n"
      "Broker : %s | Symbol: %s\n"
      "Server : %s\n"
      "Feeds  : %d | Trades: %d | Errors: %d | RetryQ: %d\n"
      "Last   : %s",
      GetBrokerLabel(), _Symbol, InpBaseUrl,
      g_feedCount, g_sentCount, g_errorCount, ArraySize(g_retryQueue), g_lastEvent
   );
   Comment(hud);
}

int OnInit()
{
   SeedOpenPositions();
   // Defer initial HTTP sync to OnTimer() so chart attach never blocks MT5 UI
   g_lastCandlePush = 0;
   g_tfCursor = 0;
   EventSetTimer(InpStreamMarketFeed ? MathMax(2, InpTickPushSec) : 5);
   UpdateHUD();
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason)
{
   EventKillTimer();
   if(InpShowChartStatus) Comment("");
}

void OnTimer()
{
   FlushRetryQueue();
   if(!InpStreamMarketFeed) return;

   datetime nowLoc = TimeLocal();
   if(nowLoc - g_lastCandlePush >= MathMax(15, InpCandlePushSec))
   {
      // Stagger 1 timeframe per timer cycle so MT5 stays ultra-responsive
      ENUM_TIMEFRAMES tfs[4] = { PERIOD_M5, PERIOD_M15, PERIOD_H1, PERIOD_H4 };
      string labels[4]       = { "5m", "15m", "1h", "4h" };
      PushMarketFeed(tfs[g_tfCursor], labels[g_tfCursor], true);
      g_tfCursor = (g_tfCursor + 1) % 4;
      if(g_tfCursor == 0) g_lastCandlePush = nowLoc;
   }
   else
   {
      PushMarketFeed(PERIOD_M15, "15m", false);
   }
}

void OnTradeTransaction(const MqlTradeTransaction &trans,
                        const MqlTradeRequest     &request,
                        const MqlTradeResult      &result)
{
   if(trans.type != TRADE_TRANSACTION_DEAL_ADD) return;
   ulong dealTicket = trans.deal;
   if(dealTicket == 0) return;

   if(!HistoryDealSelect(dealTicket))
   {
      HistorySelect(TimeCurrent() - 86400, TimeCurrent() + 60);
      if(!HistoryDealSelect(dealTicket)) return;
   }

   ulong magic = (ulong)HistoryDealGetInteger(dealTicket, DEAL_MAGIC);
   string botName, tf;
   if(!ResolveBot(magic, botName, tf)) return;

   long   dealEntry  = HistoryDealGetInteger(dealTicket, DEAL_ENTRY);
   long   dealType   = HistoryDealGetInteger(dealTicket, DEAL_TYPE);
   ulong  posId      = (ulong)HistoryDealGetInteger(dealTicket, DEAL_POSITION_ID);
   string symbol     = HistoryDealGetString(dealTicket, DEAL_SYMBOL);
   double dealPrice  = HistoryDealGetDouble(dealTicket, DEAL_PRICE);
   double dealProfit = HistoryDealGetDouble(dealTicket, DEAL_PROFIT);
   double dealComm   = HistoryDealGetDouble(dealTicket, DEAL_COMMISSION);
   double dealSwap   = HistoryDealGetDouble(dealTicket, DEAL_SWAP);
   string dealCmt    = HistoryDealGetString(dealTicket, DEAL_COMMENT);

   if(dealEntry == DEAL_ENTRY_IN)
   {
      if(dealType != DEAL_TYPE_BUY && dealType != DEAL_TYPE_SELL) return;
      string direction = (dealType == DEAL_TYPE_BUY) ? "BUY" : "SELL";
      double sl = 0.0, tp = 0.0;

      int total = PositionsTotal();
      for(int i = 0; i < total; i++)
      {
         ulong pt = PositionGetTicket(i);
         if(pt > 0 && PositionSelectByTicket(pt) && (ulong)PositionGetInteger(POSITION_IDENTIFIER) == posId)
         {
            sl = PositionGetDouble(POSITION_SL);
            tp = PositionGetDouble(POSITION_TP);
            break;
         }
      }

      double fallbackRisk = dealPrice * 0.0015;
      if(sl <= 0.0) sl = (direction == "BUY") ? dealPrice - fallbackRisk : dealPrice + fallbackRisk;
      double risk = MathAbs(dealPrice - sl);
      if(risk <= 0.0) risk = fallbackRisk;
      double tp1 = (direction == "BUY") ? dealPrice + risk * 1.5 : dealPrice - risk * 1.5;
      double tp2 = (tp > 0.0) ? tp : ((direction == "BUY") ? dealPrice + risk * 3.0 : dealPrice - risk * 3.0);

      SPosSnapshot snap;
      snap.posId       = posId;
      snap.magic       = magic;
      snap.symbol      = symbol;
      snap.botName     = botName;
      snap.timeframe   = tf;
      snap.direction   = direction;
      snap.entryPrice  = dealPrice;
      snap.stopLoss    = sl;
      snap.tp1         = tp1;
      snap.tp2         = tp2;
      snap.partialSent = false;
      SaveTracked(snap);

      PostTradeWebhook("OPEN", botName, symbol, tf, direction,
                       dealPrice, sl, tp1, tp2, 0.0, 0.0, false, posId, dealCmt);
      return;
   }

   if(dealEntry == DEAL_ENTRY_OUT || dealEntry == DEAL_ENTRY_OUT_BY)
   {
      int idx = FindTracked(posId);
      bool stillOpen = IsPositionStillOpen(posId);
      string direction = (dealType == DEAL_TYPE_SELL) ? "BUY" : "SELL";
      double entryPrice = dealPrice, stopLoss = dealPrice, tp1 = 0.0, tp2 = 0.0, resultR = 0.0;
      bool   hasR = false;

      if(idx >= 0)
      {
         direction  = g_tracked[idx].direction;
         entryPrice = g_tracked[idx].entryPrice;
         stopLoss   = g_tracked[idx].stopLoss;
         tp1        = g_tracked[idx].tp1;
         tp2        = g_tracked[idx].tp2;
         double risk = MathAbs(entryPrice - stopLoss);
         if(risk > 0.0)
         {
            resultR = (direction == "BUY") ? ((dealPrice - entryPrice) / risk) : ((entryPrice - dealPrice) / risk);
            hasR    = true;
         }
      }

      double netPnl = dealProfit + dealComm + dealSwap;
      string note = StringFormat("MT5 Net P/L: %.2f %s | %s",
                                 netPnl, AccountInfoString(ACCOUNT_CURRENCY), dealCmt);

      if(stillOpen)
      {
         if(idx >= 0) g_tracked[idx].partialSent = true;
         PostTradeWebhook("PARTIAL", botName, symbol, tf, direction,
                          entryPrice, stopLoss, tp1, tp2, dealPrice, resultR, hasR, posId, note);
      }
      else
      {
         PostTradeWebhook("CLOSE", botName, symbol, tf, direction,
                          entryPrice, stopLoss, tp1, tp2, dealPrice, resultR, hasR, posId, note);
         RemoveTracked(posId);
      }
   }
}
//+------------------------------------------------------------------+
