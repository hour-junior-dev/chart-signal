//+------------------------------------------------------------------+
//|                                   AI_Signal_Webhook_Helper.mqh   |
//|  Lightweight MT5 -> AI Signal Desk Webhook Bridge (VPS v8)       |
//|                                                                  |
//|  Setup in MT5 (Tools -> Options -> Expert Advisors):             |
//|    1. Check "Allow WebRequest for listed URL"                    |
//|    2. Add your backend URL (e.g. http://127.0.0.1:8088)          |
//|  Usage in SMC v8 / Scalper v8:                                   |
//|    #include "AI_Signal_Webhook_Helper.mqh"                       |
//|    SendEASignalWebhook("OPEN", "SMC_ICT_v8", _Symbol, "M5",      |
//|      "BUY", entry, sl, tp1, tp2, 0.0, (string)ticket, "");       |
//+------------------------------------------------------------------+
#property strict

input string InpWebhookUrl    = "http://127.0.0.1:8088/api/ea-webhook";
input string InpWebhookSecret = "CHANGE_ME_MATCH_BACKEND_ENV"; // Must match WEBHOOK_SECRET in backend/.env
input bool   InpEnableWebhook = true;

bool SendEASignalWebhook(
   string eventType,      // "OPEN", "PARTIAL", "CLOSE"
   string botName,        // "SMC_ICT_v8", "Active_Scalper_v8"
   string symbol,
   string timeframe,
   string direction,      // "BUY" or "SELL"
   double entryPrice,
   double stopLoss,
   double tp1,
   double tp2,
   double closePrice,
   string ticket,
   string comment
)
{
   if(!InpEnableWebhook || MQLInfoInteger(MQL_TESTER))
      return false;

   string json = StringFormat(
      "{\"secret\":\"%s\",\"event\":\"%s\",\"bot_name\":\"%s\",\"symbol\":\"%s\","
      "\"timeframe\":\"%s\",\"direction\":\"%s\",\"entry_price\":%.5f,\"stop_loss\":%.5f,"
      "\"tp1\":%.5f,\"tp2\":%.5f,\"close_price\":%.5f,\"ticket\":\"%s\",\"comment\":\"%s\"}",
      InpWebhookSecret, eventType, botName, symbol, timeframe, direction,
      entryPrice, stopLoss, tp1, tp2, closePrice, ticket, comment
   );

   char postData[];
   int len = StringToCharArray(json, postData, 0, WHOLE_ARRAY, CP_UTF8);
   if(len > 0) ArrayResize(postData, len - 1); // strip trailing null terminator

   char   result[];
   string resultHeaders;
   string headers = "Content-Type: application/json\r\n";

   ResetLastError();
   int httpCode = WebRequest("POST", InpWebhookUrl, headers, 4000, postData, result, resultHeaders);
   if(httpCode < 200 || httpCode >= 300)
   {
      PrintFormat("[AI-Webhook] Failed HTTP=%d err=%d", httpCode, GetLastError());
      return false;
   }
   return true;
}
