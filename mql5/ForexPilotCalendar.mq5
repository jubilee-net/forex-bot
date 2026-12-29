//+------------------------------------------------------------------+
//| ForexPilot calendar export (MT5 SERVICE).                         |
//| Writes MT5's own economic calendar to Common\Files.               |
//| It contains NO trading functions.                                 |
//+------------------------------------------------------------------+
#property service
#property version "1.00"
#property strict

#define OUT_FILE "forexpilot_calendar.csv"
#define TMP_FILE "forexpilot_calendar.tmp"

string Iso(datetime t)
  {
   MqlDateTime d;
   TimeToStruct(t,d);
   return StringFormat("%04d-%02d-%02dT%02d:%02d:%02d+00:00",d.year,d.mon,d.day,d.hour,d.min,d.sec);
  }

bool AddCurrency(const string cur,datetime from,datetime to,long offset,string &rows,int &total)
  {
   MqlCalendarValue values[];
   ResetLastError();
   CalendarValueHistory(values,from,to,NULL,cur);
   if(GetLastError()!=0)
      return false;
   int n=ArraySize(values);
   total+=n;
   for(int i=0;i<n;i++)
     {
      MqlCalendarEvent ev;
      if(!CalendarEventById(values[i].event_id,ev))
         return false;
      if(ev.importance!=CALENDAR_IMPORTANCE_HIGH)
         continue;
      string title=ev.name;
      StringReplace(title,",",";");
      StringReplace(title,"\"","'");
      rows+=Iso((datetime)((long)values[i].time-offset))+","+cur+",high,"+title+"\r\n";
     }
   return true;
  }

void Export()
  {
   if(!TerminalInfoInteger(TERMINAL_CONNECTED))
      return;
   // server time minus UTC, rounded to 30 minutes
   long offset=(long)MathRound((double)(TimeTradeServer()-TimeGMT())/1800.0)*1800;
   datetime now=TimeTradeServer();
   datetime from=now-86400;
   datetime to=now+7*86400;
   string rows="";
   int total=0;
   // On any failure nothing is written, so the file goes stale and the app fails closed.
   if(!AddCurrency("USD",from,to,offset,rows,total))
      return;
   if(!AddCurrency("EUR",from,to,offset,rows,total))
      return;
   if(total==0)
      return;
   int h=FileOpen(TMP_FILE,FILE_WRITE|FILE_TXT|FILE_ANSI|FILE_COMMON,0,CP_UTF8);
   if(h==INVALID_HANDLE)
      return;
   datetime utc=TimeGMT();
   FileWriteString(h,"# generated_utc="+Iso(utc)+"\r\n");
   FileWriteString(h,"# covered_until_utc="+Iso(utc+6*86400)+"\r\n");
   FileWriteString(h,"time_utc,currency,impact,title\r\n");
   FileWriteString(h,rows);
   FileClose(h);
   FileMove(TMP_FILE,FILE_COMMON,OUT_FILE,FILE_COMMON|FILE_REWRITE);
  }

void OnStart()
  {
   while(!IsStopped())
     {
      Export();
      Sleep(60000);
     }
  }
