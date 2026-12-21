import argparse
import os
import threading
import webbrowser
from pathlib import Path
from .server import Server, write_auto_backup

def start_auto_backup(server):
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            try:
                path = write_auto_backup(server, keep=7)
                if path:
                    print("HEXAI backup:", path, flush=True)
            except Exception as exc:
                print("HEXAI automatic backup failed:", exc, flush=True)
            if stop.wait(24 * 60 * 60):
                break

    thread = threading.Thread(target=loop, name="hexai-auto-backup", daemon=True)
    thread.start()
    return stop, thread


def main():
    parser = argparse.ArgumentParser(description="HEXAI local assistant")
    default_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "HEX Bureau" / "HEXAI"
    parser.add_argument("--data-dir", type=Path, default=default_data)
    parser.add_argument("--port", type=int, default=0, help="Local port (0 selects a free port)")
    parser.add_argument("--desktop", action="store_true", help="Open a native window using pywebview")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    server = Server(args.data_dir / "chat.sqlite3", port=args.port)
    print(f"HEXAI: {server.url}\nData: {args.data_dir}", flush=True)
    if args.desktop:
        try:
            import webview
        except ImportError:
            server.server_close()
            parser.error("Install pywebview or launch without --desktop")
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        backup_stop, backup_thread = start_auto_backup(server)
        webview.create_window("HEXAI", server.url, width=1100, height=760, min_size=(620, 480))
        try:
            webview.start()
        finally:
            backup_stop.set()
            backup_thread.join(timeout=2)
            server.shutdown()
            server.server_close()
    else:
        backup_stop, backup_thread = start_auto_backup(server)
        if not args.no_browser:
            threading.Timer(0.25, lambda: webbrowser.open(server.url)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            backup_stop.set()
            backup_thread.join(timeout=2)
            server.server_close()

if __name__ == "__main__":
    main()
