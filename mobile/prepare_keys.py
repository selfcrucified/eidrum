"""Generate independent production secrets once, never print their values."""
import json
import secrets
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"data"
def main():
    DATA.mkdir(exist_ok=True)
    config=DATA/"mobile-bridge.json";ui=DATA/"mobile-access-key.txt"
    if config.exists()!=ui.exists():raise RuntimeError("Неполная существующая конфигурация; не заменяю секреты.")
    if config.exists():
        cfg=json.loads(config.read_text(encoding="utf-8-sig"))
        agent=cfg["agent_key"];key=ui.read_text(encoding="utf-8-sig").strip()
    else:
        agent=secrets.token_urlsafe(32);key=secrets.token_urlsafe(32)
        config.write_text(json.dumps({"url":"wss://eidrum.hx-bureau.workers.dev/bridge","agent_key":agent},indent=2),encoding="utf-8")
        ui.write_text(key+"\n",encoding="utf-8")
    if min(len(agent),len(key))<43 or agent==key:raise ValueError("Недопустимая конфигурация")
    temporary=DATA/"mobile-deploy-secrets.json"
    temporary.write_text(json.dumps({"EIDRUM_UI_KEY":key,"EIDRUM_AGENT_KEY":agent}),encoding="utf-8")
    print("Ключи готовы. Значения не выводятся.")
if __name__=="__main__":main()
