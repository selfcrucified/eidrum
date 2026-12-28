"""Open the existing mobile host backend rather than a second SQLite server."""
import argparse
import time
import json
import urllib.request
from urllib.error import URLError
import webbrowser
PORT=8767

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--wait",type=float,default=0);args=parser.parse_args()
    url=f"http://127.0.0.1:{PORT}"
    deadline=time.monotonic()+max(0,min(args.wait,30))
    while True:
        try:
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(url+"/api/bootstrap",timeout=2) as response:
                data=json.load(response)
            if isinstance(data,dict) and all(k in data for k in ("token","chats","projects")):break
        except (OSError,ValueError,URLError):pass
        if time.monotonic()>=deadline:return 42
        time.sleep(0.5)
    try:
        import webview
        webview.create_window("EIDRUM",url,width=1100,height=760,min_size=(620,480))
        webview.start()
    except Exception:webbrowser.open(url)
    return 0
if __name__=="__main__":raise SystemExit(main())
